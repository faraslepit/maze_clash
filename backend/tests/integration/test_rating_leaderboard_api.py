import asyncio
import json
import socket
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import httpx
import pytest
import uvicorn
import websockets
from redis.asyncio import Redis
from sqlalchemy import event, select, text

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.domain.enums import DifficultyLevel, MatchOutcome, MatchStatus, UserRole, UserStatus
from app.infrastructure.db.models import MatchModel, UserModel
from app.infrastructure.db.repositories import (
    SQLAlchemyMatchRepository,
    SQLAlchemyUserRepository,
)
from app.infrastructure.db.session import get_async_engine, get_session_maker
from app.infrastructure.redis.adapters import RedisCacheAndQueueAdapter
from app.infrastructure.redis.client import create_redis_client
from app.main import create_app
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import PlayerOutcome, Position
from app.modules.game_engine.maze import MazeGenerator, MazeGrid, _BitMatrix
from app.modules.rating.service import RatingService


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
    """Test-only generator creating an open grid with deterministic start/exit."""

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
async def _db_env() -> AsyncIterator[dict[str, Any]]:
    engine = get_async_engine()
    session_maker = get_session_maker(engine)
    created_user_ids: list[UUID] = []
    try:
        yield {"session_maker": session_maker, "created_user_ids": created_user_ids}
    finally:
        if created_user_ids:
            async with session_maker() as cleanup:
                await cleanup.execute(
                    text(
                        "DELETE FROM matches "
                        "WHERE player1_id = ANY(:uids) OR player2_id = ANY(:uids)"
                    ),
                    {"uids": created_user_ids},
                )
                await cleanup.execute(
                    text("DELETE FROM users WHERE id = ANY(:uids)"),
                    {"uids": created_user_ids},
                )
                await cleanup.commit()
        await engine.dispose()


async def _create_user(
    session_maker: Any,
    created_user_ids: list[UUID],
    *,
    total_points: int = 0,
) -> UserModel:
    user = UserModel(
        id=uuid4(),
        username=f"rt_{uuid4().hex[:10]}",
        password_hash="argon2id$test",
        role=UserRole.PLAYER.value,
        status=UserStatus.ACTIVE.value,
        total_points=total_points,
    )
    async with session_maker() as session:
        session.add(user)
        await session.commit()
    created_user_ids.append(user.id)
    return user


async def _create_match_row(
    session_maker: Any,
    p1_id: UUID,
    p2_id: UUID,
    *,
    status: MatchStatus = MatchStatus.RUNNING,
    outcome: MatchOutcome | None = None,
    winner_id: UUID | None = None,
    p1_points: int = 0,
    p2_points: int = 0,
) -> MatchModel:
    match = MatchModel(
        id=uuid4(),
        player1_id=p1_id,
        player2_id=p2_id,
        level=DifficultyLevel.EASY.value,
        status=status.value,
        outcome=outcome.value if outcome is not None else None,
        winner_id=winner_id,
        seed=424242,
        p1_points=p1_points,
        p2_points=p2_points,
    )
    async with session_maker() as session:
        session.add(match)
        await session.commit()
    return match


async def test_finalize_match_all_outcomes_persist_and_award_points_in_postgres() -> None:
    async with _db_env() as env:
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        p1 = await _create_user(session_maker, created_ids, total_points=10)
        p2 = await _create_user(session_maker, created_ids, total_points=5)

        m_win = await _create_match_row(session_maker, p1.id, p2.id, status=MatchStatus.RUNNING)
        m_draw = await _create_match_row(session_maker, p1.id, p2.id, status=MatchStatus.RUNNING)
        m_tech = await _create_match_row(session_maker, p1.id, p2.id, status=MatchStatus.PAUSED)
        m_abort = await _create_match_row(session_maker, p1.id, p2.id, status=MatchStatus.RUNNING)

        async def _run(mid: UUID, outcome: MatchOutcome, winner: UUID | None) -> dict[UUID, int]:
            async with session_maker() as session:
                service = RatingService(
                    match_repo=SQLAlchemyMatchRepository(session),
                    commit=session.commit,
                )
                return dict(await service.finalize_match(mid, outcome, winner))

        assert await _run(m_win.id, MatchOutcome.WIN, p1.id) == {p1.id: 3, p2.id: 0}
        assert await _run(m_draw.id, MatchOutcome.DRAW, None) == {p1.id: 1, p2.id: 1}
        assert await _run(m_tech.id, MatchOutcome.TECH_WIN, p2.id) == {p1.id: 0, p2.id: 3}
        assert await _run(m_abort.id, MatchOutcome.ABORTED, None) == {p1.id: 0, p2.id: 0}

        async with session_maker() as check_session:
            u1 = (
                await check_session.execute(select(UserModel).where(UserModel.id == p1.id))
            ).scalar_one()
            u2 = (
                await check_session.execute(select(UserModel).where(UserModel.id == p2.id))
            ).scalar_one()
            # p1: 10 + 3 (WIN) + 1 (DRAW) + 0 + 0 = 14
            # p2: 5 + 0 + 1 (DRAW) + 3 (TECH_WIN) + 0 = 9
            assert u1.total_points == 14
            assert u2.total_points == 9

            rows = {
                m.id: m
                for m in (
                    await check_session.execute(
                        select(MatchModel).where(
                            MatchModel.id.in_([m_win.id, m_draw.id, m_tech.id, m_abort.id])
                        )
                    )
                )
                .scalars()
                .all()
            }

        assert rows[m_win.id].status == MatchStatus.FINISHED.value
        assert rows[m_win.id].outcome == MatchOutcome.WIN.value
        assert rows[m_win.id].winner_id == p1.id
        assert rows[m_win.id].p1_points == 3
        assert rows[m_win.id].p2_points == 0
        assert rows[m_win.id].finished_at is not None

        assert rows[m_draw.id].status == MatchStatus.FINISHED.value
        assert rows[m_draw.id].outcome == MatchOutcome.DRAW.value
        assert rows[m_draw.id].winner_id is None
        assert rows[m_draw.id].p1_points == 1
        assert rows[m_draw.id].p2_points == 1
        assert rows[m_draw.id].finished_at is not None

        assert rows[m_tech.id].status == MatchStatus.FINISHED.value
        assert rows[m_tech.id].outcome == MatchOutcome.TECH_WIN.value
        assert rows[m_tech.id].winner_id == p2.id
        assert rows[m_tech.id].p1_points == 0
        assert rows[m_tech.id].p2_points == 3
        assert rows[m_tech.id].finished_at is not None

        assert rows[m_abort.id].status == MatchStatus.FINISHED.value
        assert rows[m_abort.id].outcome == MatchOutcome.ABORTED.value
        assert rows[m_abort.id].winner_id is None
        assert rows[m_abort.id].p1_points == 0
        assert rows[m_abort.id].p2_points == 0
        assert rows[m_abort.id].finished_at is not None


async def test_finalize_match_acid_rollback_on_user_points_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _db_env() as env:
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        p1 = await _create_user(session_maker, created_ids, total_points=7)
        p2 = await _create_user(session_maker, created_ids, total_points=4)
        match_row = await _create_match_row(session_maker, p1.id, p2.id, status=MatchStatus.PAUSED)

        original_add_points = SQLAlchemyUserRepository.add_points
        call_count = 0

        async def _fail_on_second_player(
            self: SQLAlchemyUserRepository, user_id: UUID, delta: int
        ) -> int:
            nonlocal call_count
            call_count += 1
            if call_count == 2:
                raise RuntimeError("Simulated DB failure while updating second player points")
            return await original_add_points(self, user_id, delta)

        monkeypatch.setattr(SQLAlchemyUserRepository, "add_points", _fail_on_second_player)

        async with session_maker() as session:
            service = RatingService(
                match_repo=SQLAlchemyMatchRepository(session),
                commit=session.commit,
            )
            with pytest.raises(RuntimeError, match="Simulated DB failure"):
                await service.finalize_match(match_row.id, MatchOutcome.DRAW, None)

        assert call_count == 2

        # Verify full rollback: match stays PAUSED with 0/0, neither user got +1
        async with session_maker() as check_session:
            persisted_match = (
                await check_session.execute(select(MatchModel).where(MatchModel.id == match_row.id))
            ).scalar_one()
            u1 = (
                await check_session.execute(select(UserModel).where(UserModel.id == p1.id))
            ).scalar_one()
            u2 = (
                await check_session.execute(select(UserModel).where(UserModel.id == p2.id))
            ).scalar_one()

        assert persisted_match.status == MatchStatus.PAUSED.value
        assert persisted_match.outcome is None
        assert persisted_match.winner_id is None
        assert persisted_match.p1_points == 0
        assert persisted_match.p2_points == 0
        assert persisted_match.finished_at is None
        assert u1.total_points == 7
        assert u2.total_points == 4


async def test_finalize_match_idempotency_and_concurrency_in_postgres() -> None:
    async with _db_env() as env:
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        p1 = await _create_user(session_maker, created_ids, total_points=0)
        p2 = await _create_user(session_maker, created_ids, total_points=0)
        m1 = await _create_match_row(session_maker, p1.id, p2.id, status=MatchStatus.RUNNING)
        m_concurrent = await _create_match_row(
            session_maker, p1.id, p2.id, status=MatchStatus.RUNNING
        )
        m_cancelled = await _create_match_row(
            session_maker,
            p1.id,
            p2.id,
            status=MatchStatus.CANCELLED,
            outcome=MatchOutcome.WIN,
            winner_id=p1.id,
            p1_points=3,
            p2_points=0,
        )

        # Sequential repeat via RatingService
        async with session_maker() as s1:
            svc1 = RatingService(
                match_repo=SQLAlchemyMatchRepository(s1),
                commit=s1.commit,
            )
            first = await svc1.finalize_match(m1.id, MatchOutcome.WIN, p1.id)
        async with session_maker() as s2:
            svc2 = RatingService(
                match_repo=SQLAlchemyMatchRepository(s2),
                commit=s2.commit,
            )
            second = await svc2.finalize_match(m1.id, MatchOutcome.WIN, p1.id)

        assert dict(first) == {p1.id: 3, p2.id: 0}
        assert dict(second) == {p1.id: 3, p2.id: 0}

        # Direct repository concurrent save_with_points calls
        async def _direct_save(mid: UUID) -> tuple[int, int]:
            async with session_maker() as sess:
                saved = await SQLAlchemyMatchRepository(sess).save_with_points(
                    mid, MatchOutcome.DRAW, None, 1, 1
                )
                await sess.commit()
                return saved.p1_points, saved.p2_points

        res_a, res_b = await asyncio.gather(
            _direct_save(m_concurrent.id),
            _direct_save(m_concurrent.id),
        )
        assert res_a == (1, 1)
        assert res_b == (1, 1)

        # CANCELLED match returns 0/0 and never awards points
        async with session_maker() as s3:
            svc3 = RatingService(
                match_repo=SQLAlchemyMatchRepository(s3),
                commit=s3.commit,
            )
            cancelled_res = await svc3.finalize_match(m_cancelled.id, MatchOutcome.WIN, p1.id)
        assert dict(cancelled_res) == {p1.id: 0, p2.id: 0}

        async with session_maker() as check_session:
            u1 = (
                await check_session.execute(select(UserModel).where(UserModel.id == p1.id))
            ).scalar_one()
            u2 = (
                await check_session.execute(select(UserModel).where(UserModel.id == p2.id))
            ).scalar_one()
        # p1: 3 (m1) + 1 (m_concurrent) = 4; p2: 0 (m1) + 1 (m_concurrent) = 1
        assert u1.total_points == 4
        assert u2.total_points == 1


@asynccontextmanager
async def _running_ws_server() -> AsyncIterator[dict[str, Any]]:
    base = get_settings()
    key_prefix = f"test_rt_{uuid4().hex[:12]}"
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
            engine = get_async_engine()
            maker = get_session_maker(engine)
            async with maker() as cleanup:
                await cleanup.execute(
                    text(
                        "DELETE FROM matches "
                        "WHERE player1_id = ANY(:uids) OR player2_id = ANY(:uids)"
                    ),
                    {"uids": created_user_ids},
                )
                await cleanup.execute(
                    text("DELETE FROM users WHERE id = ANY(:uids)"),
                    {"uids": created_user_ids},
                )
                await cleanup.commit()
            await engine.dispose()


async def test_finalize_ws_match_win_and_draw_updates_db_and_notifies_points_delta() -> None:
    async with _running_ws_server() as env:
        app = env["app"]
        ws_url = env["ws_url"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        app.state.game_session_manager._maze_generator = _FixedOpenMazeGenerator(
            width=4,
            height=4,
            start=Position(x=0, y=0),
            exit_pos=Position(x=1, y=0),
        )

        p1 = await _create_user(session_maker, created_ids, total_points=0)
        p2 = await _create_user(session_maker, created_ids, total_points=0)
        t1 = create_access_token(p1.id, UserRole.PLAYER)
        t2 = create_access_token(p2.id, UserRole.PLAYER)

        async with (
            websockets.connect(f"{ws_url}?token={t1}") as ws1,
            websockets.connect(f"{ws_url}?token={t2}") as ws2,
        ):
            # Match 1: P1 wins (+3 / 0)
            await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            await _recv_non_ping(ws1)
            await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            s1, _ = await asyncio.gather(_recv_non_ping(ws1), _recv_non_ping(ws2))
            match1_id = s1["payload"]["match_id"]

            await ws1.send(
                json.dumps(
                    {"type": "turn.move", "payload": {"match_id": match1_id, "direction": "RIGHT"}}
                )
            )
            await ws2.send(
                json.dumps(
                    {"type": "turn.move", "payload": {"match_id": match1_id, "direction": "DOWN"}}
                )
            )
            ev1, ev2 = await asyncio.gather(
                _collect_until(ws1, {"turn.accepted", "turn.state", "match.finished"}),
                _collect_until(ws2, {"turn.accepted", "turn.state", "match.finished"}),
            )
            assert [m["type"] for m in ev1].index("turn.state") < [m["type"] for m in ev1].index(
                "match.finished"
            )
            fin1 = next(m for m in ev1 if m["type"] == "match.finished")
            fin2 = next(m for m in ev2 if m["type"] == "match.finished")
            assert fin1["payload"] == {
                "match_id": match1_id,
                "outcome": PlayerOutcome.WIN.value,
                "points_delta": 3,
            }
            assert fin2["payload"] == {
                "match_id": match1_id,
                "outcome": PlayerOutcome.LOSS.value,
                "points_delta": 0,
            }

            # Match 2: both step onto exit (1, 0) simultaneously -> DRAW (+1 / +1)
            await ws1.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            await _recv_non_ping(ws1)
            await ws2.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
            s2_start, _ = await asyncio.gather(_recv_non_ping(ws1), _recv_non_ping(ws2))
            match2_id = s2_start["payload"]["match_id"]

            await ws1.send(
                json.dumps(
                    {"type": "turn.move", "payload": {"match_id": match2_id, "direction": "RIGHT"}}
                )
            )
            await ws2.send(
                json.dumps(
                    {"type": "turn.move", "payload": {"match_id": match2_id, "direction": "RIGHT"}}
                )
            )
            draw1, draw2 = await asyncio.gather(
                _collect_until(ws1, {"turn.accepted", "turn.state", "match.finished"}),
                _collect_until(ws2, {"turn.accepted", "turn.state", "match.finished"}),
            )
            dfin1 = next(m for m in draw1 if m["type"] == "match.finished")
            dfin2 = next(m for m in draw2 if m["type"] == "match.finished")
            assert dfin1["payload"] == {
                "match_id": match2_id,
                "outcome": PlayerOutcome.DRAW.value,
                "points_delta": 1,
            }
            assert dfin2["payload"] == {
                "match_id": match2_id,
                "outcome": PlayerOutcome.DRAW.value,
                "points_delta": 1,
            }

        async with session_maker() as check_session:
            m1_row = (
                await check_session.execute(
                    select(MatchModel).where(MatchModel.id == UUID(match1_id))
                )
            ).scalar_one()
            m2_row = (
                await check_session.execute(
                    select(MatchModel).where(MatchModel.id == UUID(match2_id))
                )
            ).scalar_one()
            u1 = (
                await check_session.execute(select(UserModel).where(UserModel.id == p1.id))
            ).scalar_one()
            u2 = (
                await check_session.execute(select(UserModel).where(UserModel.id == p2.id))
            ).scalar_one()

        assert m1_row.status == MatchStatus.FINISHED.value
        assert m1_row.outcome == MatchOutcome.WIN.value
        assert m1_row.winner_id == p1.id
        assert m1_row.p1_points == 3
        assert m1_row.p2_points == 0
        assert m1_row.finished_at is not None

        assert m2_row.status == MatchStatus.FINISHED.value
        assert m2_row.outcome == MatchOutcome.DRAW.value
        assert m2_row.winner_id is None
        assert m2_row.p1_points == 1
        assert m2_row.p2_points == 1
        assert m2_row.finished_at is not None

        assert u1.total_points == 4
        assert u2.total_points == 1


@asynccontextmanager
async def _leaderboard_http_env() -> AsyncIterator[dict[str, Any]]:
    base = get_settings()
    key_prefix = f"test_lb_{uuid4().hex[:12]}"
    test_redis_url = _build_isolated_test_redis_url()

    settings_data = base.model_dump()
    settings_data.update(
        {
            "redis_url": test_redis_url,
            "redis_key_prefix": key_prefix,
            "redis_leaderboard_ttl_sec": 60,
        }
    )
    test_settings = Settings.model_validate(settings_data)
    app = create_app(settings=test_settings)

    engine = get_async_engine()
    session_maker = get_session_maker(engine)
    redis_client = create_redis_client(test_redis_url)
    cache_adapter = RedisCacheAndQueueAdapter(
        redis_client,
        key_prefix=key_prefix,
        index_ttl_sec=test_settings.redis_queue_index_ttl_sec,
        leaderboard_ttl_sec=test_settings.redis_leaderboard_ttl_sec,
    )

    app.state.db_engine = engine
    app.state.db_session_maker = session_maker
    app.state.redis_client = redis_client
    app.state.leaderboard_cache = cache_adapter

    created_user_ids: list[UUID] = []
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        try:
            yield {
                "app": app,
                "client": client,
                "engine": engine,
                "session_maker": session_maker,
                "redis_client": redis_client,
                "cache_adapter": cache_adapter,
                "created_user_ids": created_user_ids,
            }
        finally:
            keys = [k async for k in redis_client.scan_iter(match=f"{key_prefix}:*")]
            if keys:
                await redis_client.delete(*keys)
            await redis_client.aclose()

            if created_user_ids:
                async with session_maker() as cleanup:
                    await cleanup.execute(
                        text(
                            "DELETE FROM matches "
                            "WHERE player1_id = ANY(:uids) OR player2_id = ANY(:uids)"
                        ),
                        {"uids": created_user_ids},
                    )
                    await cleanup.execute(
                        text("DELETE FROM users WHERE id = ANY(:uids)"),
                        {"uids": created_user_ids},
                    )
                    await cleanup.commit()
            await engine.dispose()


async def _create_custom_user(
    session_maker: Any,
    created_user_ids: list[UUID],
    *,
    username: str,
    role: UserRole = UserRole.PLAYER,
    status: UserStatus = UserStatus.ACTIVE,
    total_points: int = 0,
) -> UserModel:
    user = UserModel(
        id=uuid4(),
        username=username,
        password_hash="argon2id$test",
        role=role.value,
        status=status.value,
        total_points=total_points,
    )
    async with session_maker() as session:
        session.add(user)
        await session.commit()
    created_user_ids.append(user.id)
    return user


async def test_leaderboard_sorting_pagination_exclusions_and_newbie_rank() -> None:
    async with _leaderboard_http_env() as env:
        client: httpx.AsyncClient = env["client"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]
        suffix = uuid4().hex[:6]

        p_top = await _create_custom_user(
            session_maker, created_ids, username=f"top_{suffix}", total_points=12
        )
        p_tie_a = await _create_custom_user(
            session_maker, created_ids, username=f"aaa_{suffix}", total_points=5
        )
        p_tie_b = await _create_custom_user(
            session_maker, created_ids, username=f"bbb_{suffix}", total_points=5
        )
        p_mod = await _create_custom_user(
            session_maker,
            created_ids,
            username=f"mod_{suffix}",
            role=UserRole.MODERATOR,
            total_points=3,
        )
        p_newbie = await _create_custom_user(
            session_maker, created_ids, username=f"newbie_{suffix}", total_points=0
        )
        # Must be excluded from leaderboard
        p_blocked = await _create_custom_user(
            session_maker,
            created_ids,
            username=f"blocked_{suffix}",
            status=UserStatus.BLOCKED,
            total_points=999,
        )
        p_admin = await _create_custom_user(
            session_maker,
            created_ids,
            username=f"admin_{suffix}",
            role=UserRole.ADMIN,
            total_points=999,
        )

        # Newbie (rank 5) requests page 1 with page_size=2 -> sees top 2 AND own rank=5
        token_newbie = create_access_token(p_newbie.id, UserRole.PLAYER)
        resp_p1 = await client.get(
            "/api/leaderboard?page=1&page_size=2",
            headers={"Authorization": f"Bearer {token_newbie}"},
        )
        assert resp_p1.status_code == 200
        body_p1 = resp_p1.json()
        assert body_p1["page"] == 1
        assert body_p1["page_size"] == 2
        assert body_p1["total_items"] == 5
        assert body_p1["total_pages"] == 3
        assert [i["user_id"] for i in body_p1["items"]] == [str(p_top.id), str(p_tie_a.id)]
        assert [i["rank"] for i in body_p1["items"]] == [1, 2]
        assert body_p1["current_user"] == {
            "user_id": str(p_newbie.id),
            "username": p_newbie.username,
            "total_points": 0,
            "rank": 5,
        }

        # Page 2 -> tie-break bbb (5 pts) then mod (3 pts)
        resp_p2 = await client.get(
            "/api/leaderboard?page=2&page_size=2",
            headers={"Authorization": f"Bearer {token_newbie}"},
        )
        assert resp_p2.status_code == 200
        body_p2 = resp_p2.json()
        assert [i["user_id"] for i in body_p2["items"]] == [str(p_tie_b.id), str(p_mod.id)]
        assert [i["rank"] for i in body_p2["items"]] == [3, 4]

        # Page 3 -> newbie (0 pts), blocked and admin never appear
        resp_p3 = await client.get(
            "/api/leaderboard?page=3&page_size=2",
            headers={"Authorization": f"Bearer {token_newbie}"},
        )
        assert resp_p3.status_code == 200
        body_p3 = resp_p3.json()
        assert [i["user_id"] for i in body_p3["items"]] == [str(p_newbie.id)]
        all_ids = {i["user_id"] for i in body_p1["items"] + body_p2["items"] + body_p3["items"]}
        assert str(p_blocked.id) not in all_ids
        assert str(p_admin.id) not in all_ids


async def test_leaderboard_rbac_access_control() -> None:
    async with _leaderboard_http_env() as env:
        client: httpx.AsyncClient = env["client"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]
        suffix = uuid4().hex[:6]

        player = await _create_custom_user(
            session_maker, created_ids, username=f"pl_{suffix}", role=UserRole.PLAYER
        )
        moderator = await _create_custom_user(
            session_maker, created_ids, username=f"md_{suffix}", role=UserRole.MODERATOR
        )
        admin = await _create_custom_user(
            session_maker, created_ids, username=f"ad_{suffix}", role=UserRole.ADMIN
        )
        blocked = await _create_custom_user(
            session_maker,
            created_ids,
            username=f"bl_{suffix}",
            role=UserRole.PLAYER,
            status=UserStatus.BLOCKED,
        )

        # Guest -> 401
        unauth = await client.get("/api/leaderboard")
        assert unauth.status_code == 401

        # ADMIN -> 403 (Table 3)
        admin_resp = await client.get(
            "/api/leaderboard",
            headers={"Authorization": f"Bearer {create_access_token(admin.id, UserRole.ADMIN)}"},
        )
        assert admin_resp.status_code == 403

        # BLOCKED -> 403
        blocked_resp = await client.get(
            "/api/leaderboard",
            headers={"Authorization": f"Bearer {create_access_token(blocked.id, UserRole.PLAYER)}"},
        )
        assert blocked_resp.status_code == 403

        # PLAYER & MODERATOR -> 200
        for uid, role in ((player.id, UserRole.PLAYER), (moderator.id, UserRole.MODERATOR)):
            ok_resp = await client.get(
                "/api/leaderboard",
                headers={"Authorization": f"Bearer {create_access_token(uid, role)}"},
            )
            assert ok_resp.status_code == 200


async def test_leaderboard_redis_cache_hit_and_invalidation_after_finalize_match() -> None:
    async with _leaderboard_http_env() as env:
        client: httpx.AsyncClient = env["client"]
        engine = env["engine"]
        session_maker = env["session_maker"]
        redis_client: Redis = env["redis_client"]
        cache_adapter: RedisCacheAndQueueAdapter = env["cache_adapter"]
        created_ids = env["created_user_ids"]
        suffix = uuid4().hex[:6]

        p1 = await _create_custom_user(
            session_maker, created_ids, username=f"c1_{suffix}", total_points=1
        )
        p2 = await _create_custom_user(
            session_maker, created_ids, username=f"c2_{suffix}", total_points=2
        )
        match_row = await _create_match_row(session_maker, p1.id, p2.id, status=MatchStatus.RUNNING)
        token = create_access_token(p1.id, UserRole.PLAYER)

        # 1. Cache miss -> populates v0 page key in Redis
        r1 = await client.get(
            "/api/leaderboard?page=1&page_size=20",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r1.status_code == 200
        assert [i["user_id"] for i in r1.json()["items"]] == [str(p2.id), str(p1.id)]
        assert await redis_client.get(cache_adapter.leaderboard_page_key(0, 1, 20)) is not None

        # 2. Cache hit -> verify no list_leaderboard SQL (COUNT + OFFSET/LIMIT) runs
        executed_sql: list[str] = []

        @event.listens_for(engine.sync_engine, "before_cursor_execute")
        def _record_sql(
            _conn: Any, _cursor: Any, statement: str, *_args: Any, **_kwargs: Any
        ) -> None:
            executed_sql.append(statement)

        try:
            r2 = await client.get(
                "/api/leaderboard?page=1&page_size=20",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert r2.status_code == 200
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", _record_sql)

        assert not any("OFFSET" in stmt.upper() for stmt in executed_sql)

        # 3. Finalize match (p1 wins +3 -> 4 pts vs p2 2 pts) -> INCR version -> immediate refresh
        async with session_maker() as fin_session:
            rating_service = RatingService(
                match_repo=SQLAlchemyMatchRepository(fin_session),
                leaderboard_cache=cache_adapter,
                commit=fin_session.commit,
            )
            await rating_service.finalize_match(match_row.id, MatchOutcome.WIN, p1.id)

        version_val = await redis_client.get(cache_adapter.leaderboard_version_key())
        assert version_val is not None and int(version_val) >= 1

        r3 = await client.get(
            "/api/leaderboard?page=1&page_size=20",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r3.status_code == 200
        items3 = r3.json()["items"]
        assert [i["user_id"] for i in items3] == [str(p1.id), str(p2.id)]
        assert items3[0]["total_points"] == 4
        assert r3.json()["current_user"]["rank"] == 1
        assert r3.json()["current_user"]["total_points"] == 4
