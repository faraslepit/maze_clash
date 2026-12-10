from __future__ import annotations

import asyncio

import httpx

from tests._helpers import (
    auth_headers,
    login_user,
    play_real_easy_match,
    register_and_login,
)


def _is_user_in_leaderboard(
    client: httpx.Client,
    headers: dict[str, str],
    target_user_id: str,
) -> bool:
    page = 1
    while True:
        resp = client.get(
            "/api/leaderboard",
            headers=headers,
            params={"page": page, "page_size": 100},
        )
        assert resp.status_code == 200
        payload = resp.json()
        if any(item["user_id"] == target_user_id for item in payload["items"]):
            return True
        if page >= payload["total_pages"]:
            return False
        page += 1


def test_full_complaint_moderation_ban_cancel_and_role_revoke_flow(
    client: httpx.Client,
    ws_base_url: str,
    admin_credentials: tuple[str, str],
) -> None:
    """Verify full complaint -> moderation BAN -> auth/leaderboard effect -> cancel -> revoke."""
    winner = register_and_login(client, "accused")
    loser = register_and_login(client, "reporter")
    mod_user = register_and_login(client, "mod")

    # Play a real match so winner earns +3 points and match is FINISHED in DB.
    match_res = asyncio.run(play_real_easy_match(ws_base_url, winner.token, loser.token))
    assert match_res.p1_finished["payload"]["outcome"] == "WIN"
    assert match_res.p1_finished["payload"]["points_delta"] == 3
    match_id = match_res.match_id

    # 1. Admin logs in and grants MODERATOR role to fresh player.
    admin_username, admin_password = admin_credentials
    admin_auth = login_user(client, admin_username, admin_password)
    admin_headers = auth_headers(admin_auth["access_token"])

    grant_resp = client.patch(
        f"/api/admin/users/{mod_user.user_id}/role",
        headers=admin_headers,
        json={"is_moderator": True},
    )
    assert grant_resp.status_code == 200
    assert grant_resp.json()["role"] == "MODERATOR"

    mod_headers = auth_headers(mod_user.token)

    # 2. Loser submits a complaint against winner (201), duplicate is rejected (409).
    complaint_resp = client.post(
        "/api/complaints",
        headers=auth_headers(loser.token),
        json={"match_id": match_id, "reason": "E2E automated fair-play check"},
    )
    assert complaint_resp.status_code == 201
    complaint = complaint_resp.json()
    complaint_id = complaint["id"]
    assert complaint["status"] == "SUBMITTED"
    assert complaint["accused_id"] == winner.user_id

    dup_complaint_resp = client.post(
        "/api/complaints",
        headers=auth_headers(loser.token),
        json={"match_id": match_id, "reason": "Duplicate complaint"},
    )
    assert dup_complaint_resp.status_code == 409

    # 3. Moderator views queue, claims complaint, and resolves with BAN.
    queue_resp = client.get("/api/moderation/complaints", headers=mod_headers)
    assert queue_resp.status_code == 200
    submitted_ids = {item["id"] for item in queue_resp.json()["submitted"]}
    assert complaint_id in submitted_ids

    claim_resp = client.post(
        f"/api/moderation/complaints/{complaint_id}/claim",
        headers=mod_headers,
    )
    assert claim_resp.status_code == 200
    assert claim_resp.json()["status"] == "IN_REVIEW"
    assert claim_resp.json()["moderator_id"] == mod_user.user_id

    resolve_resp = client.post(
        f"/api/moderation/complaints/{complaint_id}/resolve",
        headers=mod_headers,
        json={"decision": "BAN", "resolution_note": "E2E violation confirmed"},
    )
    assert resolve_resp.status_code == 200
    assert resolve_resp.json()["status"] == "RESOLVED"
    assert resolve_resp.json()["decision"] == "BAN"

    # 4. Banned user receives 403 on login and old JWT /me, and disappears from leaderboard.
    banned_login_resp = client.post(
        "/api/auth/login",
        json={"username": winner.username, "password": winner.password},
    )
    assert banned_login_resp.status_code == 403

    banned_me_resp = client.get("/api/auth/me", headers=auth_headers(winner.token))
    assert banned_me_resp.status_code == 403

    assert not _is_user_in_leaderboard(client, auth_headers(loser.token), winner.user_id)

    # 5. Admin cancels match result -> loser history shows CANCELLED, winner points reverted to 0.
    cancel_reason = "E2E match result annulled"
    cancel_resp = client.post(
        f"/api/admin/matches/{match_id}/cancel",
        headers=admin_headers,
        json={"reason": cancel_reason},
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "CANCELLED"
    assert cancel_resp.json()["cancel_reason"] == cancel_reason

    loser_history_resp = client.get("/api/matches/history", headers=auth_headers(loser.token))
    assert loser_history_resp.status_code == 200
    cancelled_items = [
        item for item in loser_history_resp.json()["items"] if item["match_id"] == match_id
    ]
    assert len(cancelled_items) == 1
    assert cancelled_items[0]["status"] == "CANCELLED"
    assert cancelled_items[0]["is_cancelled"] is True
    assert cancelled_items[0]["cancel_reason"] == cancel_reason

    users_resp = client.get(
        "/api/admin/users",
        headers=admin_headers,
        params={"q": winner.username},
    )
    assert users_resp.status_code == 200
    matched_users = [user for user in users_resp.json()["items"] if user["id"] == winner.user_id]
    assert len(matched_users) == 1
    assert matched_users[0]["total_points"] == 0
    assert matched_users[0]["status"] == "BLOCKED"

    # 6. Admin revokes MODERATOR role from test moderator (UC-19).
    revoke_resp = client.patch(
        f"/api/admin/users/{mod_user.user_id}/role",
        headers=admin_headers,
        json={"is_moderator": False},
    )
    assert revoke_resp.status_code == 200
    assert revoke_resp.json()["role"] == "PLAYER"

    revoked_mod_check = client.get("/api/moderation/complaints", headers=mod_headers)
    assert revoked_mod_check.status_code == 403
