from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import Match, User
from app.domain.enums import (
    DifficultyLevel,
    MatchOutcome,
    MatchStatus,
    UserRole,
    UserStatus,
)
from app.domain.exceptions import ConflictError, InvalidStateTransitionError
from app.domain.repositories import IMatchRepository, IUserRepository
from app.infrastructure.db.models import MatchModel, UserModel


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


class SQLAlchemyMatchRepository(IMatchRepository):
    """PostgreSQL implementation of IMatchRepository using SQLAlchemy 2.0 Async."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _to_domain(model: MatchModel) -> Match:
        return Match(
            id=model.id,
            player1_id=model.player1_id,
            player2_id=model.player2_id,
            level=DifficultyLevel(model.level),
            status=MatchStatus(model.status),
            seed=model.seed,
            outcome=MatchOutcome(model.outcome) if model.outcome is not None else None,
            winner_id=model.winner_id,
            p1_points=model.p1_points,
            p2_points=model.p2_points,
            cancelled_by=model.cancelled_by,
            cancel_reason=model.cancel_reason,
            created_at=model.created_at,
            finished_at=model.finished_at,
        )

    async def get_by_id(self, match_id: UUID) -> Match | None:
        result = await self._session.execute(select(MatchModel).where(MatchModel.id == match_id))
        model = result.scalar_one_or_none()
        return self._to_domain(model) if model is not None else None

    async def create_match(self, match: Match) -> Match:
        model = MatchModel(
            id=match.id,
            player1_id=match.player1_id,
            player2_id=match.player2_id,
            level=match.level.value,
            status=match.status.value,
            outcome=match.outcome.value if match.outcome is not None else None,
            winner_id=match.winner_id,
            seed=match.seed,
            p1_points=match.p1_points,
            p2_points=match.p2_points,
            cancelled_by=match.cancelled_by,
            cancel_reason=match.cancel_reason,
            created_at=match.created_at,
            finished_at=match.finished_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("Match could not be persisted") from exc
        return self._to_domain(model)

    async def update_status(self, match_id: UUID, status: MatchStatus) -> None:
        if status not in (MatchStatus.RUNNING, MatchStatus.PAUSED):
            raise InvalidStateTransitionError(
                f"update_status supports only RUNNING/PAUSED, got {status.value}"
            )
        stmt = (
            update(MatchModel)
            .where(
                MatchModel.id == match_id,
                MatchModel.status.in_([MatchStatus.RUNNING.value, MatchStatus.PAUSED.value]),
            )
            .values(status=status.value)
        )
        await self._session.execute(stmt)

    async def abort_unfinished_matches(self) -> int:
        """Mark stale RUNNING/PAUSED matches as FINISHED with outcome ABORTED on startup."""
        stmt = (
            update(MatchModel)
            .where(
                MatchModel.status.in_(
                    [MatchStatus.RUNNING.value, MatchStatus.PAUSED.value]
                )
            )
            .values(
                status=MatchStatus.FINISHED.value,
                outcome=MatchOutcome.ABORTED.value,
                winner_id=None,
                p1_points=0,
                p2_points=0,
                finished_at=datetime.now(UTC),
            )
        )
        result = await self._session.execute(stmt)
        return int(result.rowcount or 0)

    async def save_with_points(
        self,
        match_id: UUID,
        outcome: MatchOutcome,
        winner_id: UUID | None,
        p1_points: int,
        p2_points: int,
    ) -> Match:
        raise NotImplementedError("Implemented in Step 5.1")

    async def cancel_and_revert_points(
        self,
        match_id: UUID,
        admin_id: UUID,
        reason: str,
    ) -> Match:
        raise NotImplementedError("Implemented in Step 5.4")

    async def list_matches(self, status_filter: MatchStatus | None = None) -> list[Match]:
        raise NotImplementedError("Implemented in Step 5.4")

    async def get_user_history(self, user_id: UUID) -> list[Match]:
        raise NotImplementedError("Implemented in Step 5.5")
