from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import User
from app.domain.enums import UserRole, UserStatus
from app.domain.exceptions import ConflictError
from app.domain.repositories import IUserRepository
from app.infrastructure.db.models import UserModel


class SQLAlchemyUserRepository(IUserRepository):
    """PostgreSQL implementation of IUserRepository using SQLAlchemy 2.0 Async."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _to_domain(model: UserModel) -> User:
        return User(
            id=model.id,
            username=model.username,
            password_hash=model.password_hash,
            role=UserRole(model.role),
            status=UserStatus(model.status),
            total_points=model.total_points,
            created_at=model.created_at,
        )

    async def get_by_id(self, user_id: UUID) -> User | None:
        result = await self._session.execute(select(UserModel).where(UserModel.id == user_id))
        model = result.scalar_one_or_none()
        return self._to_domain(model) if model is not None else None

    async def get_by_login_ci(self, username: str) -> User | None:
        result = await self._session.execute(
            select(UserModel).where(func.lower(UserModel.username) == username.lower())
        )
        model = result.scalar_one_or_none()
        return self._to_domain(model) if model is not None else None

    async def create(self, user: User) -> User:
        model = UserModel(
            id=user.id,
            username=user.username,
            password_hash=user.password_hash,
            role=user.role.value,
            status=user.status.value,
            total_points=user.total_points,
            created_at=user.created_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("Username already exists") from exc
        return self._to_domain(model)

    async def update_status(self, user_id: UUID, status: UserStatus) -> User:
        raise NotImplementedError("Implemented in Iteration 5")

    async def update_role(self, user_id: UUID, role: UserRole) -> User:
        raise NotImplementedError("Implemented in Iteration 5")

    async def list_users(self, query: str | None = None) -> list[User]:
        raise NotImplementedError("Implemented in Iteration 5")

    async def list_leaderboard(self, page: int, page_size: int) -> tuple[list[User], int]:
        raise NotImplementedError("Implemented in Iteration 5")
