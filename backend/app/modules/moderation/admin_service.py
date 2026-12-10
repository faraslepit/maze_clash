from collections.abc import Awaitable, Callable
from uuid import UUID, uuid4

import structlog

from app.domain.entities import AuditLog, Match, User
from app.domain.enums import MatchStatus, UserRole, UserStatus
from app.domain.exceptions import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from app.domain.repositories import (
    IAuditRepository,
    IComplaintRepository,
    IMatchRepository,
    IUserRepository,
)
from app.modules.moderation.dto import (
    AdminMatchesResponseDTO,
    AdminMatchItemDTO,
    AdminUserItemDTO,
    AdminUsersResponseDTO,
)
from app.modules.moderation.ports import (
    ILeaderboardInvalidator,
    NoopLeaderboardInvalidator,
)

logger = structlog.get_logger(__name__)

CommitCallback = Callable[[], Awaitable[None]]


def _to_admin_user_dto(user: User) -> AdminUserItemDTO:
    return AdminUserItemDTO(
        id=user.id,
        username=user.username,
        role=user.role,
        status=user.status,
        total_points=user.total_points,
        created_at=user.created_at,
    )


class AdminService:
    """Application service for administrator user, role, match, and audit workflows (UC-15..UC-19)."""

    def __init__(
        self,
        *,
        user_repo: IUserRepository,
        match_repo: IMatchRepository,
        complaint_repo: IComplaintRepository,
        audit_repo: IAuditRepository,
        leaderboard_cache: ILeaderboardInvalidator | None = None,
        commit: CommitCallback | None = None,
    ) -> None:
        self._user_repo = user_repo
        self._match_repo = match_repo
        self._complaint_repo = complaint_repo
        self._audit_repo = audit_repo
        self._leaderboard_cache = leaderboard_cache or NoopLeaderboardInvalidator()
        self._commit = commit

    @staticmethod
    def _validate_pagination(page: int, page_size: int) -> None:
        if page < 1:
            raise ValidationError("Номер страницы должен быть >= 1")
        if not (1 <= page_size <= 100):
            raise ValidationError("Размер страницы должен быть от 1 до 100")

    async def list_users(
        self,
        *,
        query: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> AdminUsersResponseDTO:
        """Return paginated users filtered by username substring without password hashes (UC-15)."""
        self._validate_pagination(page, page_size)
        users = await self._user_repo.list_users(query=query)
        total_items = len(users)
        total_pages = max(1, (total_items + page_size - 1) // page_size)
        offset = (page - 1) * page_size
        page_users = users[offset : offset + page_size]

        return AdminUsersResponseDTO(
            page=page,
            page_size=page_size,
            total_items=total_items,
            total_pages=total_pages,
            items=[_to_admin_user_dto(u) for u in page_users],
        )

    async def set_block(
        self,
        *,
        admin_id: UUID,
        target_user_id: UUID,
        blocked: bool,
        reason: str | None = None,
    ) -> AdminUserItemDTO:
        """Block or unblock a non-admin user, record AuditLog, and invalidate leaderboard (UC-16)."""
        if admin_id == target_user_id:
            raise ForbiddenError("Администратор не может изменить статус блокировки самому себе")

        user = await self._user_repo.get_by_id(target_user_id)
        if user is None:
            raise NotFoundError("Пользователь не найден")

        if user.role == UserRole.ADMIN:
            raise ForbiddenError("Нельзя изменить статус блокировки администратора")

        target_status = UserStatus.BLOCKED if blocked else UserStatus.ACTIVE
        if user.status == target_status:
            raise ConflictError(
                "Пользователь уже заблокирован" if blocked else "Пользователь уже активен"
            )

        updated = await self._user_repo.update_status(target_user_id, target_status)
        cleaned_reason = reason.strip() if reason and reason.strip() else None
        await self._audit_repo.append(
            AuditLog(
                id=uuid4(),
                actor_id=admin_id,
                action="BLOCK_USER" if blocked else "UNBLOCK_USER",
                target_id=target_user_id,
                reason=cleaned_reason,
            )
        )
        if self._commit is not None:
            await self._commit()

        await self._leaderboard_cache.invalidate()
        logger.info(
            "admin_user_status_changed",
            admin_id=str(admin_id),
            target_user_id=str(target_user_id),
            status=target_status.value,
        )
        return _to_admin_user_dto(updated)

    async def set_moderator(
        self,
        *,
        admin_id: UUID,
        target_user_id: UUID,
        is_moderator: bool,
    ) -> AdminUserItemDTO:
        """Grant or revoke MODERATOR role; on revoke release IN_REVIEW complaints (UC-19)."""
        if admin_id == target_user_id:
            raise ForbiddenError("Администратор не может изменить собственную роль")

        user = await self._user_repo.get_by_id(target_user_id)
        if user is None:
            raise NotFoundError("Пользователь не найден")

        if user.role == UserRole.ADMIN:
            raise ForbiddenError("Нельзя изменить роль администратора")

        if is_moderator:
            if user.status != UserStatus.ACTIVE:
                raise ConflictError("Назначить модератором можно только активного пользователя")
            if user.role != UserRole.PLAYER:
                raise ConflictError("Пользователь уже имеет роль модератора")

            updated = await self._user_repo.update_role(target_user_id, UserRole.MODERATOR)
            await self._audit_repo.append(
                AuditLog(
                    id=uuid4(),
                    actor_id=admin_id,
                    action="GRANT_MODERATOR",
                    target_id=target_user_id,
                    reason=None,
                )
            )
            released_count = 0
        else:
            if user.role != UserRole.MODERATOR:
                raise ConflictError("Пользователь не является модератором")

            updated = await self._user_repo.update_role(target_user_id, UserRole.PLAYER)
            released_count = await self._complaint_repo.release_by_moderator(target_user_id)
            await self._audit_repo.append(
                AuditLog(
                    id=uuid4(),
                    actor_id=admin_id,
                    action="REVOKE_MODERATOR",
                    target_id=target_user_id,
                    reason=f"released_complaints={released_count}" if released_count else None,
                )
            )

        if self._commit is not None:
            await self._commit()

        logger.info(
            "admin_user_role_changed",
            admin_id=str(admin_id),
            target_user_id=str(target_user_id),
            role=updated.role.value,
            released_complaints=released_count,
        )
        return _to_admin_user_dto(updated)

    async def _build_match_item(
        self,
        match: Match,
        user_cache: dict[UUID, User | None],
    ) -> AdminMatchItemDTO:
        for uid in (match.player1_id, match.player2_id):
            if uid not in user_cache:
                user_cache[uid] = await self._user_repo.get_by_id(uid)
        p1 = user_cache[match.player1_id]
        p2 = user_cache[match.player2_id]

        return AdminMatchItemDTO(
            id=match.id,
            player1_id=match.player1_id,
            player1_username=p1.username if p1 is not None else str(match.player1_id),
            player2_id=match.player2_id,
            player2_username=p2.username if p2 is not None else str(match.player2_id),
            level=match.level,
            status=match.status,
            outcome=match.outcome,
            winner_id=match.winner_id,
            p1_points=match.p1_points,
            p2_points=match.p2_points,
            cancelled_by=match.cancelled_by,
            cancel_reason=match.cancel_reason,
            created_at=match.created_at,
            finished_at=match.finished_at,
        )

    async def list_matches(
        self,
        *,
        status_filter: MatchStatus | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> AdminMatchesResponseDTO:
        """List matches with optional status filter, strictly excluding seed and gameplay state."""
        self._validate_pagination(page, page_size)
        matches = await self._match_repo.list_matches(status_filter=status_filter)
        total_items = len(matches)
        total_pages = max(1, (total_items + page_size - 1) // page_size)
        offset = (page - 1) * page_size
        page_matches = matches[offset : offset + page_size]

        user_cache: dict[UUID, User | None] = {}
        items = [await self._build_match_item(m, user_cache) for m in page_matches]
        return AdminMatchesResponseDTO(
            page=page,
            page_size=page_size,
            total_items=total_items,
            total_pages=total_pages,
            items=items,
        )

    async def cancel_match(
        self,
        *,
        admin_id: UUID,
        match_id: UUID,
        reason: str,
    ) -> AdminMatchItemDTO:
        """Cancel a FINISHED match result, revert points, audit, and invalidate leaderboard (UC-18)."""
        cleaned_reason = reason.strip()
        if not cleaned_reason:
            raise ValidationError("Причина отмены результата матча обязательна")

        cancelled = await self._match_repo.cancel_and_revert_points(
            match_id=match_id,
            admin_id=admin_id,
            reason=cleaned_reason,
        )
        if self._commit is not None:
            await self._commit()

        await self._leaderboard_cache.invalidate()
        logger.info(
            "admin_match_cancelled",
            admin_id=str(admin_id),
            match_id=str(match_id),
        )
        return await self._build_match_item(cancelled, {})
