from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, verify_password
from app.domain.entities import User
from app.domain.enums import UserRole, UserStatus
from app.domain.exceptions import ConflictError
from app.infrastructure.db.repositories import SQLAlchemyUserRepository


async def test_user_repository_create_and_get_by_id_and_login_ci(
    db_session: AsyncSession,
) -> None:
    repo = SQLAlchemyUserRepository(db_session)
    suffix = uuid4().hex[:6]
    username = f"PlayerOne_{suffix}"
    password_hash = await hash_password("SecretPass123!")

    user = User(
        id=uuid4(),
        username=username,
        password_hash=password_hash,
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
        total_points=0,
    )
    created = await repo.create(user)

    assert created.id == user.id
    assert created.username == username
    assert created.password_hash.startswith("$argon2id$")
    assert await verify_password("SecretPass123!", created.password_hash) is True

    by_id = await repo.get_by_id(user.id)
    assert by_id is not None
    assert by_id.id == user.id
    assert by_id.username == username

    # Case-insensitive lookup (Д-17, СЦ-01)
    by_lower = await repo.get_by_login_ci(username.lower())
    assert by_lower is not None
    assert by_lower.id == user.id

    by_upper = await repo.get_by_login_ci(username.upper())
    assert by_upper is not None
    assert by_upper.id == user.id

    assert await repo.get_by_id(uuid4()) is None
    assert await repo.get_by_login_ci(f"missing_{suffix}") is None


async def test_user_repository_rejects_case_insensitive_duplicate(
    db_session: AsyncSession,
) -> None:
    repo = SQLAlchemyUserRepository(db_session)
    suffix = uuid4().hex[:6]
    username = f"PlayerOne_{suffix}"

    first = User(
        id=uuid4(),
        username=username,
        password_hash="argon2id$hash1",
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
    )
    await repo.create(first)

    # СЦ-01 И2: duplicate username differing only by case must fail
    duplicate = User(
        id=uuid4(),
        username=username.lower(),
        password_hash="argon2id$hash2",
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
    )
    with pytest.raises(ConflictError):
        await repo.create(duplicate)
