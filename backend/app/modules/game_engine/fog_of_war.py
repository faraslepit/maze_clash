from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from app.domain.enums import MatchStatus
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import CellDTO, MatchStateDTO, Position
from app.modules.game_engine.maze import MazeGrid


@dataclass(slots=True)
class PlayerMatchState:
    """Mutable per-player state inside an active in-memory match session."""

    user_id: UUID
    position: Position
    discovered_cells: set[Position] = field(default_factory=set)
    connected: bool = True
    disconnected_at: datetime | None = None

    def add_discovered(self, cells: Iterable[Position]) -> None:
        """Merge newly visible positions into this player's explored memory."""
        self.discovered_cells.update(cells)


@dataclass(frozen=True, slots=True)
class MatchMeta:
    """Match metadata passed into FogOfWarService without coupling to session state."""

    match_id: UUID
    turn_number: int
    turn_deadline_utc: datetime
    status: MatchStatus
    waiting_for_opponent: bool = False


class FogOfWarService:
    """Computes Chebyshev O(R^2) visibility windows and per-player MatchStateDTOs (UC-08)."""

    def __init__(self, vision_radius: int = 2) -> None:
        if vision_radius < 1:
            raise ValueError(f"vision_radius must be >= 1, got {vision_radius}")
        self._vision_radius = vision_radius

    def visible_positions(
        self,
        center: Position,
        maze: MazeGrid,
        radius: int | None = None,
    ) -> list[Position]:
        """Return positions within Chebyshev distance <= radius clipped by maze bounds."""
        effective_radius = self._vision_radius if radius is None else radius
        if effective_radius < 1:
            raise ValueError(f"radius must be >= 1, got {effective_radius}")

        x_min = max(0, center.x - effective_radius)
        x_max = min(maze.width - 1, center.x + effective_radius)
        y_min = max(0, center.y - effective_radius)
        y_max = min(maze.height - 1, center.y + effective_radius)

        return [
            Position(x=x, y=y)
            for y in range(y_min, y_max + 1)
            for x in range(x_min, x_max + 1)
        ]

    def reveal(
        self,
        player_state: PlayerMatchState,
        maze: MazeGrid,
        radius: int | None = None,
    ) -> list[Position]:
        """Add currently visible positions to player_state.discovered_cells in O(R^2)."""
        visible = self.visible_positions(
            center=player_state.position,
            maze=maze,
            radius=radius,
        )
        player_state.add_discovered(visible)
        return visible

    def build_state(
        self,
        viewer: PlayerMatchState,
        opponent: PlayerMatchState,
        maze: MazeGrid,
        config: MatchConfig,
        match_meta: MatchMeta,
        include_discovered: bool = False,
    ) -> MatchStateDTO:
        """Build an isolated MatchStateDTO for viewer without leaking hidden map or opponent."""
        radius = config.vision_radius
        vis_positions = self.visible_positions(
            center=viewer.position,
            maze=maze,
            radius=radius,
        )
        visible_cells: list[CellDTO] = [maze.to_cell_dto(pos) for pos in vis_positions]

        is_opponent_visible = (
            abs(opponent.position.x - viewer.position.x) <= radius
            and abs(opponent.position.y - viewer.position.y) <= radius
        )
        opponent_pos = opponent.position if is_opponent_visible else None

        discovered_cells: list[CellDTO] | None = None
        if include_discovered:
            ordered_discovered = sorted(
                viewer.discovered_cells,
                key=lambda pos: (pos.y, pos.x),
            )
            discovered_cells = [maze.to_cell_dto(pos) for pos in ordered_discovered]

        return MatchStateDTO(
            match_id=match_meta.match_id,
            position=viewer.position,
            opponent_pos=opponent_pos,
            visible_cells=visible_cells,
            discovered_cells=discovered_cells,
            maze_width=maze.width,
            maze_height=maze.height,
            vision_radius=radius,
            turn_number=match_meta.turn_number,
            turn_deadline_utc=match_meta.turn_deadline_utc,
            waiting_for_opponent=match_meta.waiting_for_opponent,
            status=match_meta.status,
        )
