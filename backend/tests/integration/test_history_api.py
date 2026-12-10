from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import httpx
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.domain.enums import (
    DifficultyLevel,
    MatchOutcome,
    MatchStatus,
    UserRole,
    UserStatus,
)
from app.infrastructure.db.models import MatchModel, UserModel
from app.infrastructure.db.session import get_async_engine, get_session_maker
from app.infrastructure.redis.adapters import RedisCacheAndQueueAdapter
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


@asynccontextmanager
async def _history_http_env() -> AsyncIterator[dict[str, Any]]:
    base = get_settings()
    key_prefix = f"test_hist_{uuid4().hex[:12]}"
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
                "client": client,
                "session_maker": session_maker,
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
                            "DELETE FROM complaints "
                            "WHERE reporter_id = ANY(:uids) OR accused_id = ANY(:uids)"
                        ),
                        {"uids": created_user_ids},
                    )
                    await cleanup.execute(
                        text(
                            "DELETE FROM matches "
                            "WHERE player1_id = ANY(:uids) OR player2_id = ANY(:uids)"
                        ),
                        {"uids": created_user_ids},
                    )
                    await cleanup.execute(
                        text(
                            "DELETE FROM users WHERE id = ANY(:uids) "
                            "AND id NOT IN (SELECT actor_id FROM audit_logs)"
                        ),
                        {"uids": created_user_ids},
                    )
                    await cleanup.commit()
            await engine.dispose()


async def _create_user(
    session_maker: Any,
    created_user_ids: list[UUID],
    *,
    role: UserRole = UserRole.PLAYER,
    status: UserStatus = UserStatus.ACTIVE,
    total_points: int = 0,
) -> UserModel:
    user = UserModel(
        id=uuid4(),
        username=f"hist_{uuid4().hex[:10]}",
        password_hash="$argon2id$secret",
        role=role.value,
        status=status.value,
        total_points=total_points,
    )
    async with session_maker() as session:
        session.add(user)
        await session.commit()
    created_user_ids.append(user.id)
    return user


async def _create_match(
    session_maker: Any,
    p1_id: UUID,
    p2_id: UUID,
    *,
    status: MatchStatus,
    outcome: MatchOutcome | None = None,
    winner_id: UUID | None = None,
    p1_points: int = 0,
    p2_points: int = 0,
    finished_at: datetime | None = None,
) -> MatchModel:
    match = MatchModel(
        id=uuid4(),
        player1_id=p1_id,
        player2_id=p2_id,
        level=DifficultyLevel.MEDIUM.value,
        status=status.value,
        outcome=outcome.value if outcome is not None else None,
        winner_id=winner_id,
        seed=123456,
        p1_points=p1_points,
        p2_points=p2_points,
        finished_at=finished_at,
    )
    async with session_maker() as session:
        session.add(match)
        await session.commit()
    return match


async def test_history_rbac_and_empty_state_for_new_player() -> None:
    async with _history_http_env() as env:
        client: httpx.AsyncClient = env["client"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        newbie = await _create_user(session_maker, created_ids, role=UserRole.PLAYER)
        mod = await _create_user(session_maker, created_ids, role=UserRole.MODERATOR)
        admin = await _create_user(session_maker, created_ids, role=UserRole.ADMIN)
        blocked = await _create_user(
            session_maker, created_ids, role=UserRole.PLAYER, status=UserStatus.BLOCKED
        )

        assert (await client.get("/api/matches/history")).status_code == 401
        assert (
            await client.get(
                "/api/matches/history",
                headers={
                    "Authorization": f"Bearer {create_access_token(admin.id, UserRole.ADMIN)}"
                },
            )
        ).status_code == 403
        assert (
            await client.get(
                "/api/matches/history",
                headers={
                    "Authorization": f"Bearer {create_access_token(blocked.id, UserRole.PLAYER)}"
                },
            )
        ).status_code == 403

        # СЦ-14 И1: new player gets empty history list
        r_newbie = await client.get(
            "/api/matches/history",
            headers={"Authorization": f"Bearer {create_access_token(newbie.id, UserRole.PLAYER)}"},
        )
        assert r_newbie.status_code == 200
        assert r_newbie.json() == {
            "page": 1,
            "page_size": 20,
            "total_items": 0,
            "total_pages": 1,
            "items": [],
        }

        # MODERATOR has player history access
        r_mod = await client.get(
            "/api/matches/history",
            headers={"Authorization": f"Bearer {create_access_token(mod.id, UserRole.MODERATOR)}"},
        )
        assert r_mod.status_code == 200


async def test_history_ordering_filtering_cancellation_and_complaint_flow() -> None:
    async with _history_http_env() as env:
        client: httpx.AsyncClient = env["client"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]
        now = datetime.now(UTC)

        p1 = await _create_user(session_maker, created_ids, total_points=4)
        p2 = await _create_user(session_maker, created_ids, total_points=1)
        p3 = await _create_user(session_maker, created_ids, total_points=0)
        admin = await _create_user(session_maker, created_ids, role=UserRole.ADMIN)

        # Own finished matches + 1 cancelled + active RUNNING/PAUSED (must be excluded) + foreign
        m_oldest = await _create_match(
            session_maker,
            p1.id,
            p2.id,
            status=MatchStatus.FINISHED,
            outcome=MatchOutcome.DRAW,
            p1_points=1,
            p2_points=1,
            finished_at=now - timedelta(minutes=30),
        )
        m_mid_to_cancel = await _create_match(
            session_maker,
            p1.id,
            p2.id,
            status=MatchStatus.FINISHED,
            outcome=MatchOutcome.WIN,
            winner_id=p1.id,
            p1_points=3,
            p2_points=0,
            finished_at=now - timedelta(minutes=15),
        )
        m_newest = await _create_match(
            session_maker,
            p2.id,
            p1.id,
            status=MatchStatus.FINISHED,
            outcome=MatchOutcome.TECH_WIN,
            winner_id=p2.id,
            p1_points=3,
            p2_points=0,
            finished_at=now - timedelta(minutes=5),
        )
        m_running = await _create_match(session_maker, p1.id, p2.id, status=MatchStatus.RUNNING)
        m_paused = await _create_match(session_maker, p1.id, p2.id, status=MatchStatus.PAUSED)
        m_foreign = await _create_match(
            session_maker,
            p2.id,
            p3.id,
            status=MatchStatus.FINISHED,
            outcome=MatchOutcome.WIN,
            winner_id=p2.id,
            p1_points=3,
            p2_points=0,
            finished_at=now - timedelta(minutes=1),
        )

        # Cancel m_mid_to_cancel via admin API (UC-18)
        t_admin = create_access_token(admin.id, UserRole.ADMIN)
        r_cancel = await client.post(
            f"/api/admin/matches/{m_mid_to_cancel.id}/cancel",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"reason": "Invalid match"},
        )
        assert r_cancel.status_code == 200

        t_p1 = create_access_token(p1.id, UserRole.PLAYER)

        # Page 1 (page_size=2): m_newest, m_mid_to_cancel in descending finished_at order
        r_p1 = await client.get(
            "/api/matches/history?page=1&page_size=2",
            headers={"Authorization": f"Bearer {t_p1}"},
        )
        assert r_p1.status_code == 200
        b1 = r_p1.json()
        assert b1["total_items"] == 3
        assert b1["total_pages"] == 2
        assert [i["match_id"] for i in b1["items"]] == [
            str(m_newest.id),
            str(m_mid_to_cancel.id),
        ]

        # Check security: no seed / positions / password_hash
        for item in b1["items"]:
            for forbidden_key in ("seed", "position", "positions", "moves", "password_hash"):
                assert forbidden_key not in item

        newest_item, cancelled_item = b1["items"]
        assert newest_item["outcome"] == "TECH_LOSS"
        assert newest_item["points_delta"] == 0
        assert newest_item["opponent_username"] == p2.username
        assert newest_item["is_cancelled"] is False
        assert newest_item["has_complaint"] is False

        assert cancelled_item["status"] == MatchStatus.CANCELLED.value
        assert cancelled_item["is_cancelled"] is True
        assert cancelled_item["points_delta"] == 0
        assert cancelled_item["cancel_reason"] == "Invalid match"

        # Page 2 -> m_oldest; active and foreign matches never appear
        r_p2 = await client.get(
            "/api/matches/history?page=2&page_size=2",
            headers={"Authorization": f"Bearer {t_p1}"},
        )
        assert r_p2.status_code == 200
        b2 = r_p2.json()
        assert [i["match_id"] for i in b2["items"]] == [str(m_oldest.id)]
        all_ids = {i["match_id"] for i in b1["items"] + b2["items"]}
        assert str(m_running.id) not in all_ids
        assert str(m_paused.id) not in all_ids
        assert str(m_foreign.id) not in all_ids

        # СЦ-14 А1: submit complaint from history -> has_complaint becomes True
        r_comp = await client.post(
            "/api/complaints",
            headers={"Authorization": f"Bearer {t_p1}"},
            json={"match_id": str(m_newest.id), "reason": "Reported from history"},
        )
        assert r_comp.status_code == 201

        r_after = await client.get(
            "/api/matches/history?page=1&page_size=2",
            headers={"Authorization": f"Bearer {t_p1}"},
        )
        assert r_after.json()["items"][0]["has_complaint"] is True
