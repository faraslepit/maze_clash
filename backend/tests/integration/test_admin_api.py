from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import httpx
from sqlalchemy import select, text

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.domain.enums import (
    ComplaintStatus,
    DifficultyLevel,
    MatchOutcome,
    MatchStatus,
    UserRole,
    UserStatus,
)
from app.infrastructure.db.models import AuditLogModel, ComplaintModel, MatchModel, UserModel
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
async def _admin_http_env() -> AsyncIterator[dict[str, Any]]:
    base = get_settings()
    key_prefix = f"test_adm_{uuid4().hex[:12]}"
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
    username: str | None = None,
    role: UserRole = UserRole.PLAYER,
    status: UserStatus = UserStatus.ACTIVE,
    total_points: int = 0,
) -> UserModel:
    user = UserModel(
        id=uuid4(),
        username=username or f"adm_{uuid4().hex[:10]}",
        password_hash="$argon2id$secret_hash_must_never_leak",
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
    p1_points: int = 0,
    p2_points: int = 0,
) -> MatchModel:
    match = MatchModel(
        id=uuid4(),
        player1_id=p1_id,
        player2_id=p2_id,
        level=DifficultyLevel.MEDIUM.value,
        status=status.value,
        outcome=MatchOutcome.WIN.value if status == MatchStatus.FINISHED else None,
        winner_id=p1_id if status == MatchStatus.FINISHED else None,
        seed=55555,
        p1_points=p1_points,
        p2_points=p2_points,
        finished_at=datetime.now(UTC) if status == MatchStatus.FINISHED else None,
    )
    async with session_maker() as session:
        session.add(match)
        await session.commit()
    return match


async def test_admin_rbac_and_list_users_without_password_hash() -> None:
    async with _admin_http_env() as env:
        client: httpx.AsyncClient = env["client"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]
        suffix = uuid4().hex[:6]

        admin = await _create_user(
            session_maker, created_ids, username=f"root_{suffix}", role=UserRole.ADMIN
        )
        player = await _create_user(
            session_maker, created_ids, username=f"SearchTarget_{suffix}", total_points=12
        )
        mod = await _create_user(
            session_maker, created_ids, username=f"mod_{suffix}", role=UserRole.MODERATOR
        )

        t_admin = create_access_token(admin.id, UserRole.ADMIN)
        t_player = create_access_token(player.id, UserRole.PLAYER)
        t_mod = create_access_token(mod.id, UserRole.MODERATOR)

        # Guest -> 401; PLAYER / MODERATOR -> 403 on all /api/admin/* endpoints
        assert (await client.get("/api/admin/users")).status_code == 401
        for tok in (t_player, t_mod):
            h = {"Authorization": f"Bearer {tok}"}
            assert (await client.get("/api/admin/users", headers=h)).status_code == 403
            assert (
                await client.patch(
                    f"/api/admin/users/{player.id}/status",
                    headers=h,
                    json={"blocked": True},
                )
            ).status_code == 403
            assert (
                await client.patch(
                    f"/api/admin/users/{player.id}/role",
                    headers=h,
                    json={"is_moderator": True},
                )
            ).status_code == 403
            assert (await client.get("/api/admin/matches", headers=h)).status_code == 403
            assert (
                await client.post(
                    f"/api/admin/matches/{uuid4()}/cancel",
                    headers=h,
                    json={"reason": "No access"},
                )
            ).status_code == 403

        # Admin searches by case-insensitive substring; password_hash must never be returned
        resp = await client.get(
            f"/api/admin/users?q=searchtarget_{suffix}",
            headers={"Authorization": f"Bearer {t_admin}"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["items"]) == 1
        item = body["items"][0]
        assert item["id"] == str(player.id)
        assert item["total_points"] == 12
        assert "password_hash" not in item


async def test_admin_block_unblock_audit_and_leaderboard_invalidation() -> None:
    async with _admin_http_env() as env:
        client: httpx.AsyncClient = env["client"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        admin = await _create_user(session_maker, created_ids, role=UserRole.ADMIN)
        target = await _create_user(session_maker, created_ids, total_points=15)
        viewer = await _create_user(session_maker, created_ids, total_points=5)

        t_admin = create_access_token(admin.id, UserRole.ADMIN)
        t_viewer = create_access_token(viewer.id, UserRole.PLAYER)

        # Self-block rejected
        r_self = await client.patch(
            f"/api/admin/users/{admin.id}/status",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"blocked": True},
        )
        assert r_self.status_code == 403

        # Warm leaderboard cache -> target is present
        lb1 = await client.get("/api/leaderboard", headers={"Authorization": f"Bearer {t_viewer}"})
        assert lb1.status_code == 200
        assert any(i["user_id"] == str(target.id) for i in lb1.json()["items"])

        # Block target -> 200, AuditLog written, leaderboard invalidated immediately
        r_block = await client.patch(
            f"/api/admin/users/{target.id}/status",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"blocked": True, "reason": "Manual ban"},
        )
        assert r_block.status_code == 200
        assert r_block.json()["status"] == UserStatus.BLOCKED.value

        # Duplicate block -> 409
        r_dup_block = await client.patch(
            f"/api/admin/users/{target.id}/status",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"blocked": True},
        )
        assert r_dup_block.status_code == 409

        lb2 = await client.get("/api/leaderboard", headers={"Authorization": f"Bearer {t_viewer}"})
        assert all(i["user_id"] != str(target.id) for i in lb2.json()["items"])

        # Unblock target -> returns to leaderboard, AuditLog has both records
        r_unblock = await client.patch(
            f"/api/admin/users/{target.id}/status",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"blocked": False, "reason": "Unbanned"},
        )
        assert r_unblock.status_code == 200
        assert r_unblock.json()["status"] == UserStatus.ACTIVE.value

        lb3 = await client.get("/api/leaderboard", headers={"Authorization": f"Bearer {t_viewer}"})
        assert any(i["user_id"] == str(target.id) for i in lb3.json()["items"])

        async with session_maker() as check_session:
            logs = (
                (
                    await check_session.execute(
                        select(AuditLogModel)
                        .where(AuditLogModel.target_id == target.id)
                        .order_by(AuditLogModel.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )
        assert [l.action for l in logs] == ["BLOCK_USER", "UNBLOCK_USER"]


async def test_admin_set_moderator_and_release_in_review_complaints() -> None:
    async with _admin_http_env() as env:
        client: httpx.AsyncClient = env["client"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        admin = await _create_user(session_maker, created_ids, role=UserRole.ADMIN)
        candidate = await _create_user(session_maker, created_ids, role=UserRole.PLAYER)
        blocked = await _create_user(
            session_maker, created_ids, role=UserRole.PLAYER, status=UserStatus.BLOCKED
        )
        p1 = await _create_user(session_maker, created_ids)
        p2 = await _create_user(session_maker, created_ids)
        m = await _create_match(session_maker, p1.id, p2.id, status=MatchStatus.FINISHED)

        t_admin = create_access_token(admin.id, UserRole.ADMIN)

        # Blocked user cannot become moderator -> 409
        r_blocked = await client.patch(
            f"/api/admin/users/{blocked.id}/role",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"is_moderator": True},
        )
        assert r_blocked.status_code == 409

        # Promote active player to MODERATOR
        r_grant = await client.patch(
            f"/api/admin/users/{candidate.id}/role",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"is_moderator": True},
        )
        assert r_grant.status_code == 200
        assert r_grant.json()["role"] == UserRole.MODERATOR.value

        # Create an IN_REVIEW complaint assigned to candidate
        complaint = ComplaintModel(
            id=uuid4(),
            match_id=m.id,
            reporter_id=p1.id,
            accused_id=p2.id,
            moderator_id=candidate.id,
            reason="Held by moderator",
            status=ComplaintStatus.IN_REVIEW.value,
        )
        async with session_maker() as db_sess:
            db_sess.add(complaint)
            await db_sess.commit()

        # Revoke moderator -> role becomes PLAYER, complaint returns to SUBMITTED, AuditLog saved
        r_revoke = await client.patch(
            f"/api/admin/users/{candidate.id}/role",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"is_moderator": False},
        )
        assert r_revoke.status_code == 200
        assert r_revoke.json()["role"] == UserRole.PLAYER.value

        async with session_maker() as check_session:
            c_after = (
                await check_session.execute(
                    select(ComplaintModel).where(ComplaintModel.id == complaint.id)
                )
            ).scalar_one()
            logs = (
                (
                    await check_session.execute(
                        select(AuditLogModel)
                        .where(AuditLogModel.target_id == candidate.id)
                        .order_by(AuditLogModel.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )
        assert c_after.status == ComplaintStatus.SUBMITTED.value
        assert c_after.moderator_id is None
        assert [l.action for l in logs] == ["GRANT_MODERATOR", "REVOKE_MODERATOR"]


async def test_admin_list_matches_and_cancel_reverts_points_and_audits() -> None:
    async with _admin_http_env() as env:
        client: httpx.AsyncClient = env["client"]
        session_maker = env["session_maker"]
        created_ids = env["created_user_ids"]

        admin = await _create_user(session_maker, created_ids, role=UserRole.ADMIN)
        p1 = await _create_user(session_maker, created_ids, total_points=10)
        p2 = await _create_user(session_maker, created_ids, total_points=4)

        m_running = await _create_match(session_maker, p1.id, p2.id, status=MatchStatus.RUNNING)
        m_finished = await _create_match(
            session_maker,
            p1.id,
            p2.id,
            status=MatchStatus.FINISHED,
            p1_points=3,
            p2_points=1,
        )

        t_admin = create_access_token(admin.id, UserRole.ADMIN)
        t_p1 = create_access_token(p1.id, UserRole.PLAYER)

        # GET /api/admin/matches?status=RUNNING must exclude seed, positions, moves, walls
        r_running = await client.get(
            "/api/admin/matches?status=RUNNING",
            headers={"Authorization": f"Bearer {t_admin}"},
        )
        assert r_running.status_code == 200
        running_items = r_running.json()["items"]
        target_running = next(i for i in running_items if i["id"] == str(m_running.id))
        for forbidden_field in ("seed", "position", "positions", "moves", "walls", "maze"):
            assert forbidden_field not in target_running

        # Cannot cancel RUNNING match -> 409
        r_cancel_running = await client.post(
            f"/api/admin/matches/{m_running.id}/cancel",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"reason": "Should fail"},
        )
        assert r_cancel_running.status_code == 409

        # Empty reason -> 422
        r_cancel_empty = await client.post(
            f"/api/admin/matches/{m_finished.id}/cancel",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"reason": "   "},
        )
        assert r_cancel_empty.status_code == 422

        # Warm leaderboard cache before cancellation
        lb_before = await client.get(
            "/api/leaderboard", headers={"Authorization": f"Bearer {t_p1}"}
        )
        assert lb_before.json()["current_user"]["total_points"] == 10

        # Cancel FINISHED match -> CANCELLED, reverts p1 (-3 -> 7) and p2 (-1 -> 3), AuditLog + cache
        r_cancel = await client.post(
            f"/api/admin/matches/{m_finished.id}/cancel",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"reason": "Win-trading detected"},
        )
        assert r_cancel.status_code == 200
        assert r_cancel.json()["status"] == MatchStatus.CANCELLED.value
        assert r_cancel.json()["cancel_reason"] == "Win-trading detected"

        # Repeat cancel on CANCELLED match -> 409
        r_repeat = await client.post(
            f"/api/admin/matches/{m_finished.id}/cancel",
            headers={"Authorization": f"Bearer {t_admin}"},
            json={"reason": "Duplicate"},
        )
        assert r_repeat.status_code == 409

        # Leaderboard immediately reflects reverted points
        lb_after = await client.get("/api/leaderboard", headers={"Authorization": f"Bearer {t_p1}"})
        assert lb_after.json()["current_user"]["total_points"] == 7

        async with session_maker() as check_session:
            u1 = (
                await check_session.execute(select(UserModel).where(UserModel.id == p1.id))
            ).scalar_one()
            u2 = (
                await check_session.execute(select(UserModel).where(UserModel.id == p2.id))
            ).scalar_one()
            audit_rows = (
                (
                    await check_session.execute(
                        select(AuditLogModel).where(AuditLogModel.target_id == m_finished.id)
                    )
                )
                .scalars()
                .all()
            )
        assert u1.total_points == 7
        assert u2.total_points == 3
        assert len(audit_rows) == 1
        assert audit_rows[0].action == "CANCEL_MATCH"
        assert audit_rows[0].reason == "Win-trading detected"
