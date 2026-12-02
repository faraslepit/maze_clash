import asyncio
from uuid import uuid4

import pytest
import structlog
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_password
from app.domain.entities import User
from app.domain.enums import UserRole, UserStatus
from app.infrastructure.db.models import UserModel
from app.infrastructure.db.repositories import SQLAlchemyUserRepository
from app.infrastructure.db.session import get_async_engine, get_session_maker
from app.seed_admin import main as seed_admin_main
from app.seed_admin import seed_admin


async def test_seed_admin_creates_and_is_idempotent_and_case_insensitive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = get_async_engine()
    factory = get_session_maker(engine)
    username = f"SeedAdmin_{uuid4().hex[:6]}"
    password = "StrongAdminPassword123!"

    try:
        # First run: creates ADMIN / ACTIVE with Argon2id hash
        code1 = await seed_admin(session_factory=factory, username=username, password=password)
        assert code1 == 0

        async with factory() as session:
            repo = SQLAlchemyUserRepository(session)
            created = await repo.get_by_login_ci(username)
            assert created is not None
            assert created.role == UserRole.ADMIN
            assert created.status == UserStatus.ACTIVE
            assert created.password_hash != password
            assert created.password_hash.startswith("$argon2id$")
            assert await verify_password(password, created.password_hash) is True
            original_hash = created.password_hash
            original_id = created.id

        # Second run with different password & different case: idempotent, keeps original hash
        code2 = await seed_admin(
            session_factory=factory,
            username=username.lower(),
            password="AnotherPassword456!",
        )
        assert code2 == 0

        async with factory() as session:
            count_res = await session.execute(
                select(func.count()).select_from(UserModel).where(
                    func.lower(UserModel.username) == username.lower()
                )
            )
            assert count_res.scalar_one() == 1

            repo = SQLAlchemyUserRepository(session)
            fetched = await repo.get_by_id(original_id)
            assert fetched is not None
            assert fetched.password_hash == original_hash
    finally:
        async with factory() as cleanup:
            await cleanup.execute(
                text("DELETE FROM users WHERE lower(username) = :uname"),
                {"uname": username.lower()},
            )
            await cleanup.commit()
        await engine.dispose()


async def test_seed_admin_rejects_existing_non_admin_user() -> None:
    engine = get_async_engine()
    factory = get_session_maker(engine)
    username = f"SeedPlayer_{uuid4().hex[:6]}"
    password = "StrongPassword123!"

    try:
        async with factory() as session:
            repo = SQLAlchemyUserRepository(session)
            await repo.create(
                User(
                    id=uuid4(),
                    username=username,
                    password_hash="argon2id$existing",
                    role=UserRole.PLAYER,
                    status=UserStatus.ACTIVE,
                )
            )
            await session.commit()

        code = await seed_admin(session_factory=factory, username=username, password=password)
        assert code != 0

        async with factory() as session:
            repo = SQLAlchemyUserRepository(session)
            user = await repo.get_by_login_ci(username)
            assert user is not None
            assert user.role == UserRole.PLAYER
    finally:
        async with factory() as cleanup:
            await cleanup.execute(
                text("DELETE FROM users WHERE lower(username) = :uname"),
                {"uname": username.lower()},
            )
            await cleanup.commit()
        await engine.dispose()


def test_seed_admin_missing_or_empty_env_vars(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("ADMIN_USERNAME", raising=False)
    monkeypatch.setenv("ADMIN_PASSWORD", "SecretPass123!")
    assert seed_admin_main() != 0
    captured = capsys.readouterr()
    assert "ADMIN_USERNAME" in captured.err
    assert "SecretPass123!" not in captured.out
    assert "SecretPass123!" not in captured.err

    monkeypatch.setenv("ADMIN_USERNAME", "valid_admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    assert seed_admin_main() != 0
    captured = capsys.readouterr()
    assert "ADMIN_PASSWORD" in captured.err


async def test_seed_admin_invalid_username_or_short_password(db_session: AsyncSession) -> None:
    engine = get_async_engine()
    factory = get_session_maker(engine)
    try:
        assert await seed_admin(factory, username="ab", password="ValidPassword123!") != 0
        assert await seed_admin(factory, username="valid_admin", password="short") != 0
    finally:
        await engine.dispose()


async def test_seed_admin_concurrent_runs_create_single_record() -> None:
    engine = get_async_engine()
    factory = get_session_maker(engine)
    username = f"ConcurrentAdmin_{uuid4().hex[:6]}"
    password = "ConcurrentPassword123!"

    try:
        codes = await asyncio.gather(
            seed_admin(session_factory=factory, username=username, password=password),
            seed_admin(session_factory=factory, username=username, password=password),
        )
        assert codes == [0, 0]

        async with factory() as session:
            count_res = await session.execute(
                select(func.count()).select_from(UserModel).where(
                    func.lower(UserModel.username) == username.lower()
                )
            )
            assert count_res.scalar_one() == 1
    finally:
        async with factory() as cleanup:
            await cleanup.execute(
                text("DELETE FROM users WHERE lower(username) = :uname"),
                {"uname": username.lower()},
            )
            await cleanup.commit()
        await engine.dispose()


async def test_seed_admin_logs_and_output_do_not_leak_password_or_hash(
    capsys: pytest.CaptureFixture[str],
) -> None:
    engine = get_async_engine()
    factory = get_session_maker(engine)
    username = f"LogAdmin_{uuid4().hex[:6]}"
    password = "NoLeakAdminPassword123!"

    try:
        with structlog.testing.capture_logs() as cap_logs:
            code = await seed_admin(session_factory=factory, username=username, password=password)
        assert code == 0

        captured = capsys.readouterr()
        combined = f"{captured.out}\n{captured.err}\n{cap_logs}"
        assert password not in combined
        assert "$argon2id$" not in combined
    finally:
        async with factory() as cleanup:
            await cleanup.execute(
                text("DELETE FROM users WHERE lower(username) = :uname"),
                {"uname": username.lower()},
            )
            await cleanup.commit()
        await engine.dispose()
