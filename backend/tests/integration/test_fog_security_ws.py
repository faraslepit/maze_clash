import asyncio
import json
import socket
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import uvicorn
import websockets
from redis.asyncio import Redis
from sqlalchemy import event, text

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.domain.enums import DifficultyLevel, UserRole, UserStatus
from app.infrastructure.db.models import UserModel
from app.infrastructure.redis.client import create_redis_client
from app.main import create_app
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import Position
from app.modules.game_engine.maze import MazeGenerator, MazeGrid, _BitMatrix

FORBIDDEN_KEYS: frozenset[str] = frozenset({"seed", "walls", "maze", "grid", "exit_position"})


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


async def _create_db_user(session_maker: Any, created_user_ids: list[UUID]) -> UserModel:
    user = UserModel(
        id=uuid4(),
        username=f"fog_{uuid4().hex[:10]}",
        password_hash="argon2id$test",
        role=UserRole.PLAYER.value,
        status=UserStatus.ACTIVE.value,
        total_points=0,
    )
    async with session_maker() as session:
        session.add(user)
        await session.commit()
    created_user_ids.append(user.id)
    return user


class _OpenGridGenerator(MazeGenerator):
    """Test-only deterministic generator for testing fog-of-war boundaries cleanly."""

    def __init__(self, width: int, height: int, start: Position, exit_pos: Position) -> None:
        super().__init__(MatchConfig())
        self._width = width
        self._height = height
        self._start = start
        self._exit = exit_pos

    def generate(
        self,
        level: DifficultyLevel,
        seed: int,
        config: MatchConfig | None = None,
    ) -> MazeGrid:
        walls = _BitMatrix(
            width=self._width,
            height=self._height,
            vertical_walls=0,
            horizontal_walls=0,
        )
        return MazeGrid(
            width=self._width,
            height=self._height,
            start_pos=self._start,
            exit_pos=self._exit,
            _walls=walls,
        )


def _assert_no_forbidden_keys(obj: Any) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert k not in FORBIDDEN_KEYS, f"Forbidden key leaked in WS message: {k}"
            _assert_no_forbidden_keys(v)
    elif isinstance(obj, list):
        for item in obj:
            _assert_no_forbidden_keys(item)


def _assert_fog_state_safe(
    state: dict[str, Any],
    *,
    exit_pos: tuple[int, int],
) -> None:
    pos = state["position"]
    radius = state["vision_radius"]
    px, py = pos["x"], pos["y"]

    visible_coords: set[tuple[int, int]] = set()
    for cell in state["visible_cells"]:
        cx, cy = cell["x"], cell["y"]
        assert max(abs(cx - px), abs(cy - py)) <= radius
        visible_coords.add((cx, cy))
        if cell["is_exit"]:
            assert (cx, cy) == exit_pos
        else:
            assert (cx, cy) != exit_pos

    if state["opponent_pos"] is not None:
        ox, oy = state["opponent_pos"]["x"], state["opponent_pos"]["y"]
        assert max(abs(ox - px), abs(oy - py)) <= radius

    if state.get("discovered_cells") is not None:
        for cell in state["discovered_cells"]:
            cx, cy = cell["x"], cell["y"]
            if cell["is_exit"]:
                assert (cx, cy) == exit_pos
            else:
                assert (cx, cy) != exit_pos
    else:
        assert exit_pos not in visible_coords or any(
            c["is_exit"] for c in state["visible_cells"]
        )


async def _recv_recorded(ws: Any, log: list[dict[str, Any]], *, timeout: float = 4.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while True:
        remaining = max(0.05, deadline - time.monotonic())
        raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
        msg = json.loads(raw)
        log.append(msg)
        if msg.get("type") == "ping":
            await ws.send(json.dumps({"type": "pong", "payload": {}}))
            continue
        return msg


async def _collect_recorded_until(
    ws: Any,
    log: list[dict[str, Any]],
    target_types: set[str],
    *,
    timeout: float = 4.0,
) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()
    deadline = time.monotonic() + timeout
    while not target_types.issubset(seen):
        remaining = max(0.05, deadline - time.monotonic())
        msg = await _recv_recorded(ws, log, timeout=remaining)
        collected.append(msg)
        seen.add(str(msg.get("type")))
    return collected


@asynccontextmanager
async def _running_fog_server(**overrides: Any) -> AsyncIterator[dict[str, Any]]:
    base = get_settings()
    key_prefix = f"test_fog_{uuid4().hex[:12]}"
    test_redis_url = _build_isolated_test_redis_url()

    settings_data = base.model_dump()
    settings_data.update(
        {
            "redis_url": test_redis_url,
            "redis_key_prefix": key_prefix,
            "ws_heartbeat_interval_sec": 0.5,
            "ws_heartbeat_timeout_sec": 0.5,
            "ws_send_timeout_sec": 1.0,
            "match_vision_radius": 2,
            "match_turn_timeout_sec": 10.0,
            "match_reconnect_timeout_sec": 10.0,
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

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    serve_task = asyncio.create_task(server.serve(sockets=[sock]))

    for _ in range(100):
        if server.started:
            break
        await asyncio.sleep(0.02)
    assert server.started

    created_user_ids: list[UUID] = []
    cleanup_redis: Redis = create_redis_client(test_redis_url)

    try:
        yield {
            "app": app,
            "ws_url": f"ws://127.0.0.1:{port}/ws",
            "session_maker": app.state.db_session_maker,
            "created_user_ids": created_user_ids,
        }
    finally:
        server.should_exit = True
        await serve_task
        sock.close()

        keys = [k async for k in cleanup_redis.scan_iter(match=f"{key_prefix}:*")]
        if keys:
            await cleanup_redis.delete(*keys)
        await cleanup_redis.aclose()

        if created_user_ids:
            from app.infrastructure.db.session import get_async_engine, get_session_maker

            engine = get_async_engine()
            maker = get_session_maker(engine)
            async with maker() as cleanup_session:
                await cleanup_session.execute(
                    text(
                        "DELETE FROM matches "
                        "WHERE player1_id = ANY(:uids) OR player2_id = ANY(:uids)"
                    ),
                    {"uids": created_user_ids},
                )
                await cleanup_session.execute(
                    text("DELETE FROM users WHERE id = ANY(:uids)"),
                    {"uids": created_user_ids},
                )
                await cleanup_session.commit()
            await engine.dispose()


async def test_fog_of_war_security_reconnect_memory_and_zero_sql_redis_during_turns() -> None:
    async with _running_fog_server(match_turn_timeout_sec=0.35) as env:
        app = env["app"]
        ws_url = env["ws_url"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        # 14x14 open maze, start=(0,0), exit=(13,13), vision_radius=2
        exit_coords = (13, 13)
        app.state.game_session_manager._maze_generator = _OpenGridGenerator(
            width=14,
            height=14,
            start=Position(x=0, y=0),
            exit_pos=Position(x=exit_coords[0], y=exit_coords[1]),
        )

        # Instrument SQLAlchemy queries and Redis execute_command calls
        sql_count = 0
        redis_count = 0

        @event.listens_for(app.state.db_engine.sync_engine, "before_cursor_execute")
        def _count_sql(*_args: Any, **_kwargs: Any) -> None:
            nonlocal sql_count
            sql_count += 1

        orig_execute_command = app.state.redis_client.execute_command

        async def _counting_execute_command(*args: Any, **kwargs: Any) -> Any:
            nonlocal redis_count
            redis_count += 1
            return await orig_execute_command(*args, **kwargs)

        app.state.redis_client.execute_command = _counting_execute_command

        p1 = await _create_db_user(session_maker, created_ids)
        p2 = await _create_db_user(session_maker, created_ids)
        t1 = create_access_token(p1.id, UserRole.PLAYER)
        t2 = create_access_token(p2.id, UserRole.PLAYER)

        p1_all_msgs: list[dict[str, Any]] = []
        p2_all_msgs: list[dict[str, Any]] = []

        ws1 = await websockets.connect(f"{ws_url}?token={t1}")
        ws2 = await websockets.connect(f"{ws_url}?token={t2}")
        try:
            await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            await _recv_recorded(ws1, p1_all_msgs)
            await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            s1, s2 = await asyncio.gather(
                _recv_recorded(ws1, p1_all_msgs),
                _recv_recorded(ws2, p2_all_msgs),
            )
            assert s1["type"] == "match.started"
            assert s2["type"] == "match.started"
            match_id = s1["payload"]["match_id"]

            # Sanity-check our instrumentation worked during connect/matchmaking
            assert sql_count > 0
            assert redis_count > 0

            # Reset counters strictly before in-match turn moves/resolution
            sql_count = 0
            redis_count = 0

            # Moves 1..3: P1 moves RIGHT to (3,0), P2 moves DOWN to (0,3) -> out of vision_radius=2
            for step_num in range(1, 4):
                await ws1.send(
                    json.dumps(
                        {
                            "type": "turn.move",
                            "payload": {"match_id": match_id, "direction": "RIGHT"},
                        }
                    )
                )
                await ws2.send(
                    json.dumps(
                        {
                            "type": "turn.move",
                            "payload": {"match_id": match_id, "direction": "DOWN"},
                        }
                    )
                )
                ev1, ev2 = await asyncio.gather(
                    _collect_recorded_until(ws1, p1_all_msgs, {"turn.accepted", "turn.state"}),
                    _collect_recorded_until(ws2, p2_all_msgs, {"turn.accepted", "turn.state"}),
                )
                st1 = next(m["payload"]["state"] for m in ev1 if m["type"] == "turn.state")
                st2 = next(m["payload"]["state"] for m in ev2 if m["type"] == "turn.state")
                if step_num == 3:
                    assert st1["opponent_pos"] is None
                    assert st2["opponent_pos"] is None

            # Also verify a timer-expired turn resolution uses 0 SQL and 0 Redis
            st1_skip, st2_skip = await asyncio.gather(
                _recv_recorded(ws1, p1_all_msgs, timeout=2.0),
                _recv_recorded(ws2, p2_all_msgs, timeout=2.0),
            )
            assert st1_skip["type"] == "turn.state"
            assert st2_skip["type"] == "turn.state"

            # Move 4: step closer -> (2,0) and (0,2), Chebyshev distance = 2 -> opponent visible again
            await ws1.send(
                json.dumps(
                    {"type": "turn.move", "payload": {"match_id": match_id, "direction": "LEFT"}}
                )
            )
            await ws2.send(
                json.dumps(
                    {"type": "turn.move", "payload": {"match_id": match_id, "direction": "UP"}}
                )
            )
            ev1_near, ev2_near = await asyncio.gather(
                _collect_recorded_until(ws1, p1_all_msgs, {"turn.accepted", "turn.state"}),
                _collect_recorded_until(ws2, p2_all_msgs, {"turn.accepted", "turn.state"}),
            )
            st1_near = next(m["payload"]["state"] for m in ev1_near if m["type"] == "turn.state")
            st2_near = next(m["payload"]["state"] for m in ev2_near if m["type"] == "turn.state")
            assert st1_near["opponent_pos"] == {"x": 0, "y": 2}
            assert st2_near["opponent_pos"] == {"x": 2, "y": 0}

            # STRICT INVARIANT: 0 SQL queries and 0 Redis commands during all turn resolutions
            assert sql_count == 0
            assert redis_count == 0

            # Reconnect memory isolation:
            # P1 saw (5, 0) (after moving RIGHT to (3,0), radius 2 reaches x=5), P2 never saw x=5.
            # P2 saw (0, 5) (after moving DOWN to (0,3), radius 2 reaches y=5), P1 never saw y=5.
            await ws1.close()
            await _recv_recorded(ws2, p2_all_msgs, timeout=2.0)  # player.disconnected

            async with websockets.connect(f"{ws_url}?token={t1}") as ws1_re:
                r1, r2 = await asyncio.gather(
                    _recv_recorded(ws1_re, p1_all_msgs, timeout=2.0),
                    _recv_recorded(ws2, p2_all_msgs, timeout=2.0),
                )
                p1_disc = {(c["x"], c["y"]) for c in r1["payload"]["state"]["discovered_cells"]}
                assert (5, 0) in p1_disc
                assert (0, 5) not in p1_disc
                assert r2["payload"]["state"]["discovered_cells"] is None

                # Now P2 disconnects & reconnects -> P2 gets only P2's memory
                await ws2.close()
                await _recv_recorded(ws1_re, p1_all_msgs, timeout=2.0)  # player.disconnected
                async with websockets.connect(f"{ws_url}?token={t2}") as ws2_re:
                    r2_back, r1_opp = await asyncio.gather(
                        _recv_recorded(ws2_re, p2_all_msgs, timeout=2.0),
                        _recv_recorded(ws1_re, p1_all_msgs, timeout=2.0),
                    )
                    p2_disc = {
                        (c["x"], c["y"]) for c in r2_back["payload"]["state"]["discovered_cells"]
                    }
                    assert (0, 5) in p2_disc
                    assert (5, 0) not in p2_disc
                    assert r1_opp["payload"]["state"]["discovered_cells"] is None
        finally:
            event.remove(app.state.db_engine.sync_engine, "before_cursor_execute", _count_sql)
            await ws1.close()
            await ws2.close()

        # Inspect EVERY single message received by both clients across the entire session
        assert len(p1_all_msgs) > 0 and len(p2_all_msgs) > 0
        for msg in p1_all_msgs + p2_all_msgs:
            _assert_no_forbidden_keys(msg)
            msg_type = msg.get("type")
            if msg_type in {"match.started", "turn.state", "player.reconnected"}:
                _assert_fog_state_safe(msg["payload"]["state"], exit_pos=exit_coords)


async def test_exit_flag_hidden_until_entering_vision_radius() -> None:
    async with _running_fog_server(match_turn_timeout_sec=10.0) as env:
        app = env["app"]
        ws_url = env["ws_url"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        exit_coords = (4, 4)
        app.state.game_session_manager._maze_generator = _OpenGridGenerator(
            width=5,
            height=5,
            start=Position(x=0, y=0),
            exit_pos=Position(x=4, y=4),
        )

        p1 = await _create_db_user(session_maker, created_ids)
        p2 = await _create_db_user(session_maker, created_ids)
        t1 = create_access_token(p1.id, UserRole.PLAYER)
        t2 = create_access_token(p2.id, UserRole.PLAYER)
        p1_msgs: list[dict[str, Any]] = []
        p2_msgs: list[dict[str, Any]] = []

        async with (
            websockets.connect(f"{ws_url}?token={t1}") as ws1,
            websockets.connect(f"{ws_url}?token={t2}") as ws2,
        ):
            await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            await _recv_recorded(ws1, p1_msgs)
            await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            s1, _ = await asyncio.gather(
                _recv_recorded(ws1, p1_msgs),
                _recv_recorded(ws2, p2_msgs),
            )
            match_id = s1["payload"]["match_id"]
            assert not any(c["is_exit"] for c in s1["payload"]["state"]["visible_cells"])

            # P1 moves (0,0) -> (1,0) -> (2,0) -> (2,1) -> (2,2); P2 stays at (0,0) via LEFT into border
            for d1 in ("RIGHT", "RIGHT", "DOWN", "DOWN"):
                await ws1.send(
                    json.dumps(
                        {"type": "turn.move", "payload": {"match_id": match_id, "direction": d1}}
                    )
                )
                await ws2.send(
                    json.dumps(
                        {
                            "type": "turn.move",
                            "payload": {"match_id": match_id, "direction": "LEFT"},
                        }
                    )
                )
                ev1, _ = await asyncio.gather(
                    _collect_recorded_until(ws1, p1_msgs, {"turn.accepted", "turn.state"}),
                    _collect_recorded_until(ws2, p2_msgs, {"turn.accepted", "turn.state"}),
                )

            last_p1 = next(m["payload"]["state"] for m in ev1 if m["type"] == "turn.state")
            exit_cells = [c for c in last_p1["visible_cells"] if c["is_exit"]]
            assert len(exit_cells) == 1
            assert (exit_cells[0]["x"], exit_cells[0]["y"]) == exit_coords

        for msg in p1_msgs + p2_msgs:
            _assert_no_forbidden_keys(msg)
            if msg.get("type") in {"match.started", "turn.state", "player.reconnected"}:
                _assert_fog_state_safe(msg["payload"]["state"], exit_pos=exit_coords)
