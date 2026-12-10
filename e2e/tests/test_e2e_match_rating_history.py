from __future__ import annotations

import asyncio

import httpx

from tests._helpers import (
    auth_headers,
    play_real_easy_match,
    register_and_login,
)


def _find_in_leaderboard(
    client: httpx.Client,
    headers: dict[str, str],
    target_user_id: str,
) -> dict | None:
    page = 1
    while True:
        resp = client.get(
            "/api/leaderboard",
            headers=headers,
            params={"page": page, "page_size": 100},
        )
        assert resp.status_code == 200
        payload = resp.json()
        for item in payload["items"]:
            if item["user_id"] == target_user_id:
                return item
        if page >= payload["total_pages"]:
            return None
        page += 1


def test_real_ws_match_fog_leaderboard_and_history(
    client: httpx.Client,
    ws_base_url: str,
) -> None:
    """Play a full 1x1 easy match over Nginx WS, then verify leaderboard and history."""
    p1 = register_and_login(client, "win")
    p2 = register_and_login(client, "lose")

    result = asyncio.run(play_real_easy_match(ws_base_url, p1.token, p2.token))
    assert result.p1_saw_queue_joined is True
    assert result.turns_played >= 1

    # Verify turn.state precedes match.finished on the final turn for both players.
    assert "turn.state" in result.p1_final_turn_events
    assert "match.finished" in result.p1_final_turn_events
    assert result.p1_final_turn_events.index("turn.state") < result.p1_final_turn_events.index(
        "match.finished"
    )
    assert "turn.state" in result.p2_final_turn_events
    assert "match.finished" in result.p2_final_turn_events
    assert result.p2_final_turn_events.index("turn.state") < result.p2_final_turn_events.index(
        "match.finished"
    )

    p1_fin_payload = result.p1_finished["payload"]
    p2_fin_payload = result.p2_finished["payload"]
    assert p1_fin_payload == {
        "match_id": result.match_id,
        "outcome": "WIN",
        "points_delta": 3,
    }
    assert p2_fin_payload == {
        "match_id": result.match_id,
        "outcome": "LOSS",
        "points_delta": 0,
    }

    # Verify leaderboard standings (winner >= 3 pts, ahead of loser with 0 pts).
    p1_lb_resp = client.get("/api/leaderboard", headers=auth_headers(p1.token))
    assert p1_lb_resp.status_code == 200
    p1_lb = p1_lb_resp.json()
    assert p1_lb["current_user"] is not None
    assert p1_lb["current_user"]["total_points"] >= 3

    p2_lb_resp = client.get("/api/leaderboard", headers=auth_headers(p2.token))
    assert p2_lb_resp.status_code == 200
    p2_lb = p2_lb_resp.json()
    assert p2_lb["current_user"] is not None
    assert p2_lb["current_user"]["total_points"] == 0
    assert p1_lb["current_user"]["rank"] < p2_lb["current_user"]["rank"]

    winner_row = _find_in_leaderboard(client, auth_headers(p1.token), p1.user_id)
    assert winner_row is not None
    assert winner_row["total_points"] >= 3

    # Verify personal match history for both participants.
    p1_hist_resp = client.get("/api/matches/history", headers=auth_headers(p1.token))
    assert p1_hist_resp.status_code == 200
    p1_items = [
        item for item in p1_hist_resp.json()["items"] if item["match_id"] == result.match_id
    ]
    assert len(p1_items) == 1
    assert p1_items[0]["status"] == "FINISHED"
    assert p1_items[0]["outcome"] == "WIN"
    assert p1_items[0]["points_delta"] == 3
    assert p1_items[0]["opponent_id"] == p2.user_id

    p2_hist_resp = client.get("/api/matches/history", headers=auth_headers(p2.token))
    assert p2_hist_resp.status_code == 200
    p2_items = [
        item for item in p2_hist_resp.json()["items"] if item["match_id"] == result.match_id
    ]
    assert len(p2_items) == 1
    assert p2_items[0]["status"] == "FINISHED"
    assert p2_items[0]["outcome"] == "LOSS"
    assert p2_items[0]["points_delta"] == 0
    assert p2_items[0]["opponent_id"] == p1.user_id
