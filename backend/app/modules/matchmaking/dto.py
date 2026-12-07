from dataclasses import dataclass
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.domain.enums import DifficultyLevel


class EnqueueStatus(StrEnum):
    """Atomic queue adapter outcomes returned by IQueueAdapter.enqueue_or_pair."""

    QUEUED = "queued"
    PAIRED = "paired"
    ALREADY_QUEUED = "already_queued"


@dataclass(frozen=True)
class QueuePair:
    """Matched pair of distinct players extracted from a difficulty queue in FIFO order."""

    player1_id: UUID
    player2_id: UUID
    level: DifficultyLevel


@dataclass(frozen=True)
class EnqueueResult:
    """Result of an atomic enqueue_or_pair operation."""

    status: EnqueueStatus
    level: DifficultyLevel
    pair: QueuePair | None = None


class QueueJoinedPayload(BaseModel):
    """Payload for the 'queue.joined' WebSocket event (Assumption 4, СЦ-03 А1)."""

    level: DifficultyLevel


class QueueLeftPayload(BaseModel):
    """Payload for the 'queue.left' WebSocket event (Assumption 4, СЦ-03 А2)."""

    reason: str


class QueueEventDTO(BaseModel):
    """WebSocket event DTO returned by MatchmakingService without performing WS I/O."""

    type: Literal["queue.joined", "queue.left"]
    payload: QueueJoinedPayload | QueueLeftPayload


class JoinQueueResultDTO(BaseModel):
    """Result returned by MatchmakingService.join_queue."""

    status: Literal["queued", "paired"]
    level: DifficultyLevel
    player1_id: UUID | None = None
    player2_id: UUID | None = None
    event: QueueEventDTO | None = None


class LeaveQueueResultDTO(BaseModel):
    """Result returned by MatchmakingService.leave_queue."""

    removed: bool
    event: QueueEventDTO | None = None
