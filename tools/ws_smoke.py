"""Smoke test for WebSocket gateway via Nginx (ws://localhost/ws?token=...).

Reads credentials or token strictly from environment variables and never prints them:
  - API_BASE_URL (default: http://localhost)
  - WS_URL (default: ws://localhost/ws)
  - SMOKE_TOKEN (optional: pre-issued JWT)
  - SMOKE_USERNAME / SMOKE_PASSWORD (used for /api/auth/login if SMOKE_TOKEN is not set)
  - SMOKE_REGISTER=1 (optional: register SMOKE_USERNAME before logging in)
"""

import asyncio
import json
import os
import sys
import urllib.error
import urllib.request

import websockets


def _http_post_json(url: str, payload: dict[str, str]) -> tuple[int, dict[str, object]]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def _obtain_token(api_base: str) -> str:
    direct_token = os.environ.get("SMOKE_TOKEN")
    if direct_token:
        return direct_token

    username = os.environ.get("SMOKE_USERNAME")
    password = os.environ.get("SMOKE_PASSWORD")
    if not username or not password:
        raise RuntimeError("Set SMOKE_TOKEN or both SMOKE_USERNAME and SMOKE_PASSWORD")

    if os.environ.get("SMOKE_REGISTER") == "1":
        reg_status, _ = _http_post_json(
            f"{api_base}/api/auth/register",
            {
                "username": username,
                "password": password,
                "password_confirm": password,
            },
        )
        if reg_status not in (201, 409):
            raise RuntimeError(f"Unexpected register status: {reg_status}")

    login_status, login_data = _http_post_json(
        f"{api_base}/api/auth/login",
        {"username": username, "password": password},
    )
    if login_status != 200 or "access_token" not in login_data:
        raise RuntimeError(f"Login failed with status {login_status}")
    return str(login_data["access_token"])


async def _run_smoke() -> None:
    api_base = os.environ.get("API_BASE_URL", "http://localhost").rstrip("/")
    ws_base = os.environ.get("WS_URL", "ws://localhost/ws")
    token = _obtain_token(api_base)
    print("auth=OK")

    async with websockets.connect(f"{ws_base}?token={token}") as ws:
        print("ws_connected=OK")

        # Wait for server ping (default 2s interval) and respond with pong
        ping_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
        ping_msg = json.loads(ping_raw)
        if ping_msg.get("type") != "ping":
            raise RuntimeError(f"Expected ping, got {ping_msg.get('type')}")
        await ws.send(json.dumps({"type": "pong", "payload": {}}))
        print("ping_pong=OK")

        # queue.join -> queue.joined
        await ws.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
            if msg.get("type") == "ping":
                await ws.send(json.dumps({"type": "pong", "payload": {}}))
                continue
            if msg.get("type") != "queue.joined":
                raise RuntimeError(f"Expected queue.joined, got {msg}")
            break
        print("queue_join=OK")

        # queue.leave -> queue.left
        await ws.send(json.dumps({"type": "queue.leave", "payload": {"level": "easy"}}))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
            if msg.get("type") == "ping":
                await ws.send(json.dumps({"type": "pong", "payload": {}}))
                continue
            if msg.get("type") != "queue.left":
                raise RuntimeError(f"Expected queue.left, got {msg}")
            break
        print("queue_leave=OK")


def main() -> int:
    try:
        asyncio.run(_run_smoke())
    except Exception as exc:  # noqa: BLE001
        print(f"ws_smoke=FAILED ({type(exc).__name__}: {exc})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
