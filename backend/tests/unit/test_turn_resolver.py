import ast
import random
from pathlib import Path
from uuid import uuid4

from app.domain.enums import DifficultyLevel, Direction, MatchOutcome
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import Position
from app.modules.game_engine.fog_of_war import PlayerMatchState
from app.modules.game_engine.maze import MazeGenerator, MazeGrid
from app.modules.game_engine.turn_resolver import SkipCounters, TurnResolver


def _open_cross_maze() -> MazeGrid:
    """Build a 5x5 maze with an open cross around (2, 2) and closed wall at (1, 1)-(2, 1)."""
    passages = [
        (Position(x=2, y=2), Position(x=2, y=1)),
        (Position(x=2, y=2), Position(x=2, y=3)),
        (Position(x=2, y=2), Position(x=1, y=2)),
        (Position(x=2, y=2), Position(x=3, y=2)),
        (Position(x=3, y=2), Position(x=4, y=2)),
        (Position(x=0, y=0), Position(x=1, y=0)),
        (Position(x=4, y=2), Position(x=4, y=3)),
        (Position(x=4, y=3), Position(x=4, y=4)),
    ]
    return MazeGrid.from_passages(
        width=5,
        height=5,
        start_pos=Position(x=0, y=0),
        exit_pos=Position(x=4, y=4),
        passages=passages,
    )


def test_turn_resolver_has_no_forbidden_imports() -> None:
    forbidden = {"fastapi", "sqlalchemy", "redis", "datetime", "random", "time"}
    resolver_file = (
        Path(__file__).resolve().parents[2] / "app" / "modules" / "game_engine" / "turn_resolver.py"
    )
    tree = ast.parse(resolver_file.read_text(encoding="utf-8"), filename=str(resolver_file))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in forbidden


def test_movement_in_all_four_directions() -> None:
    maze = _open_cross_maze()
    resolver = TurnResolver()
    p1 = PlayerMatchState(user_id=uuid4(), position=Position(x=2, y=2))
    p2 = PlayerMatchState(user_id=uuid4(), position=Position(x=0, y=0))

    expected_targets = {
        Direction.UP: Position(x=2, y=1),
        Direction.DOWN: Position(x=2, y=3),
        Direction.LEFT: Position(x=1, y=2),
        Direction.RIGHT: Position(x=3, y=2),
    }
    for direction, target in expected_targets.items():
        res = resolver.apply_moves(
            maze,
            p1,
            p2,
            moves={p1.user_id: direction, p2.user_id: None},
            skip_counters=SkipCounters(),
        )
        assert res.p1_position == target
        assert res.p1_moved is True
        assert res.p1_skipped is False
        assert res.p1_hit_wall is False
        assert res.outcome is None


def test_wall_and_boundary_hits_keep_position_and_reset_skips() -> None:
    maze = _open_cross_maze()
    resolver = TurnResolver()
    # (1, 0) has wall DOWN to (1, 1) and boundary UP at y=0
    p1 = PlayerMatchState(user_id=uuid4(), position=Position(x=1, y=0))
    # (0, 0) has boundary LEFT at x=0 and wall DOWN to (0, 1)
    p2 = PlayerMatchState(user_id=uuid4(), position=Position(x=0, y=0))

    res = resolver.apply_moves(
        maze,
        p1,
        p2,
        moves={p1.user_id: Direction.DOWN, p2.user_id: Direction.LEFT},
        skip_counters={p1.user_id: 4, p2.user_id: 7},
    )

    assert res.p1_position == Position(x=1, y=0)
    assert res.p1_moved is False
    assert res.p1_skipped is False
    assert res.p1_hit_wall is True
    assert res.p1_consecutive_skips == 0

    assert res.p2_position == Position(x=0, y=0)
    assert res.p2_moved is False
    assert res.p2_skipped is False
    assert res.p2_hit_wall is True
    assert res.p2_consecutive_skips == 0
    assert res.both_consecutive_skips == 0


def test_players_do_not_block_same_cell_or_head_on_swap() -> None:
    maze = _open_cross_maze()
    resolver = TurnResolver()

    # Both move into (2, 2) simultaneously
    p1 = PlayerMatchState(user_id=uuid4(), position=Position(x=1, y=2))
    p2 = PlayerMatchState(user_id=uuid4(), position=Position(x=3, y=2))
    same_cell = resolver.apply_moves(
        maze,
        p1,
        p2,
        moves={p1.user_id: Direction.RIGHT, p2.user_id: Direction.LEFT},
        skip_counters=None,
    )
    assert same_cell.p1_position == Position(x=2, y=2)
    assert same_cell.p2_position == Position(x=2, y=2)
    assert same_cell.p1_moved is True
    assert same_cell.p2_moved is True

    # Head-on swap between (2, 2) and (3, 2)
    p1_swap = PlayerMatchState(user_id=p1.user_id, position=Position(x=2, y=2))
    p2_swap = PlayerMatchState(user_id=p2.user_id, position=Position(x=3, y=2))
    swapped = resolver.apply_moves(
        maze,
        p1_swap,
        p2_swap,
        moves={p1.user_id: Direction.RIGHT, p2.user_id: Direction.LEFT},
        skip_counters=None,
    )
    assert swapped.p1_position == Position(x=3, y=2)
    assert swapped.p2_position == Position(x=2, y=2)


def test_win_for_either_player_and_draw_on_simultaneous_exit() -> None:
    maze = _open_cross_maze()  # exit_pos is (4, 4), reachable from (4, 3) DOWN
    resolver = TurnResolver()

    p1 = PlayerMatchState(user_id=uuid4(), position=Position(x=4, y=3))
    p2 = PlayerMatchState(user_id=uuid4(), position=Position(x=2, y=2))

    win_p1 = resolver.apply_moves(
        maze,
        p1,
        p2,
        moves={p1.user_id: Direction.DOWN, p2.user_id: Direction.LEFT},
        skip_counters=None,
    )
    assert win_p1.outcome == MatchOutcome.WIN
    assert win_p1.winner_id == p1.user_id
    assert win_p1.p1_position == maze.exit_pos

    win_p2 = resolver.apply_moves(
        maze,
        p2,
        p1,
        moves={p2.user_id: Direction.LEFT, p1.user_id: Direction.DOWN},
        skip_counters=None,
    )
    assert win_p2.outcome == MatchOutcome.WIN
    assert win_p2.winner_id == p1.user_id
    assert win_p2.p2_position == maze.exit_pos

    p2_near_exit = PlayerMatchState(user_id=uuid4(), position=Position(x=4, y=3))
    draw = resolver.apply_moves(
        maze,
        p1,
        p2_near_exit,
        moves={p1.user_id: Direction.DOWN, p2_near_exit.user_id: Direction.DOWN},
        skip_counters=None,
    )
    assert draw.outcome == MatchOutcome.DRAW
    assert draw.winner_id is None
    assert draw.p1_position == maze.exit_pos
    assert draw.p2_position == maze.exit_pos


def test_skips_aborted_threshold_and_win_priority_over_aborted() -> None:
    maze = _open_cross_maze()
    cfg = MatchConfig(max_consecutive_skips=3)
    resolver = TurnResolver(cfg)

    p1 = PlayerMatchState(user_id=uuid4(), position=Position(x=2, y=2))
    p2 = PlayerMatchState(user_id=uuid4(), position=Position(x=0, y=0))

    # One skips (reaches 3), the other makes a real move -> NOT aborted
    res_no_abort = resolver.apply_moves(
        maze,
        p1,
        p2,
        moves={p1.user_id: Direction.RIGHT, p2.user_id: None},
        skip_counters=SkipCounters(p1_skips=2, p2_skips=2),
        turn_number=3,
    )
    assert res_no_abort.p1_consecutive_skips == 0
    assert res_no_abort.p2_consecutive_skips == 3
    assert res_no_abort.both_consecutive_skips == 0
    assert res_no_abort.outcome is None

    # One hits a wall (counts as real move, resets skips) while other reaches 3 -> NOT aborted
    p1_wall = PlayerMatchState(user_id=p1.user_id, position=Position(x=1, y=0))
    res_wall_no_abort = resolver.apply_moves(
        maze,
        p1_wall,
        p2,
        moves={p1_wall.user_id: Direction.DOWN, p2.user_id: None},
        skip_counters=SkipCounters(p1_skips=2, p2_skips=2),
        turn_number=3,
    )
    assert res_wall_no_abort.p1_hit_wall is True
    assert res_wall_no_abort.p1_consecutive_skips == 0
    assert res_wall_no_abort.p2_consecutive_skips == 3
    assert res_wall_no_abort.outcome is None

    # Both skip to reach max_consecutive_skips=3 -> ABORTED
    res_aborted = resolver.apply_moves(
        maze,
        p1,
        p2,
        moves={p1.user_id: None, p2.user_id: None},
        skip_counters=SkipCounters(p1_skips=2, p2_skips=2),
        turn_number=3,
    )
    assert res_aborted.p1_consecutive_skips == 3
    assert res_aborted.p2_consecutive_skips == 3
    assert res_aborted.both_consecutive_skips == 3
    assert res_aborted.outcome == MatchOutcome.ABORTED
    assert res_aborted.winner_id is None

    # Priority check: if exit is already reached on a turn that would also meet skip threshold,
    # WIN/DRAW takes precedence over ABORTED
    p1_at_exit = PlayerMatchState(user_id=uuid4(), position=maze.exit_pos)
    res_priority = resolver.apply_moves(
        maze,
        p1_at_exit,
        p2,
        moves={},
        skip_counters=SkipCounters(p1_skips=5, p2_skips=5),
        turn_number=6,
    )
    assert res_priority.outcome == MatchOutcome.WIN
    assert res_priority.winner_id == p1_at_exit.user_id


def test_dict_order_invariance_and_input_non_mutation() -> None:
    maze = _open_cross_maze()
    resolver = TurnResolver(MatchConfig(max_consecutive_skips=5))
    p1_id = uuid4()
    p2_id = uuid4()

    p1 = PlayerMatchState(
        user_id=p1_id,
        position=Position(x=2, y=2),
        discovered_cells={Position(x=2, y=2)},
    )
    p2 = PlayerMatchState(
        user_id=p2_id,
        position=Position(x=4, y=3),
        discovered_cells={Position(x=4, y=3)},
    )

    moves_a = {p1_id: Direction.LEFT, p2_id: Direction.DOWN}
    moves_b = {p2_id: Direction.DOWN, p1_id: Direction.LEFT}
    skips_a = {p1_id: 2, p2_id: 1}
    skips_b = {p2_id: 1, p1_id: 2}

    res_a = resolver.apply_moves(maze, p1, p2, moves_a, skips_a, turn_number=4)
    res_b = resolver.apply_moves(maze, p1, p2, moves_b, skips_b, turn_number=4)

    assert res_a == res_b

    # Verify inputs were never mutated
    assert p1.position == Position(x=2, y=2)
    assert p2.position == Position(x=4, y=3)
    assert p1.discovered_cells == {Position(x=2, y=2)}
    assert p2.discovered_cells == {Position(x=4, y=3)}
    assert moves_a == {p1_id: Direction.LEFT, p2_id: Direction.DOWN}
    assert skips_a == {p1_id: 2, p2_id: 1}


def test_property_random_sequences_across_200_seeds() -> None:
    cfg = MatchConfig(max_consecutive_skips=10)
    gen = MazeGenerator(cfg)
    resolver = TurnResolver(cfg)
    actions: tuple[Direction | None, ...] = (
        Direction.UP,
        Direction.DOWN,
        Direction.LEFT,
        Direction.RIGHT,
        None,
    )

    for seed in range(200):
        maze = gen.generate(DifficultyLevel.EASY, seed=seed, config=cfg)
        rng = random.Random(seed + 10_000)

        p1 = PlayerMatchState(user_id=uuid4(), position=maze.start_pos)
        p2 = PlayerMatchState(user_id=uuid4(), position=maze.start_pos)
        skips = SkipCounters(0, 0)

        for turn in range(1, 31):
            m1 = rng.choice(actions)
            m2 = rng.choice(actions)

            prev_p1 = p1.position
            prev_p2 = p2.position

            result = resolver.apply_moves(
                maze,
                p1,
                p2,
                moves={p1.user_id: m1, p2.user_id: m2},
                skip_counters=skips,
                turn_number=turn,
            )

            assert maze.in_bounds(result.p1_position)
            assert maze.in_bounds(result.p2_position)

            assert result.p1_position == prev_p1 or result.p1_position in maze.neighbors(prev_p1)
            assert result.p2_position == prev_p2 or result.p2_position in maze.neighbors(prev_p2)

            if m1 is None:
                assert result.p1_skipped is True
                assert result.p1_moved is False
                assert result.p1_hit_wall is False
                assert result.p1_position == prev_p1
            elif result.p1_position == prev_p1:
                assert result.p1_hit_wall is True
                assert result.p1_moved is False
                assert result.p1_consecutive_skips == 0
            else:
                assert result.p1_moved is True
                assert result.p1_hit_wall is False
                assert result.p1_consecutive_skips == 0

            if m2 is None:
                assert result.p2_skipped is True
                assert result.p2_moved is False
                assert result.p2_hit_wall is False
                assert result.p2_position == prev_p2
            elif result.p2_position == prev_p2:
                assert result.p2_hit_wall is True
                assert result.p2_moved is False
                assert result.p2_consecutive_skips == 0
            else:
                assert result.p2_moved is True
                assert result.p2_hit_wall is False
                assert result.p2_consecutive_skips == 0

            p1.position = result.p1_position
            p2.position = result.p2_position
            skips = SkipCounters(
                p1_skips=result.p1_consecutive_skips,
                p2_skips=result.p2_consecutive_skips,
            )

            if result.outcome is not None:
                break
