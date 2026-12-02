from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.domain.entities import User
from app.domain.enums import UserRole
from app.domain.exceptions import (
    AccountBlockedError,
    ForbiddenError,
    UnauthorizedError,
)
from app.domain.repositories import IUserRepository
from app.infrastructure.db.repositories import SQLAlchemyUserRepository
from app.infrastructure.db.session import get_async_engine, get_session_maker
from app.modules.auth.service import AuthService

_bearer_scheme = HTTPBearer(auto_error=False)


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield a request-scoped AsyncSession, committing on success or rolling back on error."""
    session_maker = getattr(request.app.state, "db_session_maker", None)
    transient_engine = None
    if session_maker is None:
        transient_engine = get_async_engine()
        session_maker = get_session_maker(transient_engine)

    try:
        async with session_maker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
    finally:
        if transient_engine is not None:
            await transient_engine.dispose()


def get_user_repository(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> IUserRepository:
    """Provide SQLAlchemyUserRepository bound to the current request session."""
    return SQLAlchemyUserRepository(session)


def get_auth_service(
    user_repo: Annotated[IUserRepository, Depends(get_user_repository)],
) -> AuthService:
    """Provide AuthService with injected user repository."""
    return AuthService(user_repo)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    user_repo: Annotated[IUserRepository, Depends(get_user_repository)],
) -> User:
    """Authenticate Bearer JWT and load up-to-date user role and status from PostgreSQL."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedError("Требуется авторизация")

    payload = decode_access_token(credentials.credentials)
    user = await user_repo.get_by_id(payload.user_id)
    if user is None:
        raise UnauthorizedError("Пользователь не найден")

    if not user.can_login():
        raise AccountBlockedError("Учётная запись заблокирована")

    return user


def require_roles(
    *allowed_roles: UserRole,
) -> Callable[..., Coroutine[Any, Any, User]]:
    """RBAC guard dependency ensuring the authenticated user has one of allowed_roles."""

    async def _guard(current_user: Annotated[User, Depends(get_current_user)]) -> User:
        if current_user.role not in allowed_roles:
            raise ForbiddenError("Недостаточно прав для выполнения действия")
        return current_user

    return _guard
