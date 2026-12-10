from __future__ import annotations

import asyncio
from uuid import uuid4

import httpx
import pytest
import websockets
from websockets.exceptions import ConnectionClosed

from tests._helpers import (
    auth_headers,
    extract_ws_close_code,
    login_user,
    register_and_login,
    register_user,
    unique_password,
    unique_username,
)


def test_register_duplicate_ci_login_and_me(client: httpx.Client) -> None:
    """Register -> 201, case-insensitive duplicate -> 409, bad password -> 401, login + /me."""
    username = unique_username("auth")
    password = unique_password()

    created = register_user(client, username, password)
    assert created["username"] == username
    assert created["role"] == "PLAYER"
    assert created["status"] == "ACTIVE"

    dup_resp = client.post(
        "/api/auth/register",
        json={
            "username": username.upper(),
            "password": password,
            "password_confirm": password,
        },
    )
    assert dup_resp.status_code == 409

    bad_login = client.post(
        "/api/auth/login",
        json={"username": username, "password": f"{password}_wrong"},
    )
    assert bad_login.status_code == 401

    auth_data = login_user(client, username, password)
    token = auth_data["access_token"]
    assert isinstance(token, str) and len(token) > 20
    assert auth_data["user"]["id"] == created["id"]

    me_resp = client.get("/api/auth/me", headers=auth_headers(token))
    assert me_resp.status_code == 200
    assert me_resp.json() == {
        "id": created["id"],
        "username": username,
        "role": "PLAYER",
        "status": "ACTIVE",
    }


def test_rbac_guest_player_and_admin(
    client: httpx.Client,
    admin_credentials: tuple[str, str],
) -> None:
    """Verify HTTP RBAC boundaries for anonymous guest, PLAYER, and ADMIN."""
    guest_get_paths = (
        "/api/auth/me",
        "/api/leaderboard",
        "/api/matches/history",
        "/api/moderation/complaints",
        "/api/admin/users",
    )
    for path in guest_get_paths:
        resp = client.get(path)
        assert resp.status_code == 401, f"Expected 401 for guest GET {path}, got {resp.status_code}"

    player = register_and_login(client, "rbac")
    player_headers = auth_headers(player.token)
    assert client.get("/api/moderation/complaints", headers=player_headers).status_code == 403
    assert client.get("/api/admin/users", headers=player_headers).status_code == 403

    admin_username, admin_password = admin_credentials
    admin_auth = login_user(client, admin_username, admin_password)
    admin_headers = auth_headers(admin_auth["access_token"])
    assert admin_auth["user"]["role"] == "ADMIN"

    assert client.get("/api/leaderboard", headers=admin_headers).status_code == 403
    complaint_resp = client.post(
        "/api/complaints",
        headers=admin_headers,
        json={"match_id": str(uuid4()), "reason": "RBAC probe"},
    )
    assert complaint_resp.status_code == 403


def test_ws_invalid_token_rejected_with_1008(ws_base_url: str) -> None:
    """WebSocket connection with invalid JWT is closed with policy code 1008."""

    async def _run() -> None:
        async with websockets.connect(f"{ws_base_url}/ws?token=invalid_token") as ws:
            with pytest.raises(ConnectionClosed) as exc_info:
                await asyncio.wait_for(ws.recv(), timeout=5.0)
            assert extract_ws_close_code(exc_info.value) == 1008

    asyncio.run(_run())
