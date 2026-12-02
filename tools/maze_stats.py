"""CLI tool for measuring procedural MazeGenerator statistics across seeds and levels."""

import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

# Allow running directly from repo root even without PYTHONPATH=backend
_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.domain.enums import DifficultyLevel
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.maze import MazeGenerator


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Measure MazeGenerator path lengths, 2-route rate, fallback rate, and timing."
    )
    parser.add_argument(
        "--seeds",
        type=int,
        default=200,
        help="Number of sequential seeds (0..N-1) per difficulty level (default: 200).",
    )
    parser.add_argument(
        "--levels",
        nargs="+",
        choices=[lvl.value for lvl in DifficultyLevel],
        default=[lvl.value for lvl in DifficultyLevel],
        help="Difficulty levels to evaluate (default: easy medium hard).",
    )
    parser.add_argument(
        "--loop-factor",
        type=float,
        default=None,
        help="Override MatchConfig.loop_factor (default: MatchConfig().loop_factor).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print machine-readable JSON output.",
    )
    return parser.parse_args(argv)


def collect_level_stats(
    level: DifficultyLevel,
    seeds: int,
    config: MatchConfig,
) -> dict[str, Any]:
    if seeds <= 0:
        raise ValueError(f"--seeds must be positive, got {seeds}")

    generator = MazeGenerator(config)
    width, height = config.size_for(level)

    shortest_paths: list[int] = []
    times_ms: list[float] = []
    connected_count = 0
    two_routes_count = 0
    fallback_seeds: list[int] = []

    for seed in range(seeds):
        t0 = time.perf_counter()
        grid = generator.generate(level=level, seed=seed, config=config)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        used_fallback = generator.last_used_fallback

        times_ms.append(elapsed_ms)
        shortest_paths.append(grid.shortest_path_length)
        if generator.ensure_connectivity(grid):
            connected_count += 1
        if generator.has_multiple_routes(grid):
            two_routes_count += 1
        if used_fallback:
            fallback_seeds.append(seed)

    return {
        "level": level.value,
        "width": width,
        "height": height,
        "size": f"{width}x{height}",
        "seeds": seeds,
        "avg_shortest_path": round(statistics.mean(shortest_paths), 2),
        "min_shortest_path": min(shortest_paths),
        "max_shortest_path": max(shortest_paths),
        "std_shortest_path": round(
            statistics.stdev(shortest_paths) if seeds >= 2 else 0.0,
            2,
        ),
        "connectivity_rate": connected_count / seeds,
        "two_routes_rate": two_routes_count / seeds,
        "fallback_rate": len(fallback_seeds) / seeds,
        "fallback_seeds": fallback_seeds,
        "avg_generation_ms": round(statistics.mean(times_ms), 3),
        "max_generation_ms": round(max(times_ms), 3),
    }


def collect_all_stats(
    seeds: int,
    levels: list[DifficultyLevel],
    loop_factor: float | None = None,
) -> dict[str, Any]:
    base_cfg = MatchConfig()
    cfg = (
        base_cfg
        if loop_factor is None
        else base_cfg.model_copy(update={"loop_factor": loop_factor})
    )
    results = [collect_level_stats(level=lvl, seeds=seeds, config=cfg) for lvl in levels]
    return {
        "seeds": seeds,
        "loop_factor": cfg.loop_factor,
        "levels": results,
    }


def _format_table(report: dict[str, Any]) -> str:
    lines = [
        f"MazeGenerator stats (seeds={report['seeds']}, loop_factor={report['loop_factor']:.2f})",
        (
            f"{'Level':<8} {'Size':<7} {'AvgPath':>8} {'Min':>5} {'Max':>5} "
            f"{'StdDev':>7} {'2Routes':>8} {'Fallback':>9} {'AvgMs':>8} {'MaxMs':>8}"
        ),
        "-" * 83,
    ]
    for row in report["levels"]:
        lines.append(
            f"{row['level']:<8} {row['size']:<7} "
            f"{row['avg_shortest_path']:>8.2f} {row['min_shortest_path']:>5d} "
            f"{row['max_shortest_path']:>5d} {row['std_shortest_path']:>7.2f} "
            f"{row['two_routes_rate'] * 100:>7.1f}% {row['fallback_rate'] * 100:>8.1f}% "
            f"{row['avg_generation_ms']:>8.3f} {row['max_generation_ms']:>8.3f}"
        )
        if row["fallback_seeds"]:
            lines.append(f"  fallback seeds ({row['level']}): {row['fallback_seeds']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    levels = [DifficultyLevel(lvl) for lvl in args.levels]
    report = collect_all_stats(
        seeds=args.seeds,
        levels=levels,
        loop_factor=args.loop_factor,
    )
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        print(_format_table(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
