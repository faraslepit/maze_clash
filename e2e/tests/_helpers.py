from __future__ import annotations

import asyncio
import json
import os
import time
from collections import deque
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import httpx
import websockets

FORBIDDEN_FOG_KEYS: frozenset[str] = frozenset({"seed", "walls", "maze", "grid", "exit_position"})

DIRECTIONS: tuple[tuple[str, int, int, str], ...] = (
    ("UP", 0, -1, "wall_up"),
    ("DOWN", 0, 1, "wall_down"),
    ("LEFT", -1, 0, "wall_left"),
    ("RIGHT", 1, 0, "wall_right"),
)

OPPOSITE_DIRECTION: dict[str, str] = {
    "UP": "DOWN",
    "DOWN": "UP",
    "LEFT": "RIGHT",
    "RIGHT": "LEFT",
}


def get_base_url() -> str:
    """Return target HTTP base URL from E2E_BASE_URL without trailing slash."""
    return os.getenv("E2E_BASE_URL", "http://127.0.0.1").strip().rstrip("/")


def to_ws_base_url(base_url: str) -> str:
    """Convert http(s) base URL to ws(s) base URL preserving host, port, and path."""
    parts = urlsplit(base_url)
    if parts.scheme == "http":
        ws_scheme = "ws"
    elif parts.scheme == "https":
        ws_scheme = "wss"
    else:
        raise ValueError(f"Unsupported E2E_BASE_URL scheme: {parts.scheme!r}")
    path = parts.path.rstrip("/")
    return urlunsplit((ws_scheme, parts.netloc, path, "", ""))


def get_metrics_url() -> str | None:
    """Return optional Prometheus metrics URL from E2E_METRICS_URL."""
    value = os.getenv("E2E_METRICS_URL", "").strip()
    return value or None


def get_admin_credentials() -> tuple[str, str]:
    """Return admin credentials strictly from E2E_ADMIN_USERNAME / E2E_ADMIN_PASSWORD."""
    username = os.getenv("E2E_ADMIN_USERNAME", "").strip()
    password = os.getenv("E2E_ADMIN_PASSWORD", "")
    if not username or not password:
        raise RuntimeError(
            "E2E_ADMIN_USERNAME and E2E_ADMIN_PASSWORD environment variables must be set"
        )
    return username, password


def unique_username(tag: str) -> str:
    """Generate a unique valid username (3..32 chars, ASCII letters/digits/underscore)."""
    return f"e2e_{uuid4().hex[:8]}_{tag}"[:32]


def unique_password() -> str:
    """Generate a fresh random password satisfying 8..128 char policy."""
    return f"E2ePass_{uuid4().hex[:12]}!"


def auth_headers(token: str) -> dict[str, str]:
    """Build Bearer Authorization header."""
    return {"Authorization": f"Bearer {token}"}


def register_user(client: httpx.Client, username: str, password: str) -> dict[str, Any]:
    """Register a player via POST /api/auth/register and return user JSON."""
    resp = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": password,
            "password_confirm": password,
        },
    )
    assert resp.status_code == 201, f"Register failed ({resp.status_code}): {resp.text}"
    return resp.json()


def login_user(client: httpx.Client, username: str, password: str) -> dict[str, Any]:
    """Authenticate via POST /api/auth/login and return AuthResult JSON."""
    resp = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert resp.status_code == 200, f"Login failed ({resp.status_code}): {resp.text}"
    return resp.json()


@dataclass(frozen=True)
class RegisteredAccount:
    """Freshly registered and authenticated test account."""

    user_id: str
    username: str
    password: str
    token: str
    role: str


def register_and_login(client: httpx.Client, tag: str) -> RegisteredAccount:
    """Create a unique player account and log it in."""
    username = unique_username(tag)
    password = unique_password()
    created = register_user(client, username, password)
    auth_data = login_user(client, username, password)
    return RegisteredAccount(
        user_id=created["id"],
        username=created["username"],
        password=password,
        token=auth_data["access_token"],
        role=created["role"],
    )


def extract_ws_close_code(exc: websockets.exceptions.ConnectionClosed) -> int | None:
    """Extract WebSocket close code across websockets library versions."""
    rcvd = getattr(exc, "rcvd", None)
    if rcvd is not None:
        return getattr(rcvd, "code", None)
    return getattr(exc, "code", None)


def assert_no_forbidden_keys(obj: Any) -> None:
    """Recursively ensure no full-maze or seed fields leak in WS payloads."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            assert key not in FORBIDDEN_FOG_KEYS, f"Forbidden key leaked in WS payload: {key}"
            assert_no_forbidden_keys(value)
    elif isinstance(obj, list):
        for item in obj:
            assert_no_forbidden_keys(item)


def assert_fog_state_safe(state: dict[str, Any]) -> None:
    """Verify fog-of-war invariants on MatchStateDTO received from server."""
    pos = state["position"]
    px, py = pos["x"], pos["y"]
    radius = state["vision_radius"]
    width = state["maze_width"]
    height = state["maze_height"]

    visible_cells = state["visible_cells"]
    assert 0 < len(visible_cells) < width * height, "visible_cells must not expose full maze"
    for cell in visible_cells:
        assert max(abs(cell["x"] - px), abs(cell["y"] - py)) <= radius

    opponent_pos = state.get("opponent_pos")
    if opponent_pos is not None:
        assert max(abs(opponent_pos["x"] - px), abs(opponent_pos["y"] - py)) <= radius


class FogExplorerBot:
    """Fog-of-war maze explorer using discovered visible_cells and BFS over known edges."""

    def __init__(self) -> None:
        self.known_cells: dict[tuple[int, int], dict[str, Any]] = {}
        self.visited: set[tuple[int, int]] = set()
        self.exit_pos: tuple[int, int] | None = None

    def update(self, state: dict[str, Any]) -> None:
        """Ingest newly revealed cells and current player position."""
        for cell in state.get("discovered_cells") or []:
            coord = (cell["x"], cell["y"])
            self.known_cells[coord] = cell
            if cell.get("is_exit"):
                self.exit_pos = coord

        for cell in state["visible_cells"]:
            coord = (cell["x"], cell["y"])
            self.known_cells[coord] = cell
            if cell.get("is_exit"):
                self.exit_pos = coord

        pos = state["position"]
        self.visited.add((pos["x"], pos["y"]))

    def _open_neighbors(self, coord: tuple[int, int]) -> list[tuple[str, tuple[int, int]]]:
        cell = self.known_cells[coord]
        x, y = coord
        neighbors: list[tuple[str, tuple[int, int]]] = []
        for direction, dx, dy, wall_key in DIRECTIONS:
            if not cell[wall_key]:
                neighbors.append((direction, (x + dx, y + dy)))
        return neighbors

    def _bfs_first_step(
        self,
        start: tuple[int, int],
        is_goal: Any,
        *,
        allow_unknown_goal: bool,
    ) -> str | None:
        queue: deque[tuple[tuple[int, int], str | None]] = deque([(start, None)])
        seen: set[tuple[int, int]] = {start}

        while queue:
            curr, first_dir = queue.popleft()
            if curr != start and is_goal(curr):
                return first_dir

            if curr not in self.known_cells:
                continue

            for direction, nxt in self._open_neighbors(curr):
                if nxt in seen:
                    continue
                next_first_dir = direction if first_dir is None else first_dir
                if nxt not in self.known_cells:
                    if allow_unknown_goal and is_goal(nxt):
                        return next_first_dir
                    continue
                seen.add(nxt)
                queue.append((nxt, next_first_dir))

        return None

    def next_direction(self, state: dict[str, Any]) -> str:
        """Choose next valid direction toward exit or nearest unexplored frontier."""
        self.update(state)
        start = (state["position"]["x"], state["position"]["y"])

        if self.exit_pos is not None and self.exit_pos != start:
            step = self._bfs_first_step(
                start,
                lambda c: c == self.exit_pos,
                allow_unknown_goal=False,
            )
            if step is not None:
                return step

        # Target nearest frontier cell outside known_cells reachable via open known walls.
        step = self._bfs_first_step(
            start,
            lambda c: c not in self.known_cells,
            allow_unknown_goal=True,
        )
        if step is not None:
            return step

        # Fallback: nearest unvisited known cell, or any open neighbor.
        step = self._bfs_first_step(
            start,
            lambda c: c not in self.visited,
            allow_unknown_goal=False,
        )
        if step is not None:
            return step

        open_neighbors = self._open_neighbors(start)
        if open_neighbors:
            return open_neighbors[0][0]
        return "UP"


def choose_safe_loser_direction(state: dict[str, Any], last_dir: str | None) -> str:
    """Pick a valid passable direction that oscillates safely without stepping on the exit."""
    pos = state["position"]
    px, py = pos["x"], pos["y"]
    by_coord = {(c["x"], c["y"]): c for c in state["visible_cells"]}
    current_cell = by_coord[(px, py)]

    safe_dirs: list[str] = []
    open_dirs: list[str] = []
    for direction, dx, dy, wall_key in DIRECTIONS:
        if not current_cell[wall_key]:
            open_dirs.append(direction)
            target_cell = by_coord.get((px + dx, py + dy))
            if target_cell is None or not target_cell.get("is_exit"):
                safe_dirs.append(direction)

    candidates = safe_dirs or open_dirs
    if last_dir is not None:
        reverse = OPPOSITE_DIRECTION[last_dir]
        if reverse in candidates:
            return reverse
    return candidates[0] if candidates else "UP"


async def wait_for_ping_and_pong(ws: Any, *, timeout: float = 5.0) -> None:
    """Wait for server heartbeat ping and reply with pong."""
    deadline = time.monotonic() + timeout
    while True:
        remaining = max(0.05, deadline - time.monotonic())
        raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
        msg = json.loads(raw)
        if msg.get("type") == "ping":
            await ws.send(json.dumps({"type": "pong", "payload": {}}))
            return


async def recv_non_ping(ws: Any, *, timeout: float = 10.0) -> dict[str, Any]:
    """Receive next non-ping WS message while transparently replying to server pings."""
    deadline = time.monotonic() + timeout
    while True:
        remaining = max(0.05, deadline - time.monotonic())
        raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
        msg = json.loads(raw)
        if msg.get("type") == "ping":
            await ws.send(json.dumps({"type": "pong", "payload": {}}))
            continue
        return msg


async def recv_until_type(
    ws: Any,
    target_type: str,
    *,
    timeout: float = 10.0,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Collect non-ping WS messages until target_type arrives."""
    seen_messages: list[dict[str, Any]] = []
    deadline = time.monotonic() + timeout
    while True:
        remaining = max(0.05, deadline - time.monotonic())
        msg = await recv_non_ping(ws, timeout=remaining)
        seen_messages.append(msg)
        msg_type = msg.get("type")
        if msg_type == "error":
            raise AssertionError(f"Unexpected WS error event: {msg}")
        if target_type == "turn.state" and msg_type == "match.finished":
            raise AssertionError(f"match.finished arrived before turn.state: {msg}")
        if msg_type == target_type:
            return msg, seen_messages


@dataclass(frozen=True)
class MatchRunResult:
    """Artifacts and event assertions collected from a complete E2E WebSocket match."""

    match_id: str
    p1_finished: dict[str, Any]
    p2_finished: dict[str, Any]
    p1_final_turn_events: list[str]
    p2_final_turn_events: list[str]
    turns_played: int
    p1_saw_queue_joined: bool


async def play_real_easy_match(
    ws_base_url: str,
    p1_token: str,
    p2_token: str,
    *,
    max_turns: int = 220,
    timeout_sec: float = 45.0,
) -> MatchRunResult:
    """Connect two players over /ws, verify ping/pong, play an easy maze to p1 WIN."""
    p1_url = f"{ws_base_url}/ws?token={p1_token}"
    p2_url = f"{ws_base_url}/ws?token={p2_token}"
    deadline = time.monotonic() + timeout_sec

    async with websockets.connect(p1_url) as p1_ws, websockets.connect(p2_url) as p2_ws:
        await asyncio.gather(
            wait_for_ping_and_pong(p1_ws, timeout=5.0),
            wait_for_ping_and_pong(p2_ws, timeout=5.0),
        )

        await p1_ws.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))
        _, p1_queue_msgs = await recv_until_type(p1_ws, "queue.joined", timeout=5.0)
        p1_saw_queue_joined = any(m.get("type") == "queue.joined" for m in p1_queue_msgs)

        await p2_ws.send(json.dumps({"type": "queue.join", "payload": {"level": "easy"}}))

        p1_start, p2_start = await asyncio.gather(
            recv_until_type(p1_ws, "match.started", timeout=10.0),
            recv_until_type(p2_ws, "match.started", timeout=10.0),
        )
        p1_started_msg = p1_start[0]
        p2_started_msg = p2_start[0]

        assert_no_forbidden_keys(p1_started_msg)
        assert_no_forbidden_keys(p2_started_msg)

        p1_state = p1_started_msg["payload"]["state"]
        p2_state = p2_started_msg["payload"]["state"]
        assert_fog_state_safe(p1_state)
        assert_fog_state_safe(p2_state)

        match_id = str(p1_started_msg["payload"]["match_id"])
        assert match_id == str(p2_started_msg["payload"]["match_id"])

        bot = FogExplorerBot()
        p2_last_dir: str | None = None

        for turn_idx in range(1, max_turns + 1):
            assert time.monotonic() < deadline, "E2E match exceeded overall timeout"

            # Stay comfortably under WS rate limit (20 messages / 1.0 sec).
            await asyncio.sleep(0.06)

            p1_dir = bot.next_direction(p1_state)
            p2_dir = choose_safe_loser_direction(p2_state, p2_last_dir)
            p2_last_dir = p2_dir

            await asyncio.gather(
                p1_ws.send(
                    json.dumps(
                        {
                            "type": "turn.move",
                            "payload": {"match_id": match_id, "direction": p1_dir},
                        }
                    )
                ),
                p2_ws.send(
                    json.dumps(
                        {
                            "type": "turn.move",
                            "payload": {"match_id": match_id, "direction": p2_dir},
                        }
                    )
                ),
            )

            (p1_turn_msg, p1_msgs), (p2_turn_msg, p2_msgs) = await asyncio.gather(
                recv_until_type(p1_ws, "turn.state", timeout=10.0),
                recv_until_type(p2_ws, "turn.state", timeout=10.0),
            )

            assert_no_forbidden_keys(p1_turn_msg)
            assert_no_forbidden_keys(p2_turn_msg)
            p1_state = p1_turn_msg["payload"]["state"]
            p2_state = p2_turn_msg["payload"]["state"]
            assert_fog_state_safe(p1_state)
            assert_fog_state_safe(p2_state)

            if p1_state["status"] == "FINISHED":
                p1_fin_msg, p1_tail = await recv_until_type(p1_ws, "match.finished", timeout=10.0)
                p2_fin_msg, p2_tail = await recv_until_type(p2_ws, "match.finished", timeout=10.0)
                p1_event_order = [str(m.get("type")) for m in [*p1_msgs, *p1_tail]]
                p2_event_order = [str(m.get("type")) for m in [*p2_msgs, *p2_tail]]
                return MatchRunResult(
                    match_id=match_id,
                    p1_finished=p1_fin_msg,
                    p2_finished=p2_fin_msg,
                    p1_final_turn_events=p1_event_order,
                    p2_final_turn_events=p2_event_order,
                    turns_played=turn_idx,
                    p1_saw_queue_joined=p1_saw_queue_joined,
                )

    raise AssertionError(f"Bot did not reach maze exit within {max_turns} turns")
