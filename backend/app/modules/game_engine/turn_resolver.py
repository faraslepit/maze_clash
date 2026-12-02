from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

from app.domain.enums import Direction, MatchOutcome
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import Position, TurnResult
from app.modules.game_engine.fog_of_war import PlayerMatchState
from app.modules.game_engine.maze import MazeGrid

_DIRECTION_DELTAS: dict[Direction, tuple[int, int]] = {
    Direction.UP: (0, -1),
    Direction.DOWN: (0, 1),
    Direction.LEFT: (-1, 0),
    Direction.RIGHT: (1, 0),
}


@dataclass(frozen=True, slots=True)
class SkipCounters:
    """Immutable per-player consecutive skip counts prior to resolving a turn."""

    p1_skips: int = 0
    p2_skips: int = 0

    def __post_init__(self) -> None:
        if self.p1_skips < 0 or self.p2_skips < 0:
            raise ValueError("Skip counters must be non-negative")


@dataclass(frozen=True, slots=True)
class _SingleMoveOutcome:
    position: Position
    moved: bool
    skipped: bool
    hit_wall: bool
    consecutive_skips: int


class TurnResolver:
    """Pure, deterministic simultaneous turn resolver (UC-06, UC-07, АД-2, АД-4)."""

    def __init__(self, config: MatchConfig | None = None) -> None:
        self._config = config or MatchConfig()

    def move_if_valid(
        self,
        maze: MazeGrid,
        pos: Position,
        direction: Direction,
    ) -> Position:
        """Return target Position if step is passable, otherwise keep pos unchanged (Д-03)."""
        if not maze.can_move(pos, direction):
            return pos
        dx, dy = _DIRECTION_DELTAS[direction]
        return Position(x=pos.x + dx, y=pos.y + dy)

    def apply_moves(
        self,
        maze: MazeGrid,
        p1_state: PlayerMatchState,
        p2_state: PlayerMatchState,
        moves: Mapping[UUID, Direction | None],
        skip_counters: SkipCounters | Mapping[UUID, int] | None = None,
        *,
        turn_number: int = 1,
        config: MatchConfig | None = None,
    ) -> TurnResult:
        """Resolve both players' moves simultaneously without mutating input states."""
        if p1_state.user_id == p2_state.user_id:
            raise ValueError("Players in a match must have distinct user_ids")
        if turn_number < 1:
            raise ValueError(f"turn_number must be >= 1, got {turn_number}")

        known_ids = {p1_state.user_id, p2_state.user_id}
        unexpected_move_ids = set(moves.keys()) - known_ids
        if unexpected_move_ids:
            raise ValueError(f"Unknown user_id(s) in moves: {unexpected_move_ids}")

        p1_prev_skips, p2_prev_skips = self._extract_skip_counters(
            p1_id=p1_state.user_id,
            p2_id=p2_state.user_id,
            skip_counters=skip_counters,
        )

        p1_move = moves.get(p1_state.user_id)
        p2_move = moves.get(p2_state.user_id)

        p1_res = self._resolve_single_move(maze, p1_state.position, p1_move, p1_prev_skips)
        p2_res = self._resolve_single_move(maze, p2_state.position, p2_move, p2_prev_skips)

        both_consecutive_skips = min(p1_res.consecutive_skips, p2_res.consecutive_skips)
        effective_cfg = config or self._config

        outcome, winner_id = self._check_outcomes(
            p1_id=p1_state.user_id,
            p2_id=p2_state.user_id,
            p1_pos=p1_res.position,
            p2_pos=p2_res.position,
            p1_skips=p1_res.consecutive_skips,
            p2_skips=p2_res.consecutive_skips,
            exit_pos=maze.exit_pos,
            max_consecutive_skips=effective_cfg.max_consecutive_skips,
        )

        return TurnResult(
            turn_number=turn_number,
            p1_position=p1_res.position,
            p2_position=p2_res.position,
            p1_moved=p1_res.moved,
            p2_moved=p2_res.moved,
            p1_skipped=p1_res.skipped,
            p2_skipped=p2_res.skipped,
            p1_hit_wall=p1_res.hit_wall,
            p2_hit_wall=p2_res.hit_wall,
            p1_consecutive_skips=p1_res.consecutive_skips,
            p2_consecutive_skips=p2_res.consecutive_skips,
            both_consecutive_skips=both_consecutive_skips,
            outcome=outcome,
            winner_id=winner_id,
        )

    def _extract_skip_counters(
        self,
        p1_id: UUID,
        p2_id: UUID,
        skip_counters: SkipCounters | Mapping[UUID, int] | None,
    ) -> tuple[int, int]:
        if skip_counters is None:
            return 0, 0
        if isinstance(skip_counters, SkipCounters):
            return skip_counters.p1_skips, skip_counters.p2_skips

        unexpected_keys = set(skip_counters.keys()) - {p1_id, p2_id}
        if unexpected_keys:
            raise ValueError(f"Unknown user_id(s) in skip_counters: {unexpected_keys}")
        p1_skips = skip_counters.get(p1_id, 0)
        p2_skips = skip_counters.get(p2_id, 0)
        if p1_skips < 0 or p2_skips < 0:
            raise ValueError("Skip counters must be non-negative")
        return p1_skips, p2_skips

    def _resolve_single_move(
        self,
        maze: MazeGrid,
        current_pos: Position,
        move: Direction | None,
        prev_skips: int,
    ) -> _SingleMoveOutcome:
        if move is None:
            return _SingleMoveOutcome(
                position=current_pos,
                moved=False,
                skipped=True,
                hit_wall=False,
                consecutive_skips=prev_skips + 1,
            )

        if not isinstance(move, Direction):
            raise TypeError(f"Invalid move direction: {move!r}")

        new_pos = self.move_if_valid(maze, current_pos, move)
        moved = new_pos != current_pos
        return _SingleMoveOutcome(
            position=new_pos,
            moved=moved,
            skipped=False,
            hit_wall=not moved,
            consecutive_skips=0,
        )

    def _check_outcomes(
        self,
        *,
        p1_id: UUID,
        p2_id: UUID,
        p1_pos: Position,
        p2_pos: Position,
        p1_skips: int,
        p2_skips: int,
        exit_pos: Position,
        max_consecutive_skips: int,
    ) -> tuple[MatchOutcome | None, UUID | None]:
        p1_at_exit = p1_pos == exit_pos
        p2_at_exit = p2_pos == exit_pos

        if p1_at_exit and p2_at_exit:
            return MatchOutcome.DRAW, None
        if p1_at_exit:
            return MatchOutcome.WIN, p1_id
        if p2_at_exit:
            return MatchOutcome.WIN, p2_id

        if p1_skips >= max_consecutive_skips and p2_skips >= max_consecutive_skips:
            return MatchOutcome.ABORTED, None

        return None, None
