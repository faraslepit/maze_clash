from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.domain.enums import MatchOutcome, MatchStatus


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
