import ast
import json
import random
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from app.domain.enums import DifficultyLevel, MatchStatus
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import Position
from app.modules.game_engine.fog_of_war import FogOfWarService, MatchMeta, PlayerMatchState
from app.modules.game_engine.maze import MazeGenerator, MazeGrid

FORBIDDEN_KEYS = {"seed", "walls", "maze", "grid", "exit_position"}


def _make_meta(turn_number: int = 1, waiting: bool = False) -> MatchMeta:
    return MatchMeta(
        match_id=uuid4(),
        turn_number=turn_number,
        turn_deadline_utc=datetime(2026, 12, 2, 12, 0, 0, tzinfo=UTC),
        status=MatchStatus.RUNNING,
        waiting_for_opponent=waiting,
    )


def test_fog_of_war_module_has_no_framework_or_db_imports() -> None:
    forbidden = {"fastapi", "sqlalchemy", "redis"}
    fow_file = (
        Path(__file__).resolve().parents[2] / "app" / "modules" / "game_engine" / "fog_of_war.py"
    )
    tree = ast.parse(fow_file.read_text(encoding="utf-8"), filename=str(fow_file))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in forbidden


def test_visible_window_center_corner_edge_and_custom_radii() -> None:
    gen = MazeGenerator()
    maze = gen.generate(DifficultyLevel.EASY, seed=10)
    fow = FogOfWarService(vision_radius=2)

    # Center 5x5 window (25 cells)
    center_vis = fow.visible_positions(Position(x=6, y=6), maze, radius=2)
    assert len(center_vis) == 25
    assert set(center_vis) == {
        Position(x=x, y=y) for y in range(4, 9) for x in range(4, 9)
    }

    # Top-left corner clipped to 3x3 (9 cells)
    corner_vis = fow.visible_positions(Position(x=0, y=0), maze, radius=2)
    assert len(corner_vis) == 9
    assert set(corner_vis) == {
        Position(x=x, y=y) for y in range(3) for x in range(3)
    }

    # Left edge (x=1, y=6) clipped on left to 4x5 (20 cells)
    edge_vis = fow.visible_positions(Position(x=1, y=6), maze, radius=2)
    assert len(edge_vis) == 20
    assert set(edge_vis) == {
        Position(x=x, y=y) for y in range(4, 9) for x in range(4)
    }

    # Custom MatchConfig with radius=1 and radius=3
    for radius, center_count, corner_count in ((1, 9, 4), (3, 49, 16)):
        cfg = MatchConfig(vision_radius=radius)
        svc = FogOfWarService(vision_radius=cfg.vision_radius)
        assert len(svc.visible_positions(Position(x=7, y=7), maze, cfg.vision_radius)) == center_count
        assert len(svc.visible_positions(Position(x=0, y=0), maze, cfg.vision_radius)) == corner_count


def test_walls_do_not_block_vision_d07() -> None:
    # Build a 7x7 maze where (3, 3) is completely boxed in by walls on all 4 sides
    # (only outer loop is connected, center cell has no passages)
    passages = [
        (Position(x=0, y=0), Position(x=1, y=0)),
        (Position(x=1, y=0), Position(x=2, y=0)),
    ]
    maze = MazeGrid.from_passages(
        width=7,
        height=7,
        start_pos=Position(x=0, y=0),
        exit_pos=Position(x=6, y=6),
        passages=passages,
    )
    fow = FogOfWarService(vision_radius=2)
    cfg = MatchConfig(vision_radius=2)

    viewer = PlayerMatchState(user_id=uuid4(), position=Position(x=3, y=3))
    opponent = PlayerMatchState(user_id=uuid4(), position=Position(x=0, y=0))
    fow.reveal(viewer, maze)

    state = fow.build_state(
        viewer=viewer,
        opponent=opponent,
        maze=maze,
        config=cfg,
        match_meta=_make_meta(),
        include_discovered=False,
    )
    visible_coords = {(c.x, c.y) for c in state.visible_cells}
    assert len(visible_coords) == 25
    # Cells behind closed walls (e.g. (3, 1), (5, 5)) are still visible
    assert (3, 1) in visible_coords
    assert (5, 5) in visible_coords


def test_memory_accumulates_without_duplicates_across_moves() -> None:
    gen = MazeGenerator()
    maze = gen.generate(DifficultyLevel.EASY, seed=21)
    fow = FogOfWarService(vision_radius=2)
    player = PlayerMatchState(user_id=uuid4(), position=Position(x=3, y=3))

    first_vis = fow.reveal(player, maze)
    assert len(first_vis) == 25
    assert len(player.discovered_cells) == 25

    # Repeating reveal at the same position does not duplicate
    fow.reveal(player, maze)
    assert len(player.discovered_cells) == 25

    # Move one step right: 5 new cells revealed (x=6, y=1..5)
    player.position = Position(x=4, y=3)
    fow.reveal(player, maze)
    assert len(player.discovered_cells) == 30
    # Previously explored column x=1 remains in memory even though outside current window
    assert Position(x=1, y=3) in player.discovered_cells


@pytest.mark.parametrize("radius", [1, 2, 3])
def test_opponent_visibility_boundary_and_symmetry(radius: int) -> None:
    cfg = MatchConfig(vision_radius=radius)
    fow = FogOfWarService(vision_radius=radius)
    maze = MazeGrid.from_passages(
        width=14,
        height=14,
        start_pos=Position(x=0, y=0),
        exit_pos=Position(x=13, y=13),
        passages=[(Position(x=0, y=0), Position(x=1, y=0))],
    )
    meta = _make_meta()

    viewer = PlayerMatchState(user_id=uuid4(), position=Position(x=6, y=6))

    # Exactly on Chebyshev boundary (distance == radius) -> visible & mutual
    for opp_pos in (
        Position(x=6 + radius, y=6),
        Position(x=6, y=6 - radius),
        Position(x=6 + radius, y=6 + radius),
    ):
        opp = PlayerMatchState(user_id=uuid4(), position=opp_pos)
        s_viewer = fow.build_state(viewer, opp, maze, cfg, meta, include_discovered=False)
        s_opp = fow.build_state(opp, viewer, maze, cfg, meta, include_discovered=False)
        assert s_viewer.opponent_pos == opp_pos
        assert s_opp.opponent_pos == viewer.position

    # Just outside boundary (distance == radius + 1) -> hidden & mutual
    for opp_pos in (
        Position(x=6 + radius + 1, y=6),
        Position(x=6, y=6 + radius + 1),
        Position(x=6 + radius + 1, y=6 + radius),
    ):
        opp = PlayerMatchState(user_id=uuid4(), position=opp_pos)
        s_viewer = fow.build_state(viewer, opp, maze, cfg, meta, include_discovered=False)
        s_opp = fow.build_state(opp, viewer, maze, cfg, meta, include_discovered=False)
        assert s_viewer.opponent_pos is None
        assert s_opp.opponent_pos is None


def test_players_discovered_cells_isolated_and_include_discovered_flag() -> None:
    gen = MazeGenerator()
    maze = gen.generate(DifficultyLevel.EASY, seed=33)
    cfg = MatchConfig(vision_radius=2)
    fow = FogOfWarService(vision_radius=cfg.vision_radius)
    meta = _make_meta(turn_number=3, waiting=True)

    p1 = PlayerMatchState(user_id=uuid4(), position=Position(x=1, y=1))
    p2 = PlayerMatchState(user_id=uuid4(), position=Position(x=11, y=11))
    fow.reveal(p1, maze)
    fow.reveal(p2, maze)

    assert p1.discovered_cells.isdisjoint(p2.discovered_cells)

    s1_no_mem = fow.build_state(p1, p2, maze, cfg, meta, include_discovered=False)
    assert s1_no_mem.discovered_cells is None
    assert s1_no_mem.waiting_for_opponent is True
    assert s1_no_mem.turn_number == 3

    s1_with_mem = fow.build_state(p1, p2, maze, cfg, meta, include_discovered=True)
    assert s1_with_mem.discovered_cells is not None
    s1_mem_coords = {Position(x=c.x, y=c.y) for c in s1_with_mem.discovered_cells}
    assert s1_mem_coords == p1.discovered_cells
    assert s1_mem_coords.isdisjoint(p2.discovered_cells)


def test_exit_visibility_and_is_exit_flag_only_when_discovered_or_visible() -> None:
    cfg = MatchConfig(vision_radius=2)
    fow = FogOfWarService(vision_radius=cfg.vision_radius)
    gen = MazeGenerator(cfg)
    maze = gen.generate(DifficultyLevel.EASY, seed=5, config=cfg)
    meta = _make_meta(turn_number=0)

    p1 = PlayerMatchState(user_id=uuid4(), position=maze.start_pos)
    p2 = PlayerMatchState(user_id=uuid4(), position=maze.start_pos)
    fow.reveal(p1, maze)
    fow.reveal(p2, maze)

    # At start, exit is far away -> no cell in JSON has is_exit=True
    start_state = fow.build_state(p1, p2, maze, cfg, meta, include_discovered=True)
    start_json = json.loads(start_state.model_dump_json())
    assert all(not c["is_exit"] for c in start_json["visible_cells"])
    assert all(not c["is_exit"] for c in start_json["discovered_cells"])

    # Move near exit and reveal -> is_exit=True appears ONLY on exit_pos
    p1.position = maze.exit_pos
    fow.reveal(p1, maze)
    near_exit_state = fow.build_state(p1, p2, maze, cfg, meta, include_discovered=True)

    visible_exits = [c for c in near_exit_state.visible_cells if c.is_exit]
    assert len(visible_exits) == 1
    assert Position(x=visible_exits[0].x, y=visible_exits[0].y) == maze.exit_pos

    assert near_exit_state.discovered_cells is not None
    mem_exits = [c for c in near_exit_state.discovered_cells if c.is_exit]
    assert len(mem_exits) == 1
    assert Position(x=mem_exits[0].x, y=mem_exits[0].y) == maze.exit_pos


def test_serialized_dto_leaks_no_secrets_or_unexplored_cells_across_50_seeds() -> None:
    cfg = MatchConfig(vision_radius=2)
    fow = FogOfWarService(vision_radius=cfg.vision_radius)
    gen = MazeGenerator(cfg)
    rng = random.Random(2026)

    for seed in range(50):
        level = DifficultyLevel.EASY if seed % 2 == 0 else DifficultyLevel.HARD
        maze = gen.generate(level, seed=seed, config=cfg)
        p1 = PlayerMatchState(
            user_id=uuid4(),
            position=Position(
                x=rng.randrange(maze.width),
                y=rng.randrange(maze.height),
            ),
        )
        p2 = PlayerMatchState(
            user_id=uuid4(),
            position=Position(
                x=rng.randrange(maze.width),
                y=rng.randrange(maze.height),
            ),
        )
        fow.reveal(p1, maze)
        fow.reveal(p2, maze)

        for include_mem in (False, True):
            dto = fow.build_state(
                viewer=p1,
                opponent=p2,
                maze=maze,
                config=cfg,
                match_meta=_make_meta(turn_number=seed),
                include_discovered=include_mem,
            )
            dumped = dto.model_dump()
            parsed = json.loads(dto.model_dump_json())

            for payload in (dumped, parsed):
                assert FORBIDDEN_KEYS.isdisjoint(payload.keys())

            expected_visible = set(fow.visible_positions(p1.position, maze, cfg.vision_radius))
            actual_visible = {Position(x=c["x"], y=c["y"]) for c in parsed["visible_cells"]}
            assert actual_visible == expected_visible

            if include_mem:
                actual_mem = {Position(x=c["x"], y=c["y"]) for c in parsed["discovered_cells"]}
                assert actual_mem == p1.discovered_cells
            else:
                assert parsed["discovered_cells"] is None


def test_build_state_10000_calls_benchmark_on_24x24() -> None:
    cfg = MatchConfig(vision_radius=2)
    fow = FogOfWarService(vision_radius=cfg.vision_radius)
    gen = MazeGenerator(cfg)
    maze = gen.generate(DifficultyLevel.HARD, seed=1, config=cfg)
    assert (maze.width, maze.height) == (24, 24)

    p1 = PlayerMatchState(user_id=uuid4(), position=Position(x=12, y=12))
    p2 = PlayerMatchState(user_id=uuid4(), position=Position(x=14, y=14))
    fow.reveal(p1, maze)
    meta = _make_meta(turn_number=10)

    t0 = time.perf_counter()
    for _ in range(10_000):
        fow.build_state(
            viewer=p1,
            opponent=p2,
            maze=maze,
            config=cfg,
            match_meta=meta,
            include_discovered=False,
        )
    elapsed = time.perf_counter() - t0
    assert elapsed < 3.0
