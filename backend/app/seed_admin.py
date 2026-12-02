import asyncio
import os
import sys
from uuid import uuid4

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import configure_logging
from app.core.security import hash_password
from app.domain.entities import User
from app.domain.enums import UserRole, UserStatus
from app.domain.exceptions import ConflictError, ValidationError
from app.infrastructure.db.repositories import SQLAlchemyUserRepository
from app.infrastructure.db.session import get_async_engine, get_session_maker
from app.modules.auth.service import validate_password, validate_username

logger = structlog.get_logger(__name__)


async def seed_admin(
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    username: str | None = None,
    password: str | None = None,
) -> int:
    """Idempotently create the initial ADMIN user from ADMIN_USERNAME and ADMIN_PASSWORD."""
    raw_username = username if username is not None else os.environ.get("ADMIN_USERNAME")
    raw_password = password if password is not None else os.environ.get("ADMIN_PASSWORD")

    if not raw_username or not raw_username.strip():
        logger.error("seed_admin_config_error", missing_var="ADMIN_USERNAME")
        print("Error: ADMIN_USERNAME environment variable is required.", file=sys.stderr)
        return 1

    if not raw_password:
        logger.error("seed_admin_config_error", missing_var="ADMIN_PASSWORD")
        print("Error: ADMIN_PASSWORD environment variable is required.", file=sys.stderr)
        return 1

    try:
        validate_username(raw_username)
        validate_password(raw_password)
    except ValidationError as exc:
        logger.error("seed_admin_validation_error", error=str(exc))
        print(f"Error: invalid admin credentials configuration: {exc}", file=sys.stderr)
        return 1

    owns_engine = session_factory is None
    engine = get_async_engine() if owns_engine else None
    factory = session_factory or get_session_maker(engine)  # type: ignore[arg-type]

    try:
        async with factory() as session:
            repo = SQLAlchemyUserRepository(session)
            existing = await repo.get_by_login_ci(raw_username)
            if existing is not None:
                if existing.role == UserRole.ADMIN:
                    logger.info("seed_admin_already_exists", user_id=str(existing.id))
                    return 0
                logger.error(
                    "seed_admin_role_conflict",
                    user_id=str(existing.id),
                    role=existing.role.value,
                )
                print(
                    f"Error: user '{raw_username}' exists with non-ADMIN role.",
                    file=sys.stderr,
                )
                return 1

            password_hash = await hash_password(raw_password)
            admin_user = User(
                id=uuid4(),
                username=raw_username,
                password_hash=password_hash,
                role=UserRole.ADMIN,
                status=UserStatus.ACTIVE,
                total_points=0,
            )
            try:
                created = await repo.create(admin_user)
                await session.commit()
            except ConflictError:
                existing_after_race = await repo.get_by_login_ci(raw_username)
                if existing_after_race is not None and existing_after_race.role == UserRole.ADMIN:
                    logger.info(
                        "seed_admin_already_exists",
                        user_id=str(existing_after_race.id),
                    )
                    return 0
                logger.error(
                    "seed_admin_role_conflict",
                    user_id=str(existing_after_race.id) if existing_after_race else None,
                )
                return 1

            logger.info("seed_admin_created", user_id=str(created.id))
            return 0
    finally:
        if engine is not None:
            await engine.dispose()


def main() -> int:
    """CLI entrypoint for `python -m app.seed_admin`."""
    configure_logging(os.environ.get("LOG_LEVEL", "INFO"))
    return asyncio.run(seed_admin())


if __name__ == "__main__":
    raise SystemExit(main())
