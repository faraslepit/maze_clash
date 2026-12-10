from collections.abc import AsyncIterator, Callable, Coroutine, Mapping
from typing import Annotated, Any
from uuid import UUID

import structlog
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import decode_access_token
from app.domain.entities import Match, User
from app.domain.enums import DifficultyLevel, MatchOutcome, MatchStatus, UserRole
from app.domain.exceptions import (
    AccountBlockedError,
    ForbiddenError,
    UnauthorizedError,
)
from app.domain.repositories import (
    IAuditRepository,
    IComplaintRepository,
    IMatchRepository,
    IUserRepository,
)
from app.gateway.ws_manager import WebSocketConnectionManager
from app.infrastructure.db.repositories import (
    SQLAlchemyAuditRepository,
    SQLAlchemyComplaintRepository,
    SQLAlchemyMatchRepository,
    SQLAlchemyUserRepository,
)
from app.infrastructure.db.session import get_async_engine, get_session_maker
from app.modules.auth.service import AuthService
from app.modules.game_engine.manager import GameSessionManager
from app.modules.game_engine.ports import IMatchLifecycleHandler
from app.modules.game_engine.session import MatchSession
from app.modules.matchmaking.ports import IMatchStarter
from app.modules.matchmaking.service import PairPlayersUnavailableError
from app.modules.moderation.admin_service import AdminService
from app.modules.moderation.complaint_service import ComplaintService
from app.modules.rating.ports import ILeaderboardCache, NoopLeaderboardCache
from app.modules.rating.service import RatingService

_bearer_scheme = HTTPBearer(auto_error=False)
logger = structlog.get_logger(__name__)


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
                if session.in_transaction():
                    await session.commit()
            except Exception:
                if session.in_transaction():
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


def get_match_repository(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> IMatchRepository:
    """Provide SQLAlchemyMatchRepository bound to the current request session."""
    return SQLAlchemyMatchRepository(session)


def get_complaint_repository(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> IComplaintRepository:
    """Provide SQLAlchemyComplaintRepository bound to the current request session."""
    return SQLAlchemyComplaintRepository(session)


def get_audit_repository(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> IAuditRepository:
    """Provide SQLAlchemyAuditRepository bound to the current request session."""
    return SQLAlchemyAuditRepository(session)


def get_leaderboard_cache(request: Request) -> ILeaderboardCache:
    """Provide configured ILeaderboardCache from app.state (Noop fallback in isolated tests)."""
    cache = getattr(request.app.state, "leaderboard_cache", None)
    return cache if cache is not None else NoopLeaderboardCache()


def get_auth_service(
    user_repo: Annotated[IUserRepository, Depends(get_user_repository)],
) -> AuthService:
    """Provide AuthService with injected user repository."""
    return AuthService(user_repo)


def get_rating_service(
    match_repo: Annotated[IMatchRepository, Depends(get_match_repository)],
    user_repo: Annotated[IUserRepository, Depends(get_user_repository)],
    complaint_repo: Annotated[IComplaintRepository, Depends(get_complaint_repository)],
    leaderboard_cache: Annotated[ILeaderboardCache, Depends(get_leaderboard_cache)],
) -> RatingService:
    """Provide RatingService with repositories and leaderboard cache."""
    return RatingService(
        match_repo=match_repo,
        user_repo=user_repo,
        leaderboard_cache=leaderboard_cache,
        complaint_repo=complaint_repo,
    )


def get_complaint_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    complaint_repo: Annotated[IComplaintRepository, Depends(get_complaint_repository)],
    match_repo: Annotated[IMatchRepository, Depends(get_match_repository)],
    user_repo: Annotated[IUserRepository, Depends(get_user_repository)],
    leaderboard_cache: Annotated[ILeaderboardCache, Depends(get_leaderboard_cache)],
) -> ComplaintService:
    """Provide ComplaintService with repositories, cache invalidator, and commit callback."""
    return ComplaintService(
        complaint_repo=complaint_repo,
        match_repo=match_repo,
        user_repo=user_repo,
        leaderboard_cache=leaderboard_cache,
        commit=session.commit,
    )


def get_admin_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user_repo: Annotated[IUserRepository, Depends(get_user_repository)],
    match_repo: Annotated[IMatchRepository, Depends(get_match_repository)],
    complaint_repo: Annotated[IComplaintRepository, Depends(get_complaint_repository)],
    audit_repo: Annotated[IAuditRepository, Depends(get_audit_repository)],
    leaderboard_cache: Annotated[ILeaderboardCache, Depends(get_leaderboard_cache)],
) -> AdminService:
    """Provide AdminService with repositories, cache invalidator, and commit callback."""
    return AdminService(
        user_repo=user_repo,
        match_repo=match_repo,
        complaint_repo=complaint_repo,
        audit_repo=audit_repo,
        leaderboard_cache=leaderboard_cache,
        commit=session.commit,
    )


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


class DatabaseMatchLifecycleHandler(IMatchLifecycleHandler):
    """Persists match start, status transitions, and finalization outside turn ticks (Assumption 5)."""

    def __init__(
        self,
        session_maker: async_sessionmaker[AsyncSession],
        leaderboard_cache: ILeaderboardCache | None = None,
    ) -> None:
        self._session_maker = session_maker
        self._leaderboard_cache = leaderboard_cache or NoopLeaderboardCache()

    async def on_match_started(
        self,
        match_id: UUID,
        player1_id: UUID,
        player2_id: UUID,
        level: DifficultyLevel,
        seed: int,
    ) -> None:
        match = Match(
            id=match_id,
            player1_id=player1_id,
            player2_id=player2_id,
            level=level,
            status=MatchStatus.RUNNING,
            seed=seed,
            p1_points=0,
            p2_points=0,
        )
        try:
            async with self._session_maker() as session:
                repo = SQLAlchemyMatchRepository(session)
                await repo.create_match(match)
                await session.commit()
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "match_start_db_error",
                match_id=str(match_id),
                exc_type=type(exc).__name__,
            )

    async def on_match_status_changed(self, match_id: UUID, status: MatchStatus) -> None:
        try:
            async with self._session_maker() as session:
                repo = SQLAlchemyMatchRepository(session)
                await repo.update_status(match_id, status)
                await session.commit()
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "match_status_db_error",
                match_id=str(match_id),
                status=status.value,
                exc_type=type(exc).__name__,
            )

    async def on_match_finished(
        self,
        match_id: UUID,
        outcome: MatchOutcome,
        winner_id: UUID | None,
    ) -> Mapping[UUID, int]:
        async with self._session_maker() as session:
            match_repo = SQLAlchemyMatchRepository(session)
            rating_service = RatingService(
                match_repo=match_repo,
                leaderboard_cache=self._leaderboard_cache,
                commit=session.commit,
            )
            return await rating_service.finalize_match(match_id, outcome, winner_id)


class MatchStarterAdapter(IMatchStarter):
    """Adapter bridging MatchmakingService to GameSessionManager with WS readiness checks."""

    def __init__(
        self,
        session_manager: GameSessionManager,
        ws_manager: WebSocketConnectionManager,
    ) -> None:
        self._session_manager = session_manager
        self._ws_manager = ws_manager

    async def start_match(
        self,
        player1_id: UUID,
        player2_id: UUID,
        level: DifficultyLevel,
    ) -> MatchSession:
        p1_connected = self._ws_manager.is_connected(player1_id)
        p2_connected = self._ws_manager.is_connected(player2_id)
        if not p1_connected or not p2_connected:
            raise PairPlayersUnavailableError(
                player1_available=p1_connected,
                player2_available=p2_connected,
            )
        return await self._session_manager.create_match(player1_id, player2_id, level)
