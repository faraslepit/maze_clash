import ast
import math
import random
import time
from collections import deque
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from app.domain.enums import DifficultyLevel, Direction
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import CellDTO, Position
from app.modules.game_engine.maze import (
    MIN_EXIT_MANHATTAN_RATIO,
    MazeGenerator,
    MazeGrid,
)

_DIRECTION_DELTAS: dict[Direction, tuple[int, int]] = {
    Direction.UP: (0, -1),
    Direction.DOWN: (0, 1),
    Direction.LEFT: (-1, 0),
    Direction.RIGHT: (1, 0),
}

_OPPOSITE_DIRECTION: dict[Direction, Direction] = {
    Direction.UP: Direction.DOWN,
    Direction.DOWN: Direction.UP,
    Direction.LEFT: Direction.RIGHT,
    Direction.RIGHT: Direction.LEFT,
}


def _independent_bfs_reachable_and_dist(grid: MazeGrid) -> tuple[set[tuple[int, int]], int | None]:
    """Independent BFS over MazeGrid using only public can_move() API."""
    start = (grid.start_pos.x, grid.start_pos.y)
    exit_xy = (grid.exit_pos.x, grid.exit_pos.y)
    dist: dict[tuple[int, int], int] = {start: 0}
    queue: deque[tuple[int, int]] = deque([start])

    while queue:
        cx, cy = queue.popleft()
        cur_pos = Position(x=cx, y=cy)
        for direction, (dx, dy) in _DIRECTION_DELTAS.items():
            if grid.can_move(cur_pos, direction):
                nxt = (cx + dx, cy + dy)
                if nxt not in dist:
                    dist[nxt] = dist[(cx, cy)] + 1
                    queue.append(nxt)

    return set(dist.keys()), dist.get(exit_xy)


def _independent_edge_disjoint_max_flow(grid: MazeGrid) -> int:
    """Independent Edmonds-Karp unit-capacity max-flow using only MazeGrid.can_move()."""
    start = (grid.start_pos.x, grid.start_pos.y)
    target = (grid.exit_pos.x, grid.exit_pos.y)

    adj: dict[tuple[int, int], list[tuple[int, int]]] = {}
    residual: dict[tuple[tuple[int, int], tuple[int, int]], int] = {}

    for y in range(grid.height):
        for x in range(grid.width):
            u = (x, y)
            pos = Position(x=x, y=y)
            neighbors: list[tuple[int, int]] = []
            for direction, (dx, dy) in _DIRECTION_DELTAS.items():
                if grid.can_move(pos, direction):
                    v = (x + dx, y + dy)
                    neighbors.append(v)
                    residual[(u, v)] = 1
            adj[u] = neighbors

    total_flow = 0
    while True:
        parent: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
        queue: deque[tuple[int, int]] = deque([start])
        found = False

        while queue and not found:
            u = queue.popleft()
            for v in adj[u]:
                if v not in parent and residual.get((u, v), 0) > 0:
                    parent[v] = u
                    if v == target:
                        found = True
                        break
                    queue.append(v)

        if not found:
            break

        cur = target
        while cur != start:
            prev = parent[cur]
            assert prev is not None
            residual[(prev, cur)] -= 1
            residual[(cur, prev)] += 1
            cur = prev

        total_flow += 1
        if total_flow >= 2:
            # We only need to distinguish < 2 vs >= 2, though counting up to 2+ is exact
            break

    return total_flow


def _wall_signature(grid: MazeGrid) -> tuple[object, ...]:
    cells = []
    for y in range(grid.height):
        for x in range(grid.width):
            pos = Position(x=x, y=y)
            cells.append(grid.cell_walls(pos))
    return (
        grid.width,
        grid.height,
        (grid.start_pos.x, grid.start_pos.y),
        (grid.exit_pos.x, grid.exit_pos.y),
        tuple(cells),
    )


def test_maze_module_has_no_framework_or_db_imports() -> None:
    forbidden = {"fastapi", "sqlalchemy", "redis"}
    maze_file = Path(__file__).resolve().parents[2] / "app" / "modules" / "game_engine" / "maze.py"
    tree = ast.parse(maze_file.read_text(encoding="utf-8"), filename=str(maze_file))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in forbidden


def test_determinism_by_seed_and_no_global_random_usage() -> None:
    cfg = MatchConfig()
    gen = MazeGenerator(cfg)

    for level in DifficultyLevel:
        random.seed(11111)
        state_before = random.getstate()
        g1 = gen.generate(level=level, seed=42, config=cfg)
        state_after = random.getstate()
        assert state_before == state_after

        random.seed(99999)
        g2 = gen.generate(level=level, seed=42, config=cfg)

        assert g1 == g2
        assert _wall_signature(g1) == _wall_signature(g2)
        assert g1.start_pos == g2.start_pos
        assert g1.exit_pos == g2.exit_pos
        assert g1.shortest_path_length == g2.shortest_path_length

        signatures = {_wall_signature(gen.generate(level, seed, cfg)) for seed in range(30)}
        assert len(signatures) >= 28


def test_sizes_taken_from_match_config_standard_and_custom() -> None:
    default_cfg = MatchConfig()
    gen = MazeGenerator()

    expected_defaults = {
        DifficultyLevel.EASY: (12, 12),
        DifficultyLevel.MEDIUM: (16, 16),
        DifficultyLevel.HARD: (20, 20),
    }
    for level, (ew, eh) in expected_defaults.items():
        grid = gen.generate(level=level, seed=7, config=default_cfg)
        assert (grid.width, grid.height) == (ew, eh)

    custom_cfg = MatchConfig(
        sizes_by_level={
            DifficultyLevel.EASY: (6, 8),
            DifficultyLevel.MEDIUM: (10, 14),
            DifficultyLevel.HARD: (22, 18),
        }
    )
    for level, (ew, eh) in custom_cfg.sizes_by_level.items():
        grid = gen.generate(level=level, seed=7, config=custom_cfg)
        assert (grid.width, grid.height) == (ew, eh)

    invalid_cfg = MatchConfig(
        sizes_by_level={
            DifficultyLevel.EASY: (1, 12),
            DifficultyLevel.MEDIUM: (16, 16),
            DifficultyLevel.HARD: (20, 20),
        }
    )
    with pytest.raises(ValueError):
        gen.generate(DifficultyLevel.EASY, seed=1, config=invalid_cfg)


@pytest.mark.parametrize("level", list(DifficultyLevel))
def test_connectivity_and_multiple_routes_for_200_seeds_per_level(level: DifficultyLevel) -> None:
    cfg = MatchConfig()
    gen = MazeGenerator(cfg)
    expected_w, expected_h = cfg.size_for(level)
    expected_cells = expected_w * expected_h
    min_manhattan = math.ceil(MIN_EXIT_MANHATTAN_RATIO * ((expected_w - 1) + (expected_h - 1)))
    corners = {
        Position(x=0, y=0),
        Position(x=expected_w - 1, y=0),
        Position(x=0, y=expected_h - 1),
        Position(x=expected_w - 1, y=expected_h - 1),
    }

    for seed in range(200):
        grid = gen.generate(level=level, seed=seed, config=cfg)

        assert grid.start_pos in corners
        assert grid.exit_pos != grid.start_pos
        assert grid.in_bounds(grid.start_pos)
        assert grid.in_bounds(grid.exit_pos)

        manhattan = abs(grid.exit_pos.x - grid.start_pos.x) + abs(
            grid.exit_pos.y - grid.start_pos.y
        )
        assert manhattan >= min_manhattan

        assert gen.ensure_connectivity(grid) is True
        reachable, shortest_dist = _independent_bfs_reachable_and_dist(grid)
        assert len(reachable) == expected_cells
        assert shortest_dist is not None
        assert shortest_dist == grid.shortest_path_length
        assert shortest_dist >= 1

        assert gen.has_multiple_routes(grid) is True
        assert _independent_edge_disjoint_max_flow(grid) >= 2


def test_negative_tree_maze_with_bridge_is_detected_and_repaired() -> None:
    # Build a 6x6 snake spanning tree (every edge on start->exit is a bridge)
    width, height = 6, 6
    start_pos = Position(x=0, y=0)
    exit_pos = Position(x=0, y=5)

    order: list[Position] = []
    for y in range(height):
        xs = range(width) if y % 2 == 0 else range(width - 1, -1, -1)
        for x in xs:
            order.append(Position(x=x, y=y))

    passages = [(order[i], order[i + 1]) for i in range(len(order) - 1)]
    tree_grid = MazeGrid.from_passages(
        width=width,
        height=height,
        start_pos=start_pos,
        exit_pos=exit_pos,
        passages=passages,
    )

    gen = MazeGenerator()
    assert gen.ensure_connectivity(tree_grid) is True
    assert gen.has_multiple_routes(tree_grid) is False
    assert _independent_edge_disjoint_max_flow(tree_grid) == 1

    repaired_grid = gen.ensure_multiple_routes(tree_grid, rng=random.Random(123))

    # Original MazeGrid remains unchanged and still has only 1 route
    assert gen.has_multiple_routes(tree_grid) is False
    assert gen.ensure_connectivity(repaired_grid) is True
    assert gen.has_multiple_routes(repaired_grid) is True
    assert _independent_edge_disjoint_max_flow(repaired_grid) >= 2


def test_deterministic_fallback_guarantees_two_routes_when_repair_limit_hit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.modules.game_engine.maze as maze_mod

    # Force immediate fallback after 1 attempt on a 6x6 snake tree
    monkeypatch.setattr(maze_mod, "MAX_ROUTE_REPAIR_ATTEMPTS_MULTIPLIER", 0)

    width, height = 6, 6
    order: list[Position] = []
    for y in range(height):
        xs = range(width) if y % 2 == 0 else range(width - 1, -1, -1)
        for x in xs:
            order.append(Position(x=x, y=y))
    passages = [(order[i], order[i + 1]) for i in range(len(order) - 1)]

    # Test all relative alignments: distinct x&y, same column, same row
    for start_pos, exit_pos in (
        (Position(x=0, y=0), Position(x=5, y=5)),
        (Position(x=0, y=0), Position(x=0, y=5)),
        (Position(x=0, y=0), Position(x=5, y=0)),
    ):
        tree_grid = MazeGrid.from_passages(
            width=width,
            height=height,
            start_pos=start_pos,
            exit_pos=exit_pos,
            passages=passages,
        )
        gen = MazeGenerator()
        assert gen.has_multiple_routes(tree_grid) is False

        fixed = gen.ensure_multiple_routes(tree_grid, rng=random.Random(99))
        assert gen.has_multiple_routes(fixed) is True
        assert _independent_edge_disjoint_max_flow(fixed) >= 2


def test_can_move_walls_boundaries_symmetry_neighbors_and_cell_dto() -> None:
    cfg = MatchConfig()
    gen = MazeGenerator(cfg)
    grid = gen.generate(DifficultyLevel.EASY, seed=12345, config=cfg)

    # Outer boundaries are impassable
    for x in range(grid.width):
        assert grid.has_wall(Position(x=x, y=0), Direction.UP) is True
        assert grid.can_move(Position(x=x, y=0), Direction.UP) is False
        assert grid.is_passable(Position(x=x, y=0), Direction.UP) is False

        assert grid.has_wall(Position(x=x, y=grid.height - 1), Direction.DOWN) is True
        assert grid.can_move(Position(x=x, y=grid.height - 1), Direction.DOWN) is False

    for y in range(grid.height):
        assert grid.has_wall(Position(x=0, y=y), Direction.LEFT) is True
        assert grid.can_move(Position(x=0, y=y), Direction.LEFT) is False

        assert grid.has_wall(Position(x=grid.width - 1, y=y), Direction.RIGHT) is True
        assert grid.can_move(Position(x=grid.width - 1, y=y), Direction.RIGHT) is False

    # Out-of-bounds position cannot move
    assert grid.can_move(Position(x=grid.width, y=0), Direction.LEFT) is False

    exit_count = 0
    for y in range(grid.height):
        for x in range(grid.width):
            pos = Position(x=x, y=y)
            expected_neighbors: list[Position] = []

            for direction, (dx, dy) in _DIRECTION_DELTAS.items():
                nx, ny = x + dx, y + dy
                in_bounds_target = 0 <= nx < grid.width and 0 <= ny < grid.height
                wall = grid.has_wall(pos, direction)
                movable = grid.can_move(pos, direction)
                assert movable == grid.is_passable(pos, direction)

                if not in_bounds_target:
                    assert wall is True
                    assert movable is False
                else:
                    assert movable is (not wall)
                    target = Position(x=nx, y=ny)
                    opposite = _OPPOSITE_DIRECTION[direction]
                    # Symmetry across adjacent cells
                    assert grid.can_move(target, opposite) == movable
                    assert grid.has_wall(target, opposite) == wall
                    if movable:
                        expected_neighbors.append(target)

            assert grid.neighbors(pos) == expected_neighbors

            dto = grid.to_cell_dto(pos)
            assert isinstance(dto, CellDTO)
            assert dto.x == x and dto.y == y
            assert dto.wall_up == grid.has_wall(pos, Direction.UP)
            assert dto.wall_down == grid.has_wall(pos, Direction.DOWN)
            assert dto.wall_left == grid.has_wall(pos, Direction.LEFT)
            assert dto.wall_right == grid.has_wall(pos, Direction.RIGHT)
            assert dto.is_exit == (pos == grid.exit_pos)
            if dto.is_exit:
                exit_count += 1

    assert exit_count == 1


def test_maze_grid_immutability_and_no_seed_exposed() -> None:
    gen = MazeGenerator()
    grid = gen.generate(DifficultyLevel.EASY, seed=77)

    assert not hasattr(grid, "seed")
    assert not hasattr(grid, "walls")

    with pytest.raises((FrozenInstanceError, AttributeError)):
        grid.width = 99  # type: ignore[misc]
    with pytest.raises((FrozenInstanceError, AttributeError)):
        grid.start_pos = Position(x=1, y=1)  # type: ignore[misc]
    with pytest.raises((FrozenInstanceError, AttributeError)):
        grid._walls = grid._walls  # type: ignore[misc]
    with pytest.raises((FrozenInstanceError, AttributeError)):
        grid.extra_attr = "nope"  # type: ignore[attr-defined]


def test_hard_maze_generation_performance_soft_limit() -> None:
    cfg = MatchConfig()
    gen = MazeGenerator(cfg)

    t0 = time.perf_counter()
    for seed in range(50):
        gen.generate(DifficultyLevel.HARD, seed=seed, config=cfg)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    avg_ms = elapsed_ms / 50.0

    # Target is < 20 ms per 20x20 maze; keep a generous soft cap (50 ms avg) to avoid CI flakes
    assert avg_ms < 50.0
