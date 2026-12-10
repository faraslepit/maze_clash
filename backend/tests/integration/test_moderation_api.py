import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import httpx
from sqlalchemy import select, text

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.domain.enums import (
    ComplaintDecision,
    ComplaintStatus,
    DifficultyLevel,
    MatchOutcome,
    MatchStatus,
    UserRole,
    UserStatus,
)
from app.infrastructure.db.models import ComplaintModel, MatchModel, UserModel
from app.infrastructure.db.repositories import SQLAlchemyComplaintRepository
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
async def _moderation_http_env() -> AsyncIterator[dict[str, Any]]:
    base = get_settings()
    key_prefix = f"test_mod_{uuid4().hex[:12]}"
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
                        text("DELETE FROM users WHERE id = ANY(:uids)"),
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
        username=f"mod_{uuid4().hex[:10]}",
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


async def _create_match(
    session_maker: Any,
    p1_id: UUID,
    p2_id: UUID,
    *,
    status: MatchStatus = MatchStatus.FINISHED,
) -> MatchModel:
    match = MatchModel(
        id=uuid4(),
        player1_id=p1_id,
        player2_id=p2_id,
        level=DifficultyLevel.MEDIUM.value,
        status=status.value,
        outcome=MatchOutcome.WIN.value if status == MatchStatus.FINISHED else None,
        winner_id=p1_id if status == MatchStatus.FINISHED else None,
        seed=999,
        p1_points=3 if status == MatchStatus.FINISHED else 0,
        p2_points=0,
    )
    async with session_maker() as session:
        session.add(match)
        await session.commit()
    return match


async def test_submit_complaint_validation_rbac_and_duplicate() -> None:
    async with _moderation_http_env() as env:
        client: httpx.AsyncClient = env["client"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        p1 = await _create_user(session_maker, created_ids)
        p2 = await _create_user(session_maker, created_ids)
        outsider = await _create_user(session_maker, created_ids)
        admin = await _create_user(session_maker, created_ids, role=UserRole.ADMIN)

        m_finished = await _create_match(session_maker, p1.id, p2.id, status=MatchStatus.FINISHED)
        m_running = await _create_match(session_maker, p1.id, p2.id, status=MatchStatus.RUNNING)

        t_p1 = create_access_token(p1.id, UserRole.PLAYER)
        t_out = create_access_token(outsider.id, UserRole.PLAYER)
        t_admin = create_access_token(admin.id, UserRole.ADMIN)

        # Unauthenticated -> 401
        r_unauth = await client.post(
            "/api/complaints",
            json={"match_id": str(m_finished.id), "reason": "Test"},
        )
        assert r_unauth.status_code == 401

        # ADMIN cannot submit complaints -> 403
        r_admin = await client.post(
            "/api/complaints",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"match_id": str(m_finished.id), "reason": "Test"},
        )
        assert r_admin.status_code == 403

        # Outsider -> 403
        r_out = await client.post(
            "/api/complaints",
            headers={"Authorization": f"Bearer {t_out}"},
            json={"match_id": str(m_finished.id), "reason": "Not my match"},
        )
        assert r_out.status_code == 403

        # Running match -> 409
        r_running = await client.post(
            "/api/complaints",
            headers={"Authorization": f"Bearer {t_p1}"},
            json={"match_id": str(m_running.id), "reason": "Too early"},
        )
        assert r_running.status_code == 409

        # Empty reason -> 422
        r_empty = await client.post(
            "/api/complaints",
            headers={"Authorization": f"Bearer {t_p1}"},
            json={"match_id": str(m_finished.id), "reason": "   "},
        )
        assert r_empty.status_code == 422

        # Valid submission -> 201
        r_ok = await client.post(
            "/api/complaints",
            headers={"Authorization": f"Bearer {t_p1}"},
            json={"match_id": str(m_finished.id), "reason": "Cheating in maze"},
        )
        assert r_ok.status_code == 201
        body = r_ok.json()
        assert body["match_id"] == str(m_finished.id)
        assert body["reporter_id"] == str(p1.id)
        assert body["accused_id"] == str(p2.id)
        assert body["status"] == ComplaintStatus.SUBMITTED.value

        # Duplicate from same reporter on same match -> 409
        r_dup = await client.post(
            "/api/complaints",
            headers={"Authorization": f"Bearer {t_p1}"},
            json={"match_id": str(m_finished.id), "reason": "Second attempt"},
        )
        assert r_dup.status_code == 409


async def test_concurrent_claim_atomic_and_own_match_forbidden() -> None:
    async with _moderation_http_env() as env:
        client: httpx.AsyncClient = env["client"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        p1 = await _create_user(session_maker, created_ids)
        mod_player = await _create_user(session_maker, created_ids, role=UserRole.MODERATOR)
        mod_a = await _create_user(session_maker, created_ids, role=UserRole.MODERATOR)
        mod_b = await _create_user(session_maker, created_ids, role=UserRole.MODERATOR)
        admin = await _create_user(session_maker, created_ids, role=UserRole.ADMIN)

        # Match played by p1 and mod_player -> mod_player must NOT be allowed to review
        match_row = await _create_match(session_maker, p1.id, mod_player.id)

        t_p1 = create_access_token(p1.id, UserRole.PLAYER)
        t_mod_player = create_access_token(mod_player.id, UserRole.MODERATOR)
        t_mod_a = create_access_token(mod_a.id, UserRole.MODERATOR)
        t_mod_b = create_access_token(mod_b.id, UserRole.MODERATOR)
        t_admin = create_access_token(admin.id, UserRole.ADMIN)

        # RBAC: PLAYER and ADMIN forbidden on /api/moderation/complaints
        assert (
            await client.get(
                "/api/moderation/complaints",
                headers={"Authorization": f"Bearer {t_p1}"},
            )
        ).status_code == 403
        assert (
            await client.get(
                "/api/moderation/complaints",
                headers={"Authorization": f"Bearer {t_admin}"},
            )
        ).status_code == 403

        submit_resp = await client.post(
            "/api/complaints",
            headers={"Authorization": f"Bearer {t_p1}"},
            json={"match_id": str(match_row.id), "reason": "Abuse"},
        )
        complaint_id = submit_resp.json()["id"]

        # Participant moderator sees can_claim=False and gets 403 on claim
        queue_self = await client.get(
            "/api/moderation/complaints",
            headers={"Authorization": f"Bearer {t_mod_player}"},
        )
        assert queue_self.status_code == 200
        self_item = next(i for i in queue_self.json()["submitted"] if i["id"] == complaint_id)
        assert self_item["can_claim"] is False

        r_self_claim = await client.post(
            f"/api/moderation/complaints/{complaint_id}/claim",
            headers={"Authorization": f"Bearer {t_mod_player}"},
        )
        assert r_self_claim.status_code == 403

        # Concurrent claim by mod_a and mod_b -> strictly one 200, one 409
        r_a, r_b = await asyncio.gather(
            client.post(
                f"/api/moderation/complaints/{complaint_id}/claim",
                headers={"Authorization": f"Bearer {t_mod_a}"},
            ),
            client.post(
                f"/api/moderation/complaints/{complaint_id}/claim",
                headers={"Authorization": f"Bearer {t_mod_b}"},
            ),
        )
        statuses = sorted([r_a.status_code, r_b.status_code])
        assert statuses == [200, 409]
        winner_id = mod_a.id if r_a.status_code == 200 else mod_b.id

        async with session_maker() as check_session:
            row = (
                await check_session.execute(
                    select(ComplaintModel).where(ComplaintModel.id == UUID(complaint_id))
                )
            ).scalar_one()
        assert row.status == ComplaintStatus.IN_REVIEW.value
        assert row.moderator_id == winner_id

        # Verify release_by_moderator returns IN_REVIEW complaint back to SUBMITTED (UC-19 prep)
        async with session_maker() as rel_session:
            released_count = await SQLAlchemyComplaintRepository(rel_session).release_by_moderator(
                winner_id
            )
            await rel_session.commit()
        assert released_count == 1

        async with session_maker() as check_session2:
            row_after = (
                await check_session2.execute(
                    select(ComplaintModel).where(ComplaintModel.id == UUID(complaint_id))
                )
            ).scalar_one()
        assert row_after.status == ComplaintStatus.SUBMITTED.value
        assert row_after.moderator_id is None


async def test_resolve_reject_ban_leaderboard_invalidation_and_already_blocked() -> None:
    async with _moderation_http_env() as env:
        client: httpx.AsyncClient = env["client"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        p1 = await _create_user(session_maker, created_ids, total_points=5)
        p2 = await _create_user(session_maker, created_ids, total_points=20)
        p3 = await _create_user(session_maker, created_ids, total_points=1)
        mod = await _create_user(session_maker, created_ids, role=UserRole.MODERATOR)

        m1 = await _create_match(session_maker, p1.id, p2.id)
        m2 = await _create_match(session_maker, p3.id, p2.id)
        m3 = await _create_match(session_maker, p1.id, p3.id)

        t_p1 = create_access_token(p1.id, UserRole.PLAYER)
        t_p3 = create_access_token(p3.id, UserRole.PLAYER)
        t_mod = create_access_token(mod.id, UserRole.MODERATOR)

        # Warm leaderboard cache: p2 (20 pts) is #1
        lb_before = await client.get(
            "/api/leaderboard?page=1&page_size=20",
            headers={"Authorization": f"Bearer {t_p1}"},
        )
        assert lb_before.status_code == 200
        assert any(i["user_id"] == str(p2.id) for i in lb_before.json()["items"])

        # Complaint 1 -> REJECT (p3 stays ACTIVE, leaderboard unchanged)
        c1_id = (
            await client.post(
                "/api/complaints",
                headers={"Authorization": f"Bearer {t_p1}"},
                json={"match_id": str(m3.id), "reason": "False alarm"},
            )
        ).json()["id"]
        assert (
            await client.post(
                f"/api/moderation/complaints/{c1_id}/claim",
                headers={"Authorization": f"Bearer {t_mod}"},
            )
        ).status_code == 200
        r_reject = await client.post(
            f"/api/moderation/complaints/{c1_id}/resolve",
            headers={"Authorization": f"Bearer {t_mod}"},
            json={"decision": ComplaintDecision.REJECT.value},
        )
        assert r_reject.status_code == 200
        assert r_reject.json()["status"] == ComplaintStatus.RESOLVED.value
        assert r_reject.json()["decision"] == ComplaintDecision.REJECT.value

        # Re-deciding resolved complaint returns 409
        r_redecide = await client.post(
            f"/api/moderation/complaints/{c1_id}/resolve",
            headers={"Authorization": f"Bearer {t_mod}"},
            json={"decision": ComplaintDecision.BAN.value},
        )
        assert r_redecide.status_code == 409

        # Complaint 2 -> BAN p2 -> BLOCKED + leaderboard cache invalidated immediately
        c2_id = (
            await client.post(
                "/api/complaints",
                headers={"Authorization": f"Bearer {t_p1}"},
                json={"match_id": str(m1.id), "reason": "Confirmed bot"},
            )
        ).json()["id"]
        assert (
            await client.post(
                f"/api/moderation/complaints/{c2_id}/claim",
                headers={"Authorization": f"Bearer {t_mod}"},
            )
        ).status_code == 200
        r_ban = await client.post(
            f"/api/moderation/complaints/{c2_id}/resolve",
            headers={"Authorization": f"Bearer {t_mod}"},
            json={"decision": ComplaintDecision.BAN.value, "resolution_note": "Violation"},
        )
        assert r_ban.status_code == 200
        assert r_ban.json()["decision"] == ComplaintDecision.BAN.value

        # Leaderboard cache is invalidated so p2 disappears immediately
        lb_after = await client.get(
            "/api/leaderboard?page=1&page_size=20",
            headers={"Authorization": f"Bearer {t_p1}"},
        )
        assert lb_after.status_code == 200
        assert all(i["user_id"] != str(p2.id) for i in lb_after.json()["items"])

        # Complaint 3 against already-BLOCKED p2 (СЦ-10 И4) -> still succeeds cleanly
        c3_id = (
            await client.post(
                "/api/complaints",
                headers={"Authorization": f"Bearer {t_p3}"},
                json={"match_id": str(m2.id), "reason": "Also violated in our match"},
            )
        ).json()["id"]
        assert (
            await client.post(
                f"/api/moderation/complaints/{c3_id}/claim",
                headers={"Authorization": f"Bearer {t_mod}"},
            )
        ).status_code == 200
        r_ban_again = await client.post(
            f"/api/moderation/complaints/{c3_id}/resolve",
            headers={"Authorization": f"Bearer {t_mod}"},
            json={"decision": ComplaintDecision.BAN.value},
        )
        assert r_ban_again.status_code == 200
        assert r_ban_again.json()["status"] == ComplaintStatus.RESOLVED.value

        async with session_maker() as check_session:
            p2_row = (
                await check_session.execute(select(UserModel).where(UserModel.id == p2.id))
            ).scalar_one()
            p3_row = (
                await check_session.execute(select(UserModel).where(UserModel.id == p3.id))
            ).scalar_one()
        assert p2_row.status == UserStatus.BLOCKED.value
        assert p3_row.status == UserStatus.ACTIVE.value
