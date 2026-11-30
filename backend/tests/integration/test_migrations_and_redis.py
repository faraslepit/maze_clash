from uuid import uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.models import (
    AuditLogModel,
    ComplaintModel,
    MatchModel,
    UserModel,
)
from app.infrastructure.redis.client import ping_redis


async def _create_user(session: AsyncSession, username: str) -> UserModel:
    user = UserModel(
        id=uuid4(),
        username=username,
        password_hash="argon2id$test",
        role="PLAYER",
        status="ACTIVE",
        total_points=0,
    )
    session.add(user)
    await session.flush()
    return user


async def test_all_tables_exist(db_session: AsyncSession) -> None:
    result = await db_session.execute(
        text(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name IN ('users', 'matches', 'complaints', 'audit_logs')
            """
        )
    )
    tables = {row[0] for row in result.fetchall()}
    assert tables == {"users", "matches", "complaints", "audit_logs"}


async def test_users_case_insensitive_unique_username(db_session: AsyncSession) -> None:
    await _create_user(db_session, f"Alice_{uuid4().hex[:6]}")
    prefix = f"CaseUser_{uuid4().hex[:6]}"
    await _create_user(db_session, prefix)

    duplicate = UserModel(
        id=uuid4(),
        username=prefix.lower(),
        password_hash="argon2id$test",
        role="PLAYER",
        status="ACTIVE",
        total_points=0,
    )
    db_session.add(duplicate)
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()


async def test_users_total_points_non_negative_check(db_session: AsyncSession) -> None:
    bad_user = UserModel(
        id=uuid4(),
        username=f"neg_{uuid4().hex[:6]}",
        password_hash="argon2id$test",
        role="PLAYER",
        status="ACTIVE",
        total_points=-1,
    )
    db_session.add(bad_user)
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()


async def test_matches_distinct_players_check(db_session: AsyncSession) -> None:
    user = await _create_user(db_session, f"selfmatch_{uuid4().hex[:6]}")
    bad_match = MatchModel(
        id=uuid4(),
        player1_id=user.id,
        player2_id=user.id,
        level="easy",
        status="RUNNING",
        seed=123,
    )
    db_session.add(bad_match)
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()


async def test_complaints_unique_per_match_and_reporter(db_session: AsyncSession) -> None:
    p1 = await _create_user(db_session, f"p1_{uuid4().hex[:6]}")
    p2 = await _create_user(db_session, f"p2_{uuid4().hex[:6]}")
    match = MatchModel(
        id=uuid4(),
        player1_id=p1.id,
        player2_id=p2.id,
        level="easy",
        status="FINISHED",
        outcome="WIN",
        winner_id=p1.id,
        seed=99,
    )
    db_session.add(match)
    await db_session.flush()

    first = ComplaintModel(
        id=uuid4(),
        match_id=match.id,
        reporter_id=p1.id,
        accused_id=p2.id,
        reason="First report",
        status="SUBMITTED",
    )
    db_session.add(first)
    await db_session.flush()

    second = ComplaintModel(
        id=uuid4(),
        match_id=match.id,
        reporter_id=p1.id,
        accused_id=p2.id,
        reason="Duplicate report",
        status="SUBMITTED",
    )
    db_session.add(second)
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()


async def test_audit_logs_is_append_only(db_session: AsyncSession) -> None:
    admin = await _create_user(db_session, f"admin_{uuid4().hex[:6]}")
    log = AuditLogModel(
        id=uuid4(),
        actor_id=admin.id,
        action="CANCEL_MATCH",
        target_id=uuid4(),
        reason="Test audit",
    )
    db_session.add(log)
    await db_session.flush()

    with pytest.raises(DBAPIError):
        await db_session.execute(
            text("UPDATE audit_logs SET reason = 'tampered' WHERE id = :id"),
            {"id": log.id},
        )
    await db_session.rollback()

    admin2 = await _create_user(db_session, f"admin2_{uuid4().hex[:6]}")
    log2 = AuditLogModel(
        id=uuid4(),
        actor_id=admin2.id,
        action="BLOCK_USER",
        target_id=uuid4(),
        reason="Delete test",
    )
    db_session.add(log2)
    await db_session.flush()

    with pytest.raises(DBAPIError):
        await db_session.execute(
            text("DELETE FROM audit_logs WHERE id = :id"),
            {"id": log2.id},
        )
    await db_session.rollback()


async def test_redis_ping_from_app_client(redis_client: Redis) -> None:
    assert await ping_redis(redis_client) is True
