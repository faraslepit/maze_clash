from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from app.domain.enums import DifficultyLevel
from app.modules.matchmaking.dto import EnqueueResult


@runtime_checkable
class IQueueAdapter(Protocol):
    """Outbound port for atomic matchmaking queues by difficulty level."""

    async def enqueue_or_pair(self, user_id: UUID, level: DifficultyLevel) -> EnqueueResult:
        """Atomically enqueue user_id or pop a waiting opponent in FIFO order."""
        ...

    async def leave(self, user_id: UUID) -> bool:
        """Remove user_id from their current queue; return True if they were queued."""
        ...

    async def is_queued(self, user_id: UUID) -> bool:
        """Return True if user_id is currently present in any matchmaking queue."""
        ...

    async def remove(self, user_id: UUID) -> bool:
        """Idempotently remove user_id from any queue on WebSocket disconnect."""
        ...

    async def restore_to_front(self, user_id: UUID, level: DifficultyLevel) -> bool:
        """Restore a popped waiting player to the head of the queue if match start failed."""
        ...


@runtime_checkable
class IActiveMatchChecker(Protocol):
    """Outbound port to verify whether a user is currently in an active match."""

    def is_in_match(self, user_id: UUID) -> bool:
        """Return True iff user_id currently belongs to an active match."""
        ...


@runtime_checkable
class IMatchStarter(Protocol):
    """Outbound port for starting a 1x1 match once two players have been paired."""

    async def start_match(
        self,
        player1_id: UUID,
        player2_id: UUID,
        level: DifficultyLevel,
    ) -> Any:
        """Create and start a match for two distinct paired players."""
        ...
