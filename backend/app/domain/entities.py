from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from app.domain.enums import (
    ComplaintDecision,
    ComplaintStatus,
    DifficultyLevel,
    MatchOutcome,
    MatchStatus,
    UserRole,
    UserStatus,
)
from app.domain.exceptions import (
    ForbiddenError,
    InvalidStateTransitionError,
    ValidationError,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class User:
    """Domain entity representing a registered user account."""

    id: UUID
    username: str
    password_hash: str
    role: UserRole
    status: UserStatus
    total_points: int = 0
    created_at: datetime = field(default_factory=_utcnow)

    def can_login(self) -> bool:
        """Return True if the account is allowed to authenticate (ДС-3)."""
        return self.status == UserStatus.ACTIVE

    def can_play(self) -> bool:
        """Return True if the user may enter matchmaking or play (Д-14, ДС-3)."""
        return self.status == UserStatus.ACTIVE and self.role in (
            UserRole.PLAYER,
            UserRole.MODERATOR,
        )


@dataclass
class Match:
    """Domain entity representing a 1x1 maze match."""

    id: UUID
    player1_id: UUID
    player2_id: UUID
    level: DifficultyLevel
    status: MatchStatus
    seed: int
    outcome: MatchOutcome | None = None
    winner_id: UUID | None = None
    p1_points: int = 0
    p2_points: int = 0
    cancelled_by: UUID | None = None
    cancel_reason: str | None = None
    created_at: datetime = field(default_factory=_utcnow)
    finished_at: datetime | None = None

    def finish(
        self,
        outcome: MatchOutcome,
        winner_id: UUID | None,
        p1_points: int,
        p2_points: int,
        finished_at: datetime | None = None,
    ) -> None:
        """Transition match from RUNNING/PAUSED to FINISHED with outcome and points (ДС-1)."""
        if self.status not in (MatchStatus.RUNNING, MatchStatus.PAUSED):
            raise InvalidStateTransitionError(
                f"Cannot finish match from status {self.status.value}"
            )
        self.status = MatchStatus.FINISHED
        self.outcome = outcome
        self.winner_id = winner_id
        self.p1_points = p1_points
        self.p2_points = p2_points
        self.finished_at = finished_at or _utcnow()

    def cancel_result(self, admin_id: UUID, reason: str) -> None:
        """Cancel a FINISHED match result with a mandatory reason (ДС-1, UC-18)."""
        if self.status != MatchStatus.FINISHED:
            raise InvalidStateTransitionError(
                f"Only FINISHED matches can be cancelled, current status: {self.status.value}"
            )
        cleaned_reason = reason.strip()
        if not cleaned_reason:
            raise ValidationError("Cancellation reason is required")
        self.status = MatchStatus.CANCELLED
        self.cancelled_by = admin_id
        self.cancel_reason = cleaned_reason


@dataclass
class Complaint:
    """Domain entity representing a post-match player complaint."""

    id: UUID
    match_id: UUID
    reporter_id: UUID
    accused_id: UUID
    reason: str
    status: ComplaintStatus = ComplaintStatus.SUBMITTED
    moderator_id: UUID | None = None
    decision: ComplaintDecision | None = None
    created_at: datetime = field(default_factory=_utcnow)
    resolved_at: datetime | None = None

    def assign(self, mod_id: UUID) -> None:
        """Assign a SUBMITTED complaint to a moderator for review (ДС-2, UC-13)."""
        if self.status != ComplaintStatus.SUBMITTED:
            raise InvalidStateTransitionError(
                f"Complaint in status {self.status.value} cannot be assigned"
            )
        self.status = ComplaintStatus.IN_REVIEW
        self.moderator_id = mod_id

    def resolve(
        self,
        decision: ComplaintDecision,
        mod_id: UUID,
        resolved_at: datetime | None = None,
    ) -> None:
        """Resolve an IN_REVIEW complaint by its assigned moderator (ДС-2, UC-14)."""
        if self.status != ComplaintStatus.IN_REVIEW:
            raise InvalidStateTransitionError(
                f"Complaint in status {self.status.value} cannot be resolved"
            )
        if self.moderator_id != mod_id:
            raise ForbiddenError("Only the assigned moderator can resolve this complaint")
        self.status = ComplaintStatus.RESOLVED
        self.decision = decision
        self.resolved_at = resolved_at or _utcnow()

    def return_to_queue(self) -> None:
        """Return an IN_REVIEW complaint back to SUBMITTED when moderator role is removed (UC-19)."""
        if self.status != ComplaintStatus.IN_REVIEW:
            raise InvalidStateTransitionError(
                f"Complaint in status {self.status.value} cannot be returned to queue"
            )
        self.status = ComplaintStatus.SUBMITTED
        self.moderator_id = None


@dataclass(frozen=True)
class AuditLog:
    """Append-only domain entity recording administrative actions."""

    id: UUID
    actor_id: UUID
    action: str
    target_id: UUID
    reason: str | None = None
    created_at: datetime = field(default_factory=_utcnow)
