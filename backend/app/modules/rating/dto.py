from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.domain.enums import DifficultyLevel, MatchOutcome, MatchStatus


class MatchFinalizationResultDTO(BaseModel):
    """Typed result DTO produced when finalizing a match and awarding points (UC-10)."""

    model_config = ConfigDict(frozen=True)

    match_id: UUID
    status: MatchStatus
    outcome: MatchOutcome | None
    winner_id: UUID | None
    player1_id: UUID
    player2_id: UUID
    p1_points: int
    p2_points: int
    finished_at: datetime | None = None
    already_finalized: bool = False

    def to_points_map(self) -> dict[UUID, int]:
        """Return mapping {player_id: awarded_points} for match.finished WS events."""
        if self.status == MatchStatus.CANCELLED:
            return {self.player1_id: 0, self.player2_id: 0}
        return {self.player1_id: self.p1_points, self.player2_id: self.p2_points}


class LeaderboardEntryDTO(BaseModel):
    """Single row in the unified leaderboard (UC-11)."""

    model_config = ConfigDict(frozen=True)

    rank: int
    user_id: UUID
    username: str
    total_points: int


class LeaderboardPageCacheDTO(BaseModel):
    """User-agnostic cached page slice of the unified leaderboard."""

    model_config = ConfigDict(frozen=True)

    page: int
    page_size: int
    total_items: int
    total_pages: int
    items: list[LeaderboardEntryDTO]


class CurrentUserRankDTO(BaseModel):
    """Authenticated player's standing in the unified leaderboard."""

    model_config = ConfigDict(frozen=True)

    user_id: UUID
    username: str
    total_points: int
    rank: int


class LeaderboardResponseDTO(BaseModel):
    """Full response DTO for GET /api/leaderboard (UC-11, СЦ-08)."""

    model_config = ConfigDict(frozen=True)

    page: int
    page_size: int
    total_items: int
    total_pages: int
    items: list[LeaderboardEntryDTO]
    current_user: CurrentUserRankDTO | None = None


class PersonalMatchOutcome(StrEnum):
    """Per-player match outcome shown in match history (UC-20, Assumption 23)."""

    WIN = "WIN"
    LOSS = "LOSS"
    DRAW = "DRAW"
    TECH_WIN = "TECH_WIN"
    TECH_LOSS = "TECH_LOSS"
    ABORTED = "ABORTED"


class MatchHistoryItemDTO(BaseModel):
    """Single finished or cancelled match item in a player's history (UC-20)."""

    model_config = ConfigDict(frozen=True)

    match_id: UUID
    level: DifficultyLevel
    status: MatchStatus
    is_cancelled: bool
    outcome: PersonalMatchOutcome
    points_delta: int
    cancel_reason: str | None = None
    opponent_id: UUID
    opponent_username: str
    has_complaint: bool = False
    created_at: datetime
    finished_at: datetime | None = None


class MatchHistoryResponseDTO(BaseModel):
    """Paginated response DTO for GET /api/matches/history (UC-20)."""

    model_config = ConfigDict(frozen=True)

    page: int
    page_size: int
    total_items: int
    total_pages: int
    items: list[MatchHistoryItemDTO]
