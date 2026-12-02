from collections.abc import Mapping
from datetime import datetime
from typing import Protocol, runtime_checkable
from uuid import UUID

from app.domain.enums import DifficultyLevel, MatchOutcome, MatchStatus
from app.modules.game_engine.dto import MatchStateDTO, PlayerOutcome


@runtime_checkable
class IMatchNotifier(Protocol):
    """Outbound port for delivering match WebSocket events to players (Table 4)."""

    async def send_match_started(self, user_id: UUID, state: MatchStateDTO) -> None:
        """Send match.started event with initial fog-of-war state to a player."""
        ...

    async def send_turn_accepted(self, user_id: UUID, match_id: UUID) -> None:
        """Send turn.accepted acknowledgement to the player who submitted a move."""
        ...

    async def send_turn_state(self, user_id: UUID, state: MatchStateDTO) -> None:
        """Send turn.state with updated positions and visible cells to a player."""
        ...

    async def send_player_disconnected(
        self,
        user_id: UUID,
        match_id: UUID,
        reconnect_deadline_utc: datetime,
    ) -> None:
        """Notify the remaining player about opponent disconnection and pause."""
        ...

    async def send_player_reconnected(self, user_id: UUID, state: MatchStateDTO) -> None:
        """Send player.reconnected to a player (with discovered_cells for returning player)."""
        ...

    async def send_match_finished(
        self,
        user_id: UUID,
        match_id: UUID,
        outcome: PlayerOutcome,
        points_delta: int,
    ) -> None:
        """Send match.finished event with recipient-specific outcome and points_delta."""
        ...

    async def send_error(self, user_id: UUID, code: str, message: str) -> None:
        """Send unified error event to a player."""
        ...


@runtime_checkable
class IMatchLifecycleHandler(Protocol):
    """Outbound port for persisting match lifecycle transitions outside turn ticks."""

    async def on_match_started(
        self,
        match_id: UUID,
        player1_id: UUID,
        player2_id: UUID,
        level: DifficultyLevel,
        seed: int,
    ) -> None:
        """Persist a newly started match record (СД-1, Assumption 5)."""
        ...

    async def on_match_status_changed(self, match_id: UUID, status: MatchStatus) -> None:
        """Persist match status change between RUNNING and PAUSED."""
        ...

    async def on_match_finished(
        self,
        match_id: UUID,
        outcome: MatchOutcome,
        winner_id: UUID | None,
    ) -> Mapping[UUID, int]:
        """Persist final match outcome, award points after turn.state, and return deltas."""
        ...
