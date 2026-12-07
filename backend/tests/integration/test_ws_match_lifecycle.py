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
from sqlalchemy import select, text

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.domain.enums import DifficultyLevel, MatchOutcome, MatchStatus, UserRole, UserStatus
from app.gateway.dependencies import DatabaseMatchLifecycleHandler
from app.infrastructure.db.models import MatchModel, UserModel
from app.infrastructure.redis.client import create_redis_client
from app.main import create_app
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import PlayerOutcome, Position
from app.modules.game_engine.maze import MazeGenerator, MazeGrid, _BitMatrix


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
    created_user_ids: list[UUID],
) -> UserModel:
    user = UserModel(
        id=uuid4(),
        username=f"lc_{uuid4().hex[:10]}",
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


async def _recv_non_ping(ws: Any, *, timeout: float = 4.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while True:
        remaining = max(0.05, deadline - time.monotonic())
        raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
        msg = json.loads(raw)
        if msg.get("type") == "ping":
            await ws.send(json.dumps({"type": "pong", "payload": {}}))
            continue
        return msg


async def _collect_until(
    ws: Any,
    target_types: set[str],
    *,
    timeout: float = 4.0,
) -> list[dict[str, Any]]:
    """Collect non-ping WS messages until all target_types have been seen at least once."""
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()
    deadline = time.monotonic() + timeout
    while not target_types.issubset(seen):
        remaining = max(0.05, deadline - time.monotonic())
        msg = await _recv_non_ping(ws, timeout=remaining)
        collected.append(msg)
        seen.add(str(msg.get("type")))
    return collected


class _FixedOpenMazeGenerator(MazeGenerator):
    """Test-only deterministic generator creating an open grid with known start/exit."""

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


@asynccontextmanager
async def _running_lifecycle_server(**overrides: Any) -> AsyncIterator[dict[str, Any]]:
    base = get_settings()
    key_prefix = f"test_lc_{uuid4().hex[:12]}"
    test_redis_url = _build_isolated_test_redis_url()

    settings_data = base.model_dump()
    settings_data.update(
        {
            "redis_url": test_redis_url,
            "redis_key_prefix": key_prefix,
            "ws_heartbeat_interval_sec": 0.5,
            "ws_heartbeat_timeout_sec": 0.5,
            "ws_send_timeout_sec": 1.0,
            "match_turn_timeout_sec": 15.0,
            "match_reconnect_timeout_sec": 30.0,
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
            "settings": test_settings,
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


async def test_match_start_persists_running_row_and_turns_resolve_fast() -> None:
    async with _running_lifecycle_server() as env:
        ws_url = env["ws_url"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        p1 = await _create_db_user(session_maker, created_ids)
        p2 = await _create_db_user(session_maker, created_ids)
        t1 = create_access_token(p1.id, UserRole.PLAYER)
        t2 = create_access_token(p2.id, UserRole.PLAYER)

        async with (
            websockets.connect(f"{ws_url}?token={t1}") as ws1,
            websockets.connect(f"{ws_url}?token={t2}") as ws2,
        ):
            await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "medium"}}))
            assert (await _recv_non_ping(ws1))["type"] == "queue.joined"

            await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "medium"}}))
            s1, s2 = await asyncio.gather(_recv_non_ping(ws1), _recv_non_ping(ws2))
            assert s1["type"] == "match.started"
            assert s2["type"] == "match.started"

            match_id = UUID(s1["payload"]["match_id"])
            assert match_id == UUID(s2["payload"]["match_id"])

            # Verify PostgreSQL contains exactly 1 RUNNING row with 0/0 points and seed
            async with session_maker() as db_sess:
                rows = (
                    await db_sess.execute(
                        select(MatchModel).where(MatchModel.id == match_id)
                    )
                ).scalars().all()
            assert len(rows) == 1
            row = rows[0]
            assert row.player1_id == p1.id
            assert row.player2_id == p2.id
            assert row.level == DifficultyLevel.MEDIUM.value
            assert row.status == MatchStatus.RUNNING.value
            assert row.p1_points == 0
            assert row.p2_points == 0
            assert row.outcome is None
            assert row.seed is not None

            # Series of turns: turn.accepted + turn.state within soft < 0.5s bound
            for expected_turn, (d1, d2) in enumerate(
                [("RIGHT", "LEFT"), ("DOWN", "UP")], start=2
            ):
                await ws1.send(
                    json.dumps(
                        {
                            "type": "turn.move",
                            "payload": {"match_id": str(match_id), "direction": d1},
                        }
                    )
                )
                acc1 = await _recv_non_ping(ws1)
                assert acc1 == {"type": "turn.accepted", "payload": {"match_id": str(match_id)}}

                t_before = time.monotonic()
                await ws2.send(
                    json.dumps(
                        {
                            "type": "turn.move",
                            "payload": {"match_id": str(match_id), "direction": d2},
                        }
                    )
                )
                m2_msgs, m1_msgs = await asyncio.gather(
                    _collect_until(ws2, {"turn.accepted", "turn.state"}),
                    _collect_until(ws1, {"turn.state"}),
                )
                elapsed = time.monotonic() - t_before
                assert elapsed < 0.5

                st1 = next(m for m in m1_msgs if m["type"] == "turn.state")
                st2 = next(m for m in m2_msgs if m["type"] == "turn.state")
                assert any(m["type"] == "turn.accepted" for m in m2_msgs)
                assert st1["payload"]["state"]["turn_number"] == expected_turn
                assert st2["payload"]["state"]["turn_number"] == expected_turn
                assert st1["payload"]["state"]["match_id"] == str(match_id)


async def test_winning_move_sends_turn_state_strictly_before_match_finished() -> None:
    async with _running_lifecycle_server() as env:
        app = env["app"]
        ws_url = env["ws_url"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        # Test-only generator: 4x4 open grid, start=(0,0), exit=(1,0)
        app.state.game_session_manager._maze_generator = _FixedOpenMazeGenerator(
            width=4,
            height=4,
            start=Position(x=0, y=0),
            exit_pos=Position(x=1, y=0),
        )

        p1 = await _create_db_user(session_maker, created_ids)
        p2 = await _create_db_user(session_maker, created_ids)
        t1 = create_access_token(p1.id, UserRole.PLAYER)
        t2 = create_access_token(p2.id, UserRole.PLAYER)

        async with (
            websockets.connect(f"{ws_url}?token={t1}") as ws1,
            websockets.connect(f"{ws_url}?token={t2}") as ws2,
        ):
            await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            await _recv_non_ping(ws1)
            await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            s1, _ = await asyncio.gather(_recv_non_ping(ws1), _recv_non_ping(ws2))
            match_id = s1["payload"]["match_id"]

            # P1 steps RIGHT onto exit (1, 0); P2 steps DOWN to (0, 1)
            await ws1.send(
                json.dumps(
                    {"type": "turn.move", "payload": {"match_id": match_id, "direction": "RIGHT"}}
                )
            )
            assert (await _recv_non_ping(ws1))["type"] == "turn.accepted"

            await ws2.send(
                json.dumps(
                    {"type": "turn.move", "payload": {"match_id": match_id, "direction": "DOWN"}}
                )
            )
            p1_events, p2_events = await asyncio.gather(
                _collect_until(ws1, {"turn.state", "match.finished"}),
                _collect_until(ws2, {"turn.accepted", "turn.state", "match.finished"}),
            )

            p1_types = [m["type"] for m in p1_events]
            p2_types = [m["type"] for m in p2_events]
            assert p1_types.index("turn.state") < p1_types.index("match.finished")
            assert p2_types.index("turn.state") < p2_types.index("match.finished")

            p1_fin = next(m for m in p1_events if m["type"] == "match.finished")
            p2_fin = next(m for m in p2_events if m["type"] == "match.finished")
            assert p1_fin["payload"] == {
                "match_id": match_id,
                "outcome": PlayerOutcome.WIN.value,
                "points_delta": 0,
            }
            assert p2_fin["payload"] == {
                "match_id": match_id,
                "outcome": PlayerOutcome.LOSS.value,
                "points_delta": 0,
            }


async def test_turn_timer_expiry_records_skip_and_advances_turn() -> None:
    async with _running_lifecycle_server(match_turn_timeout_sec=0.15) as env:
        ws_url = env["ws_url"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        p1 = await _create_db_user(session_maker, created_ids)
        p2 = await _create_db_user(session_maker, created_ids)
        t1 = create_access_token(p1.id, UserRole.PLAYER)
        t2 = create_access_token(p2.id, UserRole.PLAYER)

        async with (
            websockets.connect(f"{ws_url}?token={t1}") as ws1,
            websockets.connect(f"{ws_url}?token={t2}") as ws2,
        ):
            await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            await _recv_non_ping(ws1)
            await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            s1, _ = await asyncio.gather(_recv_non_ping(ws1), _recv_non_ping(ws2))
            start_pos = s1["payload"]["state"]["position"]

            # Neither player sends a move -> timer expires -> both receive turn.state for turn 2
            st1, st2 = await asyncio.gather(
                _recv_non_ping(ws1, timeout=2.0),
                _recv_non_ping(ws2, timeout=2.0),
            )
            assert st1["type"] == "turn.state"
            assert st2["type"] == "turn.state"
            assert st1["payload"]["state"]["turn_number"] == 2
            assert st2["payload"]["state"]["turn_number"] == 2
            assert st1["payload"]["state"]["position"] == start_pos
            assert st2["payload"]["state"]["position"] == start_pos


async def test_disconnect_pauses_db_and_reconnect_resumes_with_discovered_cells() -> None:
    async with _running_lifecycle_server(
        match_turn_timeout_sec=10.0,
        match_reconnect_timeout_sec=5.0,
    ) as env:
        app = env["app"]
        ws_url = env["ws_url"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        app.state.game_session_manager._maze_generator = _FixedOpenMazeGenerator(
            width=8,
            height=8,
            start=Position(x=0, y=0),
            exit_pos=Position(x=7, y=7),
        )

        p1 = await _create_db_user(session_maker, created_ids)
        p2 = await _create_db_user(session_maker, created_ids)
        t1 = create_access_token(p1.id, UserRole.PLAYER)
        t2 = create_access_token(p2.id, UserRole.PLAYER)

        ws1 = await websockets.connect(f"{ws_url}?token={t1}")
        ws2 = await websockets.connect(f"{ws_url}?token={t2}")
        try:
            await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            await _recv_non_ping(ws1)
            await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            s1, _ = await asyncio.gather(_recv_non_ping(ws1), _recv_non_ping(ws2))
            match_id = UUID(s1["payload"]["match_id"])

            # Play 1 turn so P1 moves RIGHT and expands discovered_cells
            await ws1.send(
                json.dumps(
                    {
                        "type": "turn.move",
                        "payload": {"match_id": str(match_id), "direction": "RIGHT"},
                    }
                )
            )
            await ws2.send(
                json.dumps(
                    {
                        "type": "turn.move",
                        "payload": {"match_id": str(match_id), "direction": "DOWN"},
                    }
                )
            )
            await asyncio.gather(
                _collect_until(ws1, {"turn.accepted", "turn.state"}),
                _collect_until(ws2, {"turn.accepted", "turn.state"}),
            )

            # P1 disconnects -> P2 gets player.disconnected, DB becomes PAUSED
            await ws1.close()
            disc = await _recv_non_ping(ws2, timeout=3.0)
            assert disc["type"] == "player.disconnected"
            assert disc["payload"]["match_id"] == str(match_id)
            assert "reconnect_deadline_utc" in disc["payload"]

            for _ in range(50):
                async with session_maker() as db_sess:
                    status_val = (
                        await db_sess.execute(
                            select(MatchModel.status).where(MatchModel.id == match_id)
                        )
                    ).scalar_one()
                if status_val == MatchStatus.PAUSED.value:
                    break
                await asyncio.sleep(0.02)
            assert status_val == MatchStatus.PAUSED.value

            # P1 reconnects -> P1 gets discovered_cells, P2 gets updated deadline, DB RUNNING
            async with websockets.connect(f"{ws_url}?token={t1}") as ws1_re:
                r1, r2 = await asyncio.gather(
                    _recv_non_ping(ws1_re, timeout=3.0),
                    _recv_non_ping(ws2, timeout=3.0),
                )
                assert r1["type"] == "player.reconnected"
                assert r2["type"] == "player.reconnected"

                r1_state = r1["payload"]["state"]
                r2_state = r2["payload"]["state"]
                assert r1_state["position"] == {"x": 1, "y": 0}
                assert r1_state["discovered_cells"] is not None
                discovered_coords = {(c["x"], c["y"]) for c in r1_state["discovered_cells"]}
                assert (3, 0) in discovered_coords  # Revealed only after moving RIGHT to (1,0)
                assert r1_state["status"] == MatchStatus.RUNNING.value

                assert r2_state["discovered_cells"] is None
                assert r2_state["turn_deadline_utc"] is not None
                assert r2_state["status"] == MatchStatus.RUNNING.value

                for _ in range(50):
                    async with session_maker() as db_sess:
                        status_val = (
                            await db_sess.execute(
                                select(MatchModel.status).where(MatchModel.id == match_id)
                            )
                        ).scalar_one()
                    if status_val == MatchStatus.RUNNING.value:
                        break
                    await asyncio.sleep(0.02)
                assert status_val == MatchStatus.RUNNING.value
        finally:
            await ws1.close()
            await ws2.close()


async def test_reconnect_timeout_sends_tech_win_and_tech_loss() -> None:
    async with _running_lifecycle_server(
        match_turn_timeout_sec=10.0,
        match_reconnect_timeout_sec=0.2,
    ) as env:
        app = env["app"]
        ws_url = env["ws_url"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        recorded_finished: list[tuple[UUID, PlayerOutcome, int]] = []
        orig_send_finished = app.state.ws_manager.send_match_finished

        async def _spy_send_finished(
            user_id: UUID,
            match_id: UUID,
            outcome: PlayerOutcome,
            points_delta: int,
        ) -> None:
            recorded_finished.append((user_id, outcome, points_delta))
            await orig_send_finished(user_id, match_id, outcome, points_delta)

        app.state.ws_manager.send_match_finished = _spy_send_finished  # type: ignore[method-assign]

        p1 = await _create_db_user(session_maker, created_ids)
        p2 = await _create_db_user(session_maker, created_ids)
        t1 = create_access_token(p1.id, UserRole.PLAYER)
        t2 = create_access_token(p2.id, UserRole.PLAYER)

        ws1 = await websockets.connect(f"{ws_url}?token={t1}")
        async with websockets.connect(f"{ws_url}?token={t2}") as ws2:
            await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            await _recv_non_ping(ws1)
            await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            s1, _ = await asyncio.gather(_recv_non_ping(ws1), _recv_non_ping(ws2))
            match_id = s1["payload"]["match_id"]

            await ws1.close()
            events = await _collect_until(ws2, {"player.disconnected", "match.finished"}, timeout=3.0)
            fin = next(m for m in events if m["type"] == "match.finished")
            assert fin["payload"] == {
                "match_id": match_id,
                "outcome": PlayerOutcome.TECH_WIN.value,
                "points_delta": 0,
            }

        assert (p2.id, PlayerOutcome.TECH_WIN, 0) in recorded_finished
        assert (p1.id, PlayerOutcome.TECH_LOSS, 0) in recorded_finished
        assert not app.state.game_session_manager.is_in_match(p1.id)
        assert not app.state.game_session_manager.is_in_match(p2.id)


async def test_startup_aborts_stale_running_and_paused_matches_in_db() -> None:
    async with _running_lifecycle_server() as env:
        settings = env["settings"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        p1 = await _create_db_user(session_maker, created_ids)
        p2 = await _create_db_user(session_maker, created_ids)
        m_running = uuid4()
        m_paused = uuid4()
        m_cancelled = uuid4()

        async with session_maker() as db_sess:
            db_sess.add_all(
                [
                    MatchModel(
                        id=m_running,
                        player1_id=p1.id,
                        player2_id=p2.id,
                        level=DifficultyLevel.EASY.value,
                        status=MatchStatus.RUNNING.value,
                        seed=111,
                        p1_points=0,
                        p2_points=0,
                    ),
                    MatchModel(
                        id=m_paused,
                        player1_id=p1.id,
                        player2_id=p2.id,
                        level=DifficultyLevel.MEDIUM.value,
                        status=MatchStatus.PAUSED.value,
                        seed=222,
                        p1_points=0,
                        p2_points=0,
                    ),
                    MatchModel(
                        id=m_cancelled,
                        player1_id=p1.id,
                        player2_id=p2.id,
                        level=DifficultyLevel.HARD.value,
                        status=MatchStatus.CANCELLED.value,
                        outcome=MatchOutcome.WIN.value,
                        winner_id=p1.id,
                        seed=333,
                        p1_points=3,
                        p2_points=0,
                    ),
                ]
            )
            await db_sess.commit()

        # Simulate backend restart entering lifespan of a new app instance
        restarted_app = create_app(settings=settings)
        async with (
            restarted_app.router.lifespan_context(restarted_app),
            restarted_app.state.db_session_maker() as check_sess,
        ):
            rows = {
                    row.id: row
                    for row in (
                        await check_sess.execute(
                            select(MatchModel).where(
                                MatchModel.id.in_([m_running, m_paused, m_cancelled])
                            )
                        )
                    )
                    .scalars()
                    .all()
                }

        for mid in (m_running, m_paused):
            assert rows[mid].status == MatchStatus.FINISHED.value
            assert rows[mid].outcome == MatchOutcome.ABORTED.value
            assert rows[mid].winner_id is None
            assert rows[mid].p1_points == 0
            assert rows[mid].p2_points == 0
            assert rows[mid].finished_at is not None

        # Non-active match must stay untouched
        assert rows[m_cancelled].status == MatchStatus.CANCELLED.value
        assert rows[m_cancelled].outcome == MatchOutcome.WIN.value
        assert rows[m_cancelled].p1_points == 3


async def test_db_persistence_error_logs_without_crashing_match() -> None:
    async with _running_lifecycle_server() as env:
        app = env["app"]
        ws_url = env["ws_url"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        class _BrokenSessionCtx:
            async def __aenter__(self) -> Any:
                raise RuntimeError("Simulated PostgreSQL connection failure")

            async def __aexit__(self, *args: object) -> None:
                return None

        broken_handler = DatabaseMatchLifecycleHandler(lambda: _BrokenSessionCtx())  # type: ignore[arg-type]
        app.state.game_session_manager._lifecycle_handler = broken_handler

        p1 = await _create_db_user(session_maker, created_ids)
        p2 = await _create_db_user(session_maker, created_ids)
        t1 = create_access_token(p1.id, UserRole.PLAYER)
        t2 = create_access_token(p2.id, UserRole.PLAYER)

        async with (
            websockets.connect(f"{ws_url}?token={t1}") as ws1,
            websockets.connect(f"{ws_url}?token={t2}") as ws2,
        ):
            await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            await _recv_non_ping(ws1)
            await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            s1, s2 = await asyncio.gather(_recv_non_ping(ws1), _recv_non_ping(ws2))
            assert s1["type"] == "match.started"
            assert s2["type"] == "match.started"
            match_id = s1["payload"]["match_id"]

            # Match remains fully playable even though DB persistence failed
            await ws1.send(
                json.dumps(
                    {"type": "turn.move", "payload": {"match_id": match_id, "direction": "RIGHT"}}
                )
            )
            await ws2.send(
                json.dumps(
                    {"type": "turn.move", "payload": {"match_id": match_id, "direction": "DOWN"}}
                )
            )
            m1, m2 = await asyncio.gather(
                _collect_until(ws1, {"turn.accepted", "turn.state"}),
                _collect_until(ws2, {"turn.accepted", "turn.state"}),
            )
            assert any(m["type"] == "turn.state" for m in m1)
            assert any(m["type"] == "turn.state" for m in m2)
