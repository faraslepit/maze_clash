import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT_PATH = _REPO_ROOT / "tools" / "maze_stats.py"
_BACKEND_DIR = _REPO_ROOT / "backend"


def test_maze_stats_cli_json_output_20_seeds() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(_BACKEND_DIR)

    proc = subprocess.run(
        [sys.executable, str(_SCRIPT_PATH), "--seeds", "20", "--json"],
        cwd=str(_REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    payload = json.loads(proc.stdout)
    assert payload["seeds"] == 20
    assert payload["loop_factor"] == pytest.approx(0.10)
    assert [row["level"] for row in payload["levels"]] == ["easy", "medium", "hard"]

    required_keys = {
        "level",
        "width",
        "height",
        "size",
        "seeds",
        "avg_shortest_path",
        "min_shortest_path",
        "max_shortest_path",
        "std_shortest_path",
        "connectivity_rate",
        "two_routes_rate",
        "fallback_rate",
        "fallback_seeds",
        "avg_generation_ms",
        "max_generation_ms",
    }

    for row in payload["levels"]:
        assert required_keys.issubset(row.keys())
        assert row["seeds"] == 20
        assert row["connectivity_rate"] == pytest.approx(1.0)
        assert row["two_routes_rate"] == pytest.approx(1.0)
        assert 0.0 <= row["fallback_rate"] <= 1.0
        assert isinstance(row["fallback_seeds"], list)
        assert row["min_shortest_path"] <= row["avg_shortest_path"] <= row["max_shortest_path"]
        assert row["std_shortest_path"] >= 0.0
        assert row["avg_generation_ms"] > 0.0
        assert row["max_generation_ms"] >= row["avg_generation_ms"]
