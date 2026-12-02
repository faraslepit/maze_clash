from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.enums import Direction, MatchOutcome, MatchStatus


class PlayerOutcome(StrEnum):
    """Per-player match outcome sent in match.finished (Table 4)."""

    WIN = "WIN"
    LOSS = "LOSS"
    DRAW = "DRAW"
    TECH_WIN = "TECH_WIN"
    TECH_LOSS = "TECH_LOSS"
    ABORTED = "ABORTED"


def to_player_outcome(
    outcome: MatchOutcome,
    player_id: UUID,
    winner_id: UUID | None,
) -> PlayerOutcome:
    """Translate domain MatchOutcome and winner_id into a recipient-specific PlayerOutcome."""
    if outcome == MatchOutcome.DRAW:
        return PlayerOutcome.DRAW
    if outcome == MatchOutcome.ABORTED:
        return PlayerOutcome.ABORTED
    if winner_id is None:
        raise ValueError(f"winner_id must be provided for outcome {outcome.value}")
    if outcome == MatchOutcome.WIN:
        return PlayerOutcome.WIN if player_id == winner_id else PlayerOutcome.LOSS
    if outcome == MatchOutcome.TECH_WIN:
        return PlayerOutcome.TECH_WIN if player_id == winner_id else PlayerOutcome.TECH_LOSS
    raise ValueError(f"Unsupported match outcome: {outcome}")


class Position(BaseModel):
    """2D cell coordinate inside the maze grid."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    x: int = Field(ge=0)
    y: int = Field(ge=0)


class CellDTO(BaseModel):
    """Visible or discovered maze cell with wall flags and exit marker (UC-08)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    x: int = Field(ge=0)
    y: int = Field(ge=0)
    wall_up: bool
    wall_down: bool
    wall_left: bool
    wall_right: bool
    is_exit: bool = False


class MoveCommandDTO(BaseModel):
    """Client move command payload (UC-05, Table 4)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    direction: Direction


class MatchStateDTO(BaseModel):
    """Per-player fog-of-war match state sent over WebSocket (Assumption 4)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    match_id: UUID
    position: Position
    opponent_pos: Position | None = None
    visible_cells: list[CellDTO]
    discovered_cells: list[CellDTO] | None = None
    maze_width: int = Field(gt=0)
    maze_height: int = Field(gt=0)
    vision_radius: int = Field(ge=1)
    turn_number: int = Field(ge=0)
    turn_deadline_utc: datetime
    waiting_for_opponent: bool = False
    status: MatchStatus

    @field_validator("turn_deadline_utc")
    @classmethod
    def _ensure_utc_datetime(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("turn_deadline_utc must be timezone-aware UTC datetime")
        return value.astimezone(UTC)


class TurnResult(BaseModel):
    """Internal engine result of resolving a single turn (never sent to clients)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    turn_number: int = Field(ge=1)
    p1_position: Position
    p2_position: Position
    p1_moved: bool
    p2_moved: bool
    p1_skipped: bool
    p2_skipped: bool
    p1_hit_wall: bool
    p2_hit_wall: bool
    p1_consecutive_skips: int = Field(ge=0)
    p2_consecutive_skips: int = Field(ge=0)
    both_consecutive_skips: int = Field(ge=0)
    outcome: MatchOutcome | None = None
    winner_id: UUID | None = None
