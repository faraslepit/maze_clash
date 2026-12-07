from uuid import UUID

import structlog

from app.domain.entities import User
from app.domain.enums import DifficultyLevel, UserRole, UserStatus
from app.domain.exceptions import DomainError
from app.modules.matchmaking.dto import (
    EnqueueStatus,
    JoinQueueResultDTO,
    LeaveQueueResultDTO,
    QueueEventDTO,
    QueueJoinedPayload,
    QueueLeftPayload,
)
from app.modules.matchmaking.ports import (
    IActiveMatchChecker,
    IMatchStarter,
    IQueueAdapter,
)

logger = structlog.get_logger(__name__)


class MatchmakingError(DomainError):
    """Domain error raised by MatchmakingService with a standardized WS error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class PairPlayersUnavailableError(DomainError):
    """Raised by IMatchStarter when a paired player disconnected before match creation."""

    def __init__(self, *, player1_available: bool, player2_available: bool) -> None:
        super().__init__("Paired player disconnected before match start")
        self.player1_available = player1_available
        self.player2_available = player2_available


def _parse_level(level: DifficultyLevel | str) -> DifficultyLevel:
    if isinstance(level, DifficultyLevel):
        return level
    if not isinstance(level, str):
        raise MatchmakingError("INVALID_LEVEL", "Недопустимый уровень сложности")
    try:
        return DifficultyLevel(level)
    except ValueError as exc:
        raise MatchmakingError("INVALID_LEVEL", "Недопустимый уровень сложности") from exc


class MatchmakingService:
    """Application service for difficulty-isolated 1x1 matchmaking queues (UC-03, UC-04)."""

    def __init__(
        self,
        *,
        queue_adapter: IQueueAdapter,
        active_match_checker: IActiveMatchChecker,
        match_starter: IMatchStarter,
    ) -> None:
        self._queue = queue_adapter
        self._active_match_checker = active_match_checker
        self._match_starter = match_starter

    async def join_queue(
        self,
        user: User,
        level: DifficultyLevel | str,
    ) -> JoinQueueResultDTO:
        """Validate eligibility and level, then atomically enqueue or pair and start a match."""
        level_label = level.value if isinstance(level, DifficultyLevel) else str(level)

        if user.status != UserStatus.ACTIVE:
            logger.info("queue_join_rejected", user_id=str(user.id), level=level_label)
            raise MatchmakingError("USER_BLOCKED", "Учётная запись заблокирована")

        if user.role not in (UserRole.PLAYER, UserRole.MODERATOR):
            logger.info("queue_join_rejected", user_id=str(user.id), level=level_label)
            raise MatchmakingError("FORBIDDEN_ROLE", "Недостаточно прав для поиска матча")

        try:
            parsed_level = _parse_level(level)
        except MatchmakingError:
            logger.info("queue_join_rejected", user_id=str(user.id), level=level_label)
            raise

        if self._active_match_checker.is_in_match(user.id):
            logger.info("queue_join_rejected", user_id=str(user.id), level=parsed_level.value)
            raise MatchmakingError("ALREADY_IN_MATCH", "Игрок уже находится в активном матче")

        if await self._queue.is_queued(user.id):
            logger.info("queue_join_rejected", user_id=str(user.id), level=parsed_level.value)
            raise MatchmakingError("ALREADY_IN_QUEUE", "Игрок уже находится в очереди поиска")

        while True:
            result = await self._queue.enqueue_or_pair(user.id, parsed_level)
            if result.status == EnqueueStatus.ALREADY_QUEUED:
                logger.info("queue_join_rejected", user_id=str(user.id), level=parsed_level.value)
                raise MatchmakingError("ALREADY_IN_QUEUE", "Игрок уже находится в очереди поиска")

            if result.status == EnqueueStatus.QUEUED:
                logger.info("queue_joined", user_id=str(user.id), level=parsed_level.value)
                return JoinQueueResultDTO(
                    status="queued",
                    level=parsed_level,
                    event=QueueEventDTO(
                        type="queue.joined",
                        payload=QueueJoinedPayload(level=parsed_level),
                    ),
                )

            if result.pair is None or result.pair.player1_id == result.pair.player2_id:
                raise MatchmakingError("MATCH_START_FAILED", "Не удалось сформировать пару")

            pair = result.pair
            try:
                await self._match_starter.start_match(
                    pair.player1_id, pair.player2_id, parsed_level
                )
                break
            except PairPlayersUnavailableError as exc:
                if exc.player1_available:
                    await self._restore_waiting_player(pair.player1_id, parsed_level)
                if exc.player2_available and not exc.player1_available:
                    logger.info("queue_pair_skipped", user_id=str(user.id), level=parsed_level.value)
                    continue
                logger.info("match_start_failed", user_id=str(user.id), level=parsed_level.value)
                raise MatchmakingError(
                    "MATCH_START_FAILED",
                    "Не удалось запустить матч, попробуйте снова",
                ) from exc
            except Exception as exc:
                logger.error("match_start_failed", user_id=str(user.id), level=parsed_level.value)
                await self._restore_waiting_player(pair.player1_id, parsed_level)
                raise MatchmakingError(
                    "MATCH_START_FAILED",
                    "Не удалось запустить матч, попробуйте снова",
                ) from exc

        logger.info("queue_paired", user_id=str(user.id), level=parsed_level.value)
        return JoinQueueResultDTO(
            status="paired",
            level=parsed_level,
            player1_id=pair.player1_id,
            player2_id=pair.player2_id,
            event=None,
        )

    async def leave_queue(self, user_id: UUID) -> LeaveQueueResultDTO:
        """Idempotently remove user_id from matchmaking queue and return queue.left if removed."""
        removed = await self._queue.leave(user_id)
        if not removed:
            return LeaveQueueResultDTO(removed=False, event=None)

        logger.info("queue_left", user_id=str(user_id))
        return LeaveQueueResultDTO(
            removed=True,
            event=QueueEventDTO(
                type="queue.left",
                payload=QueueLeftPayload(reason="cancelled"),
            ),
        )

    async def handle_disconnect(self, user_id: UUID) -> bool:
        """Idempotently remove user_id from matchmaking queue on WebSocket disconnect (СЦ-03 И3)."""
        removed = await self._queue.remove(user_id)
        if removed:
            logger.info("queue_removed_on_disconnect", user_id=str(user_id))
        return removed

    async def _restore_waiting_player(self, player_id: UUID, level: DifficultyLevel) -> None:
        if self._active_match_checker.is_in_match(player_id):
            return
        try:
            await self._queue.restore_to_front(player_id, level)
        except Exception:  # noqa: BLE001
            logger.error(
                "queue_restore_failed",
                user_id=str(player_id),
                level=level.value,
            )
