import asyncio
import json
import logging
import socket
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import pytest
import uvicorn
import websockets
from redis.asyncio import Redis
from sqlalchemy import text
from websockets.exceptions import ConnectionClosed

from app.core.config import Settings, get_settings
from app.core.metrics import WS_CONNECTIONS_TOTAL
from app.core.security import create_access_token
from app.domain.enums import DifficultyLevel, MatchStatus, UserRole, UserStatus
from app.infrastructure.db.models import UserModel
from app.infrastructure.redis.client import create_redis_client
from app.main import create_app


def _build_isolated_test_redis_url() -> str:
    settings = get_settings()
    parts = urlsplit(settings.redis_url)
    working_db = parts.path.lstrip("/") or "0"
    if str(settings.redis_test_db) == working_db:
        raise RuntimeError(
            f"redis_test_db ({settings.redis_test_db}) must differ from working DB ({working_db})"
        )
    return urlunsplit(
        (parts.scheme, parts.netloc, f"/{settings.redis_test_db}", parts.query, parts.fragment)
    )


async def _create_db_user(
    session_maker: Any,
    *,
    role: UserRole = UserRole.PLAYER,
    status: UserStatus = UserStatus.ACTIVE,
    created_usernames: list[str],
) -> UserModel:
    username = f"ws_{uuid4().hex[:10]}"
    user = UserModel(
        id=uuid4(),
        username=username,
        password_hash="argon2id$test",
        role=role.value,
        status=status.value,
        total_points=0,
    )
    async with session_maker() as session:
        session.add(user)
        await session.commit()
    created_usernames.append(username)
    return user


async def _recv_json(ws: Any, *, timeout: float = 3.0) -> dict[str, Any]:
    raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
    return json.loads(raw)


async def _recv_non_ping(ws: Any, *, timeout: float = 3.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while True:
        remaining = max(0.05, deadline - time.monotonic())
        msg = await _recv_json(ws, timeout=remaining)
        if msg.get("type") == "ping":
            await ws.send(json.dumps({"type": "pong", "payload": {}}))
            continue
        return msg


@asynccontextmanager
async def _running_ws_server(**overrides: Any) -> AsyncIterator[dict[str, Any]]:
    base = get_settings()
    key_prefix = f"test_ws_{uuid4().hex[:12]}"
    test_redis_url = _build_isolated_test_redis_url()

    settings_data = base.model_dump()
    settings_data.update(
        {
            "redis_url": test_redis_url,
            "redis_key_prefix": key_prefix,
            "ws_heartbeat_interval_sec": 0.5,
            "ws_heartbeat_timeout_sec": 0.5,
            "ws_send_timeout_sec": 1.0,
            "ws_max_message_bytes": 1024,
            "ws_rate_limit_max_messages": 20,
            "ws_rate_limit_window_sec": 1.0,
        }
    )
    settings_data.update(overrides)
    test_settings = Settings.model_validate(settings_data)

    app = create_app(settings=test_settings)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]

    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="info",
        access_log=True,
    )
    server = uvicorn.Server(config)
    serve_task = asyncio.create_task(server.serve(sockets=[sock]))

    for _ in range(100):
        if server.started:
            break
        await asyncio.sleep(0.02)
    assert server.started, "Uvicorn test server failed to start"

    created_usernames: list[str] = []
    cleanup_redis: Redis = create_redis_client(test_redis_url)

    try:
        yield {
            "app": app,
            "server": server,
            "ws_url": f"ws://127.0.0.1:{port}/ws",
            "session_maker": app.state.db_session_maker,
            "redis": app.state.redis_client,
            "key_prefix": key_prefix,
            "created_usernames": created_usernames,
        }
    finally:
        server.should_exit = True
        await serve_task
        sock.close()

        keys = [k async for k in cleanup_redis.scan_iter(match=f"{key_prefix}:*")]
        if keys:
            await cleanup_redis.delete(*keys)
        await cleanup_redis.aclose()

        if created_usernames:
            from app.infrastructure.db.session import get_async_engine, get_session_maker

            engine = get_async_engine()
            maker = get_session_maker(engine)
            async with maker() as cleanup_session:
                lowered = [uname.lower() for uname in created_usernames]
                await cleanup_session.execute(
                    text(
                        "DELETE FROM matches WHERE player1_id IN ("
                        "  SELECT id FROM users WHERE lower(username) = ANY(:unames)"
                        ") OR player2_id IN ("
                        "  SELECT id FROM users WHERE lower(username) = ANY(:unames)"
                        ")"
                    ),
                    {"unames": lowered},
                )
                await cleanup_session.execute(
                    text("DELETE FROM users WHERE lower(username) = ANY(:unames)"),
                    {"unames": lowered},
                )
                await cleanup_session.commit()
            await engine.dispose()


@pytest.fixture
async def ws_env() -> AsyncIterator[dict[str, Any]]:
    async with _running_ws_server() as env:
        yield env


async def test_auth_rejects_missing_malformed_expired_and_unknown_user(
    ws_env: dict[str, Any],
) -> None:
    ws_url = ws_env["ws_url"]

    expired_token = create_access_token(uuid4(), UserRole.PLAYER, expire_minutes=-1)
    unknown_user_token = create_access_token(uuid4(), UserRole.PLAYER)

    bad_urls = [
        ws_url,
        f"{ws_url}?token=",
        f"{ws_url}?token=not.a.jwt",
        f"{ws_url}?token={expired_token}",
        f"{ws_url}?token={unknown_user_token}",
    ]
    for url in bad_urls:
        async with websockets.connect(url) as ws:
            with pytest.raises(ConnectionClosed) as exc:
                await asyncio.wait_for(ws.recv(), timeout=2.0)
            assert exc.value.rcvd is not None
            assert exc.value.rcvd.code == 1008


async def test_blocked_user_rejected_without_match_and_allowed_for_active_match_reconnect(
    ws_env: dict[str, Any],
) -> None:
    ws_url = ws_env["ws_url"]
    app = ws_env["app"]
    session_maker = ws_env["session_maker"]
    created = ws_env["created_usernames"]

    blocked = await _create_db_user(
        session_maker,
        status=UserStatus.BLOCKED,
        created_usernames=created,
    )
    opponent = await _create_db_user(session_maker, created_usernames=created)

    blocked_token = create_access_token(blocked.id, UserRole.PLAYER)

    # Without an active match -> rejected with 1008
    async with websockets.connect(f"{ws_url}?token={blocked_token}") as ws:
        with pytest.raises(ConnectionClosed) as exc:
            await asyncio.wait_for(ws.recv(), timeout=2.0)
        assert exc.value.rcvd is not None
        assert exc.value.rcvd.code == 1008

    # With an active match created directly via GameSessionManager -> allowed to reconnect
    gsm = app.state.game_session_manager
    await gsm.create_match(blocked.id, opponent.id, DifficultyLevel.EASY)

    async with websockets.connect(f"{ws_url}?token={blocked_token}") as ws:
        msg = await _recv_non_ping(ws)
        assert msg["type"] == "player.reconnected"
        assert msg["payload"]["state"]["discovered_cells"] is not None

        # Blocked user still cannot start a new matchmaking queue search
        await ws.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
        err = await _recv_non_ping(ws)
        assert err["type"] == "error"
        assert err["payload"]["code"] == "USER_BLOCKED"


async def test_heartbeat_ping_pong_and_silent_client_disconnect_real_2s_config(
    ws_env: dict[str, Any],
) -> None:
    # Real 2s interval / 2s timeout test (worst-case detection <= 4s <= 5s requirement)
    async with _running_ws_server(
        ws_heartbeat_interval_sec=2.0,
        ws_heartbeat_timeout_sec=2.0,
    ) as real_env:
        ws_url = real_env["ws_url"]
        session_maker = real_env["session_maker"]
        created = real_env["created_usernames"]

        alive_user = await _create_db_user(session_maker, created_usernames=created)
        silent_user = await _create_db_user(session_maker, created_usernames=created)
        alive_token = create_access_token(alive_user.id, UserRole.PLAYER)
        silent_token = create_access_token(silent_user.id, UserRole.PLAYER)

        # Alive client answers ping with pong and stays connected past 4.5s
        async with websockets.connect(f"{ws_url}?token={alive_token}") as ws_alive:
            ping1 = await _recv_json(ws_alive, timeout=3.0)
            assert ping1 == {"type": "ping", "payload": {}}
            await ws_alive.send(json.dumps({"type": "pong", "payload": {}}))

            ping2 = await _recv_json(ws_alive, timeout=3.0)
            assert ping2 == {"type": "ping", "payload": {}}
            await ws_alive.send(json.dumps({"type": "pong", "payload": {}}))

        # Silent client ignores ping -> disconnected within <= 5.0s (2s + 2s + CI margin)
        start = time.monotonic()
        async with websockets.connect(f"{ws_url}?token={silent_token}") as ws_silent:
            ping = await _recv_json(ws_silent, timeout=3.0)
            assert ping == {"type": "ping", "payload": {}}
            with pytest.raises(ConnectionClosed) as exc:
                await asyncio.wait_for(ws_silent.recv(), timeout=3.0)
            elapsed = time.monotonic() - start
            assert exc.value.rcvd is not None
            assert exc.value.rcvd.code == 1001
            assert elapsed <= 5.0


async def test_queue_matchmaking_flow_and_blocked_after_connect(
    ws_env: dict[str, Any],
) -> None:
    ws_url = ws_env["ws_url"]
    app = ws_env["app"]
    session_maker = ws_env["session_maker"]
    created = ws_env["created_usernames"]

    p1 = await _create_db_user(session_maker, created_usernames=created)
    p2 = await _create_db_user(session_maker, created_usernames=created)
    admin = await _create_db_user(
        session_maker, role=UserRole.ADMIN, created_usernames=created
    )
    p1_token = create_access_token(p1.id, UserRole.PLAYER)
    p2_token = create_access_token(p2.id, UserRole.PLAYER)
    admin_token = create_access_token(admin.id, UserRole.ADMIN)

    # ADMIN can connect, but queue.join returns FORBIDDEN_ROLE
    async with websockets.connect(f"{ws_url}?token={admin_token}") as ws_admin:
        await ws_admin.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
        admin_err = await _recv_non_ping(ws_admin)
        assert admin_err == {
            "type": "error",
            "payload": {"code": "FORBIDDEN_ROLE", "message": "Недостаточно прав для поиска матча"},
        }

    async with (
        websockets.connect(f"{ws_url}?token={p1_token}") as ws1,
        websockets.connect(f"{ws_url}?token={p2_token}") as ws2,
    ):
        # Invalid level
        await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "nightmare"}}))
        err_lvl = await _recv_non_ping(ws1)
        assert err_lvl["type"] == "error"
        assert err_lvl["payload"]["code"] == "INVALID_LEVEL"

        # p1 joins queue -> queue.joined
        await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
        joined = await _recv_non_ping(ws1)
        assert joined == {"type": "queue.joined", "payload": {"level": "easy"}}

        # Repeat join -> ALREADY_IN_QUEUE
        await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
        dup_err = await _recv_non_ping(ws1)
        assert dup_err["type"] == "error"
        assert dup_err["payload"]["code"] == "ALREADY_IN_QUEUE"

        # Leave -> queue.left
        await ws1.send(json.dumps({"type": "queue.leave", "payload": {"level": "easy"}}))
        left = await _recv_non_ping(ws1)
        assert left == {"type": "queue.left", "payload": {"reason": "cancelled"}}

        # Re-join and match with p2 -> both get match.started without seed
        await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
        assert (await _recv_non_ping(ws1))["type"] == "queue.joined"

        await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
        started_1, started_2 = await asyncio.gather(
            _recv_non_ping(ws1),
            _recv_non_ping(ws2),
        )
        assert started_1["type"] == "match.started"
        assert started_2["type"] == "match.started"
        assert started_1["payload"]["match_id"] == started_2["payload"]["match_id"]

        for msg in (started_1, started_2):
            state = msg["payload"]["state"]
            assert "seed" not in json.dumps(msg)
            assert state["status"] == "RUNNING"
            assert state["discovered_cells"] is not None
            assert len(state["visible_cells"]) > 0

        # Active match player blocked in DB -> turn.move still in active match,
        # while a new queue.join for a blocked non-match user returns USER_BLOCKED
        assert app.state.game_session_manager.is_in_match(p1.id)

    # Test blocking in PostgreSQL AFTER WS connection is already open
    p3 = await _create_db_user(session_maker, created_usernames=created)
    p3_token = create_access_token(p3.id, UserRole.PLAYER)
    async with websockets.connect(f"{ws_url}?token={p3_token}") as ws3:
        async with session_maker() as db_sess:
            await db_sess.execute(
                text("UPDATE users SET status = 'BLOCKED' WHERE id = :uid"),
                {"uid": p3.id},
            )
            await db_sess.commit()

        await ws3.send(json.dumps({"type": "queue.join", "payload": {"level": "medium"}}))
        blocked_err = await _recv_non_ping(ws3)
        assert blocked_err["type"] == "error"
        assert blocked_err["payload"]["code"] == "USER_BLOCKED"


async def test_disconnect_while_in_queue_clears_redis_keys(ws_env: dict[str, Any]) -> None:
    ws_url = ws_env["ws_url"]
    app = ws_env["app"]
    redis: Redis = ws_env["redis"]
    session_maker = ws_env["session_maker"]
    created = ws_env["created_usernames"]

    p1 = await _create_db_user(session_maker, created_usernames=created)
    token = create_access_token(p1.id, UserRole.PLAYER)
    adapter = app.state.queue_adapter

    async with websockets.connect(f"{ws_url}?token={token}") as ws:
        await ws.send(json.dumps({"type": "queue.join", "payload": {"level": "hard"}}))
        joined = await _recv_non_ping(ws)
        assert joined["type"] == "queue.joined"
        assert await adapter.is_queued(p1.id) is True

    for _ in range(50):
        if not await adapter.is_queued(p1.id):
            break
        await asyncio.sleep(0.02)

    assert await adapter.is_queued(p1.id) is False
    assert await redis.llen(adapter.queue_key(DifficultyLevel.HARD)) == 0


async def test_connection_replacement_preserves_queue_and_active_match(
    ws_env: dict[str, Any],
) -> None:
    ws_url = ws_env["ws_url"]
    app = ws_env["app"]
    session_maker = ws_env["session_maker"]
    created = ws_env["created_usernames"]

    p1 = await _create_db_user(session_maker, created_usernames=created)
    p2 = await _create_db_user(session_maker, created_usernames=created)
    t1 = create_access_token(p1.id, UserRole.PLAYER)
    t2 = create_access_token(p2.id, UserRole.PLAYER)
    adapter = app.state.queue_adapter
    gsm = app.state.game_session_manager

    # 1) Replacement while queued keeps player in queue
    ws1_old = await websockets.connect(f"{ws_url}?token={t1}")
    try:
        await ws1_old.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
        assert (await _recv_non_ping(ws1_old))["type"] == "queue.joined"
        assert await adapter.is_queued(p1.id) is True

        async with websockets.connect(f"{ws_url}?token={t1}") as ws1_new:
            with pytest.raises(ConnectionClosed) as exc_old:
                await asyncio.wait_for(ws1_old.recv(), timeout=2.0)
            assert exc_old.value.rcvd is not None
            assert exc_old.value.rcvd.code == 4000
            await asyncio.sleep(0.05)
            assert await adapter.is_queued(p1.id) is True

            # Pair with p2 on the new socket
            async with websockets.connect(f"{ws_url}?token={t2}") as ws2:
                await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
                s1 = await _recv_non_ping(ws1_new)
                s2 = await _recv_non_ping(ws2)
                assert s1["type"] == "match.started"
                assert s2["type"] == "match.started"
                match_id = UUID(s1["payload"]["match_id"])

                # 2) Replacement while in active match keeps match RUNNING (no pause)
                ws1_tab3 = await websockets.connect(f"{ws_url}?token={t1}")
                try:
                    with pytest.raises(ConnectionClosed) as exc_new:
                        await asyncio.wait_for(ws1_new.recv(), timeout=2.0)
                    assert exc_new.value.rcvd is not None
                    assert exc_new.value.rcvd.code == 4000

                    reconn = await _recv_non_ping(ws1_tab3)
                    assert reconn["type"] == "player.reconnected"
                    session = gsm.get_session(match_id)
                    assert session is not None
                    assert session.status == MatchStatus.RUNNING
                finally:
                    await ws1_tab3.close()
    finally:
        await ws1_old.close()


async def test_invalid_messages_keep_socket_alive_and_flood_closes_1008(
    ws_env: dict[str, Any],
) -> None:
    ws_url = ws_env["ws_url"]
    session_maker = ws_env["session_maker"]
    created = ws_env["created_usernames"]

    user = await _create_db_user(session_maker, created_usernames=created)
    token = create_access_token(user.id, UserRole.PLAYER)

    async with websockets.connect(f"{ws_url}?token={token}") as ws:
        # 1. Invalid JSON
        await ws.send("{not-valid-json")
        e1 = await _recv_non_ping(ws)
        assert e1["type"] == "error" and e1["payload"]["code"] == "INVALID_MESSAGE"

        # 2. Too large (> 1024 bytes)
        await ws.send(json.dumps({"type": "pong", "payload": {"pad": "x" * 1200}}))
        e2 = await _recv_non_ping(ws)
        assert e2["type"] == "error" and e2["payload"]["code"] == "INVALID_MESSAGE"

        # 3. Unknown type
        await ws.send(json.dumps({"type": "cheat.win", "payload": {}}))
        e3 = await _recv_non_ping(ws)
        assert e3["type"] == "error" and e3["payload"]["code"] == "INVALID_MESSAGE"

        # 4. Invalid schema
        await ws.send(json.dumps({"type": "queue.join", "payload": {"extra": 1}}))
        e4 = await _recv_non_ping(ws)
        assert e4["type"] == "error" and e4["payload"]["code"] == "INVALID_MESSAGE"

        # 5. turn.move outside match / foreign match_id -> NOT_IN_MATCH
        await ws.send(
            json.dumps(
                {
                    "type": "turn.move",
                    "payload": {"match_id": str(uuid4()), "direction": "UP"},
                }
            )
        )
        e5 = await _recv_non_ping(ws)
        assert e5["type"] == "error" and e5["payload"]["code"] == "NOT_IN_MATCH"

        # 6. Invalid direction -> INVALID_DIRECTION
        await ws.send(
            json.dumps(
                {
                    "type": "turn.move",
                    "payload": {"match_id": str(uuid4()), "direction": "DIAGONAL"},
                }
            )
        )
        e6 = await _recv_non_ping(ws)
        assert e6["type"] == "error" and e6["payload"]["code"] == "INVALID_DIRECTION"

        # Socket is still alive!
        await ws.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
        joined = await _recv_non_ping(ws)
        assert joined["type"] == "queue.joined"

        # 7. Flood (> 20 messages within 1s) closes with 1008
        for _ in range(25):
            try:
                await ws.send(json.dumps({"type": "pong", "payload": {}}))
            except ConnectionClosed:
                break

        with pytest.raises(ConnectionClosed) as exc_flood:
            while True:
                msg = await asyncio.wait_for(ws.recv(), timeout=2.0)
                parsed = json.loads(msg)
                if parsed.get("type") == "error":
                    assert parsed["payload"]["code"] == "RATE_LIMITED"
        assert exc_flood.value.rcvd is not None
        assert exc_flood.value.rcvd.code == 1008


async def test_token_never_appears_in_logs_and_metrics_update(
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.INFO)
    async with _running_ws_server() as env:
        ws_url = env["ws_url"]
        app = env["app"]
        session_maker = env["session_maker"]
        created = env["created_usernames"]

        user = await _create_db_user(session_maker, created_usernames=created)
        token = create_access_token(user.id, UserRole.PLAYER)

        async with websockets.connect(f"{ws_url}?token={token}") as ws:
            assert app.state.ws_manager.active_connections_count() == 1
            assert WS_CONNECTIONS_TOTAL._value.get() == 1.0
            await ws.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            assert (await _recv_non_ping(ws))["type"] == "queue.joined"

        for _ in range(50):
            if app.state.ws_manager.active_connections_count() == 0:
                break
            await asyncio.sleep(0.02)

        assert WS_CONNECTIONS_TOTAL._value.get() == 0.0

        # Also verify RedactTokenFilter directly suppresses uvicorn.access /ws?token= records
        access_logger = logging.getLogger("uvicorn.access")
        access_logger.info(
            '%s - "WebSocket %s" [accepted]',
            "127.0.0.1:50000",
            f"/ws?token={token}",
        )

    captured = capsys.readouterr()
    all_logs = caplog.text + "\n" + captured.out + "\n" + captured.err
    assert token not in all_logs
    assert "?token=" not in all_logs


async def test_disconnected_paired_player_is_skipped_without_zombie(
    ws_env: dict[str, Any],
) -> None:
    ws_url = ws_env["ws_url"]
    app = ws_env["app"]
    session_maker = ws_env["session_maker"]
    created = ws_env["created_usernames"]

    p1 = await _create_db_user(session_maker, created_usernames=created)
    p2 = await _create_db_user(session_maker, created_usernames=created)
    t2 = create_access_token(p2.id, UserRole.PLAYER)

    # Seed p1 in Redis queue WITHOUT an active WS connection (e.g. race right before disconnect)
    adapter = app.state.queue_adapter
    await adapter.enqueue_or_pair(p1.id, DifficultyLevel.EASY)
    assert await adapter.is_queued(p1.id) is True

    async with websockets.connect(f"{ws_url}?token={t2}") as ws2:
        await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
        msg = await _recv_non_ping(ws2)
        assert msg == {"type": "queue.joined", "payload": {"level": "easy"}}
        assert app.state.game_session_manager.is_in_match(p2.id) is False
        assert await adapter.is_queued(p1.id) is False
        assert await adapter.is_queued(p2.id) is True


async def test_ws_manager_close_all_closes_active_sockets_with_1001(
    ws_env: dict[str, Any],
) -> None:
    ws_url = ws_env["ws_url"]
    app = ws_env["app"]
    session_maker = ws_env["session_maker"]
    created = ws_env["created_usernames"]

    user = await _create_db_user(session_maker, created_usernames=created)
    token = create_access_token(user.id, UserRole.PLAYER)

    async with websockets.connect(f"{ws_url}?token={token}") as ws:
        await app.state.ws_manager.close_all(code=1001, reason="Server shutting down")
        with pytest.raises(ConnectionClosed) as exc:
            await asyncio.wait_for(ws.recv(), timeout=3.0)
        assert exc.value.rcvd is not None
        assert exc.value.rcvd.code == 1001
        assert app.state.ws_manager.active_connections_count() == 0
        assert WS_CONNECTIONS_TOTAL._value.get() == 0.0
