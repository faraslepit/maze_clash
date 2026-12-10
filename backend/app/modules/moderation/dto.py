from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.domain.enums import (
    ComplaintDecision,
    ComplaintStatus,
    DifficultyLevel,
    MatchOutcome,
    MatchStatus,
    UserRole,
    UserStatus,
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


class SetUserBlockDTO(BaseModel):
    """Input DTO for blocking or unblocking a user account (UC-16)."""

    model_config = ConfigDict(extra="ignore")

    blocked: bool
    reason: str | None = None


class SetModeratorDTO(BaseModel):
    """Input DTO for granting or revoking MODERATOR role (UC-19)."""

    model_config = ConfigDict(extra="ignore")

    is_moderator: bool


class CancelMatchDTO(BaseModel):
    """Input DTO for cancelling a finished match result (UC-18)."""

    model_config = ConfigDict(extra="ignore")

    reason: str


class AdminUserItemDTO(BaseModel):
    """Admin user list item strictly excluding password_hash (UC-15)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    username: str
    role: UserRole
    status: UserStatus
    total_points: int
    created_at: datetime


class AdminUsersResponseDTO(BaseModel):
    """Paginated response DTO for GET /api/admin/users."""

    model_config = ConfigDict(frozen=True)

    page: int
    page_size: int
    total_items: int
    total_pages: int
    items: list[AdminUserItemDTO]


class AdminMatchItemDTO(BaseModel):
    """Admin match item strictly excluding seed, positions, and moves (UC-17)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    player1_id: UUID
    player1_username: str
    player2_id: UUID
    player2_username: str
    level: DifficultyLevel
    status: MatchStatus
    outcome: MatchOutcome | None
    winner_id: UUID | None
    p1_points: int
    p2_points: int
    cancelled_by: UUID | None
    cancel_reason: str | None
    created_at: datetime
    finished_at: datetime | None


class AdminMatchesResponseDTO(BaseModel):
    """Paginated response DTO for GET /api/admin/matches."""

    model_config = ConfigDict(frozen=True)

    page: int
    page_size: int
    total_items: int
    total_pages: int
    items: list[AdminMatchItemDTO]
