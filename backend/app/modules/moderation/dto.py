from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.domain.enums import (
    ComplaintDecision,
    ComplaintStatus,
    DifficultyLevel,
    MatchOutcome,
)


class SubmitComplaintDTO(BaseModel):
    """Input DTO for submitting a post-match complaint (UC-12)."""

    model_config = ConfigDict(extra="ignore")

    match_id: UUID
    reason: str


class ResolveComplaintDTO(BaseModel):
    """Input DTO for resolving an IN_REVIEW complaint (UC-14)."""

    model_config = ConfigDict(extra="ignore")

    decision: ComplaintDecision
    resolution_note: str | None = None


class ComplaintDTO(BaseModel):
    """Public complaint representation returned after submit/claim/resolve."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    match_id: UUID
    reporter_id: UUID
    accused_id: UUID
    moderator_id: UUID | None
    reason: str
    status: ComplaintStatus
    decision: ComplaintDecision | None
    created_at: datetime
    resolved_at: datetime | None


class ModerationComplaintItemDTO(BaseModel):
    """Complaint card item shown on the moderation queue screen (UC-13, UC-14)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    match_id: UUID
    reporter_id: UUID
    reporter_username: str
    accused_id: UUID
    accused_username: str
    moderator_id: UUID | None
    reason: str
    status: ComplaintStatus
    decision: ComplaintDecision | None
    match_level: DifficultyLevel | None
    match_outcome: MatchOutcome | None
    can_claim: bool
    created_at: datetime
    resolved_at: datetime | None


class ModerationQueueDTO(BaseModel):
    """Moderation dashboard payload separating SUBMITTED queue and moderator's IN_REVIEW."""

    model_config = ConfigDict(frozen=True)

    submitted: list[ModerationComplaintItemDTO]
    in_review: list[ModerationComplaintItemDTO]
