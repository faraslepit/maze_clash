import math
import random
from collections import deque
from dataclasses import dataclass, field

from app.domain.enums import DifficultyLevel, Direction
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import CellDTO, Position

MIN_EXIT_MANHATTAN_RATIO: float = 0.75
MAX_ROUTE_REPAIR_ATTEMPTS_MULTIPLIER: int = 1

_DIRECTIONS: tuple[Direction, ...] = (
    Direction.UP,
    Direction.DOWN,
    Direction.LEFT,
    Direction.RIGHT,
)

_DIRECTION_DELTAS: dict[Direction, tuple[int, int]] = {
    Direction.UP: (0, -1),
    Direction.DOWN: (0, 1),
    Direction.LEFT: (-1, 0),
    Direction.RIGHT: (1, 0),
}


@dataclass(frozen=True)
class _BitMatrix:
    """Immutable bit-packed storage for internal horizontal and vertical maze walls."""

    width: int
    height: int
    vertical_walls: int
    horizontal_walls: int

    def has_vertical_wall(self, x: int, y: int) -> bool:
        """Return True if there is a wall between (x, y) and (x + 1, y)."""
        bit_index = y * (self.width - 1) + x
        return bool((self.vertical_walls >> bit_index) & 1)

    def has_horizontal_wall(self, x: int, y: int) -> bool:
        """Return True if there is a wall between (x, y) and (x, y + 1)."""
        bit_index = y * self.width + x
        return bool((self.horizontal_walls >> bit_index) & 1)


@dataclass(frozen=True)
class MazeGrid:
    """Immutable W x H cell grid with walls stored on internal edges."""

    width: int
    height: int
    start_pos: Position
    exit_pos: Position
    _walls: _BitMatrix
    _shortest_path_length: int | None = field(default=None, compare=False)
    _position_cache: dict[tuple[int, int], Position] = field(
        default_factory=dict,
        compare=False,
        repr=False,
    )
    _cell_dto_cache: dict[tuple[int, int], CellDTO] = field(
        default_factory=dict,
        compare=False,
        repr=False,
    )

    def __post_init__(self) -> None:
        if self.width < 2 or self.height < 2:
            raise ValueError(
                f"Maze dimensions must be at least 2x2, got ({self.width}, {self.height})"
            )
        if not self.in_bounds(self.start_pos):
            raise ValueError(f"start_pos {self.start_pos} is outside {self.width}x{self.height}")
        if not self.in_bounds(self.exit_pos):
            raise ValueError(f"exit_pos {self.exit_pos} is outside {self.width}x{self.height}")
        if self.start_pos == self.exit_pos:
            raise ValueError("start_pos and exit_pos must be distinct cells")
        if self._walls.width != self.width or self._walls.height != self.height:
            raise ValueError("Wall matrix dimensions do not match MazeGrid dimensions")
        if self._shortest_path_length is None:
            computed = _compute_shortest_path_length(self)
            object.__setattr__(self, "_shortest_path_length", computed)

    @property
    def shortest_path_length(self) -> int:
        """Return shortest path length (in moves) from start_pos to exit_pos."""
        if self._shortest_path_length is None:
            raise ValueError("exit_pos is not reachable from start_pos")
        return self._shortest_path_length

    def in_bounds(self, pos: Position) -> bool:
        """Return True if pos lies inside [0, width) x [0, height)."""
        return 0 <= pos.x < self.width and 0 <= pos.y < self.height

    def has_wall(self, pos: Position, direction: Direction) -> bool:
        """Return True if moving from pos in direction hits a wall or outer border."""
        if not self.in_bounds(pos):
            raise ValueError(f"Position {pos} is outside {self.width}x{self.height} grid")

        if direction == Direction.UP:
            if pos.y == 0:
                return True
            return self._walls.has_horizontal_wall(pos.x, pos.y - 1)
        if direction == Direction.DOWN:
            if pos.y == self.height - 1:
                return True
            return self._walls.has_horizontal_wall(pos.x, pos.y)
        if direction == Direction.LEFT:
            if pos.x == 0:
                return True
            return self._walls.has_vertical_wall(pos.x - 1, pos.y)
        if direction == Direction.RIGHT:
            if pos.x == self.width - 1:
                return True
            return self._walls.has_vertical_wall(pos.x, pos.y)
        raise ValueError(f"Unsupported direction: {direction}")

    def can_move(self, pos: Position, direction: Direction) -> bool:
        """Return True if pos is inside the grid and can step in direction."""
        if not self.in_bounds(pos):
            return False
        dx, dy = _DIRECTION_DELTAS[direction]
        nx, ny = pos.x + dx, pos.y + dy
        if not (0 <= nx < self.width and 0 <= ny < self.height):
            return False
        return not self.has_wall(pos, direction)

    def is_passable(self, from_pos: Position, direction: Direction) -> bool:
        """Architecture-diagram alias for can_move(from_pos, direction)."""
        return self.can_move(from_pos, direction)

    def neighbors(self, pos: Position) -> list[Position]:
        """Return reachable neighbor positions in deterministic direction order."""
        if not self.in_bounds(pos):
            raise ValueError(f"Position {pos} is outside {self.width}x{self.height} grid")
        result: list[Position] = []
        for direction in _DIRECTIONS:
            if self.can_move(pos, direction):
                dx, dy = _DIRECTION_DELTAS[direction]
                result.append(Position(x=pos.x + dx, y=pos.y + dy))
        return result

    def position_at(self, x: int, y: int) -> Position:
        """Return a cached immutable Position for (x, y) inside the grid."""
        key = (x, y)
        cached = self._position_cache.get(key)
        if cached is not None:
            return cached
        pos = Position(x=x, y=y)
        if 0 <= x < self.width and 0 <= y < self.height:
            self._position_cache[key] = pos
        return pos

    def cell_walls(self, pos: Position) -> tuple[bool, bool, bool, bool]:
        """Return (wall_up, wall_down, wall_left, wall_right) flags for a cell."""
        return (
            self.has_wall(pos, Direction.UP),
            self.has_wall(pos, Direction.DOWN),
            self.has_wall(pos, Direction.LEFT),
            self.has_wall(pos, Direction.RIGHT),
        )

    def to_cell_dto(self, pos: Position) -> CellDTO:
        """Build or return a cached CellDTO for the given cell without exposing grid internals."""
        key = (pos.x, pos.y)
        cached = self._cell_dto_cache.get(key)
        if cached is not None:
            return cached
        wall_up, wall_down, wall_left, wall_right = self.cell_walls(pos)
        dto = CellDTO(
            x=pos.x,
            y=pos.y,
            wall_up=wall_up,
            wall_down=wall_down,
            wall_left=wall_left,
            wall_right=wall_right,
            is_exit=(pos == self.exit_pos),
        )
        self._cell_dto_cache[key] = dto
        return dto

    @classmethod
    def from_passages(
        cls,
        width: int,
        height: int,
        start_pos: Position,
        exit_pos: Position,
        passages: list[tuple[Position, Position]] | tuple[tuple[Position, Position], ...],
    ) -> "MazeGrid":
        """Construct an immutable MazeGrid from explicit adjacent cell passages."""
        builder = _MutableMaze(width=width, height=height)
        for a, b in passages:
            builder.open_between_positions(a, b)
        return cls(
            width=width,
            height=height,
            start_pos=start_pos,
            exit_pos=exit_pos,
            _walls=builder.to_bit_matrix(),
        )


class _MutableMaze:
    """Internal mutable grid used during procedural generation and repair."""

    __slots__ = ("height", "horizontal_walls", "vertical_walls", "width")

    def __init__(
        self,
        width: int,
        height: int,
        vertical_walls: int | None = None,
        horizontal_walls: int | None = None,
    ) -> None:
        self.width = width
        self.height = height
        if vertical_walls is None:
            self.vertical_walls = (1 << ((width - 1) * height)) - 1
        else:
            self.vertical_walls = vertical_walls
        if horizontal_walls is None:
            self.horizontal_walls = (1 << (width * (height - 1))) - 1
        else:
            self.horizontal_walls = horizontal_walls

    @classmethod
    def from_grid(cls, grid: MazeGrid) -> "_MutableMaze":
        return cls(
            width=grid.width,
            height=grid.height,
            vertical_walls=grid._walls.vertical_walls,
            horizontal_walls=grid._walls.horizontal_walls,
        )

    def has_vertical_wall(self, x: int, y: int) -> bool:
        bit_index = y * (self.width - 1) + x
        return bool((self.vertical_walls >> bit_index) & 1)

    def has_horizontal_wall(self, x: int, y: int) -> bool:
        bit_index = y * self.width + x
        return bool((self.horizontal_walls >> bit_index) & 1)

    def open_vertical(self, x: int, y: int) -> bool:
        bit_index = y * (self.width - 1) + x
        if not ((self.vertical_walls >> bit_index) & 1):
            return False
        self.vertical_walls &= ~(1 << bit_index)
        return True

    def open_horizontal(self, x: int, y: int) -> bool:
        bit_index = y * self.width + x
        if not ((self.horizontal_walls >> bit_index) & 1):
            return False
        self.horizontal_walls &= ~(1 << bit_index)
        return True

    def open_between_indices(self, idx_a: int, idx_b: int) -> bool:
        ax, ay = idx_a % self.width, idx_a // self.width
        bx, by = idx_b % self.width, idx_b // self.width
        if ax == bx:
            if ay + 1 == by:
                return self.open_horizontal(ax, ay)
            if by + 1 == ay:
                return self.open_horizontal(ax, by)
        elif ay == by:
            if ax + 1 == bx:
                return self.open_vertical(ax, ay)
            if bx + 1 == ax:
                return self.open_vertical(bx, ay)
        raise ValueError(f"Cells ({ax}, {ay}) and ({bx}, {by}) are not adjacent")

    def open_between_positions(self, a: Position, b: Position) -> bool:
        if not (0 <= a.x < self.width and 0 <= a.y < self.height):
            raise ValueError(f"Position {a} is outside {self.width}x{self.height}")
        if not (0 <= b.x < self.width and 0 <= b.y < self.height):
            raise ValueError(f"Position {b} is outside {self.width}x{self.height}")
        return self.open_between_indices(a.y * self.width + a.x, b.y * self.width + b.x)

    def closed_internal_edges(self) -> list[tuple[int, int]]:
        """Return all closed internal edges (u_idx, v_idx) in deterministic order."""
        edges: list[tuple[int, int]] = []
        for y in range(self.height):
            row_base = y * self.width
            for x in range(self.width):
                idx = row_base + x
                if x + 1 < self.width and self.has_vertical_wall(x, y):
                    edges.append((idx, idx + 1))
                if y + 1 < self.height and self.has_horizontal_wall(x, y):
                    edges.append((idx, idx + self.width))
        return edges

    def build_adjacency(self) -> list[list[int]]:
        """Build deterministic adjacency list in (UP, DOWN, LEFT, RIGHT) order."""
        n_cells = self.width * self.height
        adj: list[list[int]] = [[] for _ in range(n_cells)]
        for y in range(self.height):
            row_base = y * self.width
            for x in range(self.width):
                idx = row_base + x
                neighbors = adj[idx]
                if y > 0 and not self.has_horizontal_wall(x, y - 1):
                    neighbors.append(idx - self.width)
                if y + 1 < self.height and not self.has_horizontal_wall(x, y):
                    neighbors.append(idx + self.width)
                if x > 0 and not self.has_vertical_wall(x - 1, y):
                    neighbors.append(idx - 1)
                if x + 1 < self.width and not self.has_vertical_wall(x, y):
                    neighbors.append(idx + 1)
        return adj

    def to_bit_matrix(self) -> _BitMatrix:
        return _BitMatrix(
            width=self.width,
            height=self.height,
            vertical_walls=self.vertical_walls,
            horizontal_walls=self.horizontal_walls,
        )


def _compute_shortest_path_length(grid: MazeGrid) -> int | None:
    """Return BFS shortest path length from start_pos to exit_pos, or None if unreachable."""
    maze = _MutableMaze.from_grid(grid)
    adj = maze.build_adjacency()
    start_idx = grid.start_pos.y * grid.width + grid.start_pos.x
    exit_idx = grid.exit_pos.y * grid.width + grid.exit_pos.x
    return _bfs_distance(adj, start_idx, exit_idx)


def _bfs_distance(adj: list[list[int]], start_idx: int, exit_idx: int) -> int | None:
    if start_idx == exit_idx:
        return 0
    dist = [-1] * len(adj)
    dist[start_idx] = 0
    queue: deque[int] = deque([start_idx])
    while queue:
        cur = queue.popleft()
        next_dist = dist[cur] + 1
        for nxt in adj[cur]:
            if dist[nxt] == -1:
                if nxt == exit_idx:
                    return next_dist
                dist[nxt] = next_dist
                queue.append(nxt)
    return None


def _bfs_reachable_count(adj: list[list[int]], start_idx: int) -> int:
    visited = bytearray(len(adj))
    visited[start_idx] = 1
    queue: deque[int] = deque([start_idx])
    count = 1
    while queue:
        cur = queue.popleft()
        for nxt in adj[cur]:
            if not visited[nxt]:
                visited[nxt] = 1
                count += 1
                queue.append(nxt)
    return count


def _check_two_edge_disjoint_routes(
    adj: list[list[int]],
    start_idx: int,
    exit_idx: int,
) -> tuple[bool, bytearray | None, tuple[int, int] | None]:
    """Check whether flow(start -> exit) >= 2 via two Edmonds-Karp BFS passes.

    For undirected passages {u, v}, initial directed capacities are cap(u, v) = 1 and
    cap(v, u) = 1. After augmenting 1 unit along an s-t path, residual capacities become
    res(u, v) = 0 and res(v, u) = 2, which is exact for unit-capacity undirected max-flow.

    Returns:
        (has_two_routes, reachable_in_second_bfs, bridge_on_cut)
    """
    n_cells = len(adj)
    # residual capacity per edge stored as dicts over small degree (<= 4) nodes
    residual: list[dict[int, int]] = [{nxt: 1 for nxt in adj[u]} for u in range(n_cells)]

    # Pass 1: shortest augmenting path
    parent = [-1] * n_cells
    parent[start_idx] = start_idx
    queue: deque[int] = deque([start_idx])
    found = False
    while queue and not found:
        cur = queue.popleft()
        for nxt in adj[cur]:
            if parent[nxt] == -1 and residual[cur][nxt] > 0:
                parent[nxt] = cur
                if nxt == exit_idx:
                    found = True
                    break
                queue.append(nxt)

    if not found:
        visited = bytearray(n_cells)
        visited[start_idx] = 1
        return False, visited, None

    path_edges: list[tuple[int, int]] = []
    v = exit_idx
    while v != start_idx:
        u = parent[v]
        residual[u][v] -= 1
        residual[v][u] += 1
        path_edges.append((u, v))
        v = u

    # Pass 2: second augmenting path in residual graph
    visited = bytearray(n_cells)
    visited[start_idx] = 1
    queue = deque([start_idx])
    while queue:
        cur = queue.popleft()
        for nxt in adj[cur]:
            if not visited[nxt] and residual[cur][nxt] > 0:
                visited[nxt] = 1
                if nxt == exit_idx:
                    return True, None, None
                queue.append(nxt)

    # Cut (R, V \ R) has capacity 1: find the unique saturated bridge crossing it
    bridge: tuple[int, int] | None = None
    for u, v in reversed(path_edges):
        if visited[u] and not visited[v]:
            bridge = (u, v)
            break

    return False, visited, bridge


class MazeGenerator:
    """Deterministic procedural maze generator with guaranteed connectivity and 2+ routes."""

    def __init__(self, config: MatchConfig | None = None) -> None:
        self._config = config or MatchConfig()
        self.last_used_fallback: bool = False

    def generate(
        self,
        level: DifficultyLevel,
        seed: int,
        config: MatchConfig | None = None,
    ) -> MazeGrid:
        """Generate a deterministic, connected MazeGrid with >= 2 edge-disjoint routes."""
        cfg = config or self._config
        width, height = cfg.size_for(level)
        if width < 2 or height < 2:
            raise ValueError(
                f"Maze dimensions for {level.value} must be at least 2x2, got ({width}, {height})"
            )

        rng = random.Random(seed)
        corners = (
            Position(x=0, y=0),
            Position(x=width - 1, y=0),
            Position(x=0, y=height - 1),
            Position(x=width - 1, y=height - 1),
        )
        start_pos = rng.choice(corners)

        maze = _MutableMaze(width=width, height=height)
        self._carve_spanning_tree_dfs(maze, start_pos, rng)
        self._add_loop_passages(maze, cfg.loop_factor, rng)

        exit_pos = self._choose_exit_pos(maze, start_pos, rng)

        grid = MazeGrid(
            width=width,
            height=height,
            start_pos=start_pos,
            exit_pos=exit_pos,
            _walls=maze.to_bit_matrix(),
        )
        if not self.ensure_connectivity(grid):
            raise RuntimeError("Spanning tree maze failed connectivity verification")

        grid = self.ensure_multiple_routes(grid, rng=rng)
        return grid

    def ensure_connectivity(self, grid: MazeGrid) -> bool:
        """Return True iff every cell in the maze is reachable from grid.start_pos."""
        maze = _MutableMaze.from_grid(grid)
        adj = maze.build_adjacency()
        start_idx = grid.start_pos.y * grid.width + grid.start_pos.x
        return _bfs_reachable_count(adj, start_idx) == grid.width * grid.height

    def has_multiple_routes(self, grid: MazeGrid) -> bool:
        """Return True iff >= 2 edge-disjoint paths exist from start_pos to exit_pos."""
        maze = _MutableMaze.from_grid(grid)
        adj = maze.build_adjacency()
        start_idx = grid.start_pos.y * grid.width + grid.start_pos.x
        exit_idx = grid.exit_pos.y * grid.width + grid.exit_pos.x
        has_two, _, _ = _check_two_edge_disjoint_routes(adj, start_idx, exit_idx)
        return has_two

    def ensure_multiple_routes(
        self,
        grid: MazeGrid,
        rng: random.Random | None = None,
    ) -> MazeGrid:
        """Verify and repair the maze so at least 2 edge-disjoint routes start->exit exist."""
        maze = _MutableMaze.from_grid(grid)
        adj = maze.build_adjacency()
        start_idx = grid.start_pos.y * grid.width + grid.start_pos.x
        exit_idx = grid.exit_pos.y * grid.width + grid.exit_pos.x

        local_rng = rng if rng is not None else random.Random(0)
        max_attempts = max(1, grid.width * grid.height * MAX_ROUTE_REPAIR_ATTEMPTS_MULTIPLIER)
        modified = False

        for _ in range(max_attempts):
            has_two, reachable, bridge = _check_two_edge_disjoint_routes(adj, start_idx, exit_idx)
            if has_two:
                self.last_used_fallback = False
                if not modified:
                    return grid
                return MazeGrid(
                    width=grid.width,
                    height=grid.height,
                    start_pos=grid.start_pos,
                    exit_pos=grid.exit_pos,
                    _walls=maze.to_bit_matrix(),
                )

            assert reachable is not None
            if bridge is None:
                # Disconnected fallback: break out immediately to deterministic edge routes
                break

            candidate = self._pick_bypass_wall(maze, reachable, bridge, local_rng)
            if candidate is None:
                break

            u, v = candidate
            maze.open_between_indices(u, v)
            adj[u].append(v)
            adj[v].append(u)
            modified = True

        self._apply_deterministic_fallback_routes(maze, grid.start_pos, grid.exit_pos)
        self.last_used_fallback = True
        return MazeGrid(
            width=grid.width,
            height=grid.height,
            start_pos=grid.start_pos,
            exit_pos=grid.exit_pos,
            _walls=maze.to_bit_matrix(),
        )

    def _carve_spanning_tree_dfs(
        self,
        maze: _MutableMaze,
        start_pos: Position,
        rng: random.Random,
    ) -> None:
        width, height = maze.width, maze.height
        n_cells = width * height
        visited = bytearray(n_cells)
        start_idx = start_pos.y * width + start_pos.x
        visited[start_idx] = 1
        stack: list[int] = [start_idx]
        dirs = list(_DIRECTIONS)

        while stack:
            cur = stack[-1]
            cx, cy = cur % width, cur // width
            rng.shuffle(dirs)
            carved = False
            for direction in dirs:
                dx, dy = _DIRECTION_DELTAS[direction]
                nx, ny = cx + dx, cy + dy
                if 0 <= nx < width and 0 <= ny < height:
                    nxt = ny * width + nx
                    if not visited[nxt]:
                        maze.open_between_indices(cur, nxt)
                        visited[nxt] = 1
                        stack.append(nxt)
                        carved = True
                        break
            if not carved:
                stack.pop()

    def _add_loop_passages(
        self,
        maze: _MutableMaze,
        loop_factor: float,
        rng: random.Random,
    ) -> None:
        target_loops = round(loop_factor * maze.width * maze.height)
        if target_loops <= 0:
            return
        closed_edges = maze.closed_internal_edges()
        if not closed_edges:
            return
        rng.shuffle(closed_edges)
        for u, v in closed_edges[:target_loops]:
            maze.open_between_indices(u, v)

    def _choose_exit_pos(
        self,
        maze: _MutableMaze,
        start_pos: Position,
        rng: random.Random,
    ) -> Position:
        width, height = maze.width, maze.height
        max_manhattan = (width - 1) + (height - 1)
        min_dist = max(1, math.ceil(MIN_EXIT_MANHATTAN_RATIO * max_manhattan))

        adj = maze.build_adjacency()
        start_idx = start_pos.y * width + start_pos.x
        bfs_dist = [-1] * (width * height)
        bfs_dist[start_idx] = 0
        queue: deque[int] = deque([start_idx])
        while queue:
            cur = queue.popleft()
            next_d = bfs_dist[cur] + 1
            for nxt in adj[cur]:
                if bfs_dist[nxt] == -1:
                    bfs_dist[nxt] = next_d
                    queue.append(nxt)

        candidates: list[tuple[int, int, int]] = []
        for y in range(height):
            for x in range(width):
                if abs(x - start_pos.x) + abs(y - start_pos.y) >= min_dist:
                    idx = y * width + x
                    candidates.append((-bfs_dist[idx], y, x))

        if not candidates:
            return Position(x=width - 1 - start_pos.x, y=height - 1 - start_pos.y)

        candidates.sort()
        max_bfs_neg = candidates[0][0]
        farthest_pool = [c for c in candidates if c[0] == max_bfs_neg]
        _, ey, ex = rng.choice(farthest_pool)
        return Position(x=ex, y=ey)

    def _pick_bypass_wall(
        self,
        maze: _MutableMaze,
        reachable: bytearray,
        bridge: tuple[int, int],
        rng: random.Random,
    ) -> tuple[int, int] | None:
        """Select a closed wall crossing cut (reachable, unreachable) closest to bridge."""
        width, height = maze.width, maze.height
        bu, bv = bridge
        bux, buy = bu % width, bu // width
        bvx, bvy = bv % width, bv // width
        mid_x2 = bux + bvx
        mid_y2 = buy + bvy

        best_dist: int | None = None
        best_edges: list[tuple[int, int]] = []

        for y in range(height):
            row_base = y * width
            for x in range(width):
                idx = row_base + x
                if x + 1 < width and maze.has_vertical_wall(x, y):
                    nxt = idx + 1
                    if reachable[idx] != reachable[nxt]:
                        edge_x2 = 2 * x + 1
                        edge_y2 = 2 * y
                        dist = abs(edge_x2 - mid_x2) + abs(edge_y2 - mid_y2)
                        if best_dist is None or dist < best_dist:
                            best_dist = dist
                            best_edges = [(idx, nxt)]
                        elif dist == best_dist:
                            best_edges.append((idx, nxt))
                if y + 1 < height and maze.has_horizontal_wall(x, y):
                    nxt = idx + width
                    if reachable[idx] != reachable[nxt]:
                        edge_x2 = 2 * x
                        edge_y2 = 2 * y + 1
                        dist = abs(edge_x2 - mid_x2) + abs(edge_y2 - mid_y2)
                        if best_dist is None or dist < best_dist:
                            best_dist = dist
                            best_edges = [(idx, nxt)]
                        elif dist == best_dist:
                            best_edges.append((idx, nxt))

        if not best_edges:
            return None
        return rng.choice(best_edges)

    def _apply_deterministic_fallback_routes(
        self,
        maze: _MutableMaze,
        start_pos: Position,
        exit_pos: Position,
    ) -> None:
        """Carve two guaranteed edge-disjoint orthogonal routes between start and exit."""
        width, height = maze.width, maze.height
        sx, sy = start_pos.x, start_pos.y
        ex, ey = exit_pos.x, exit_pos.y

        def open_line(x0: int, y0: int, x1: int, y1: int) -> None:
            cx, cy = x0, y0
            while cx != x1:
                nx = cx + (1 if x1 > cx else -1)
                maze.open_between_indices(cy * width + cx, cy * width + nx)
                cx = nx
            while cy != y1:
                ny = cy + (1 if y1 > cy else -1)
                maze.open_between_indices(cy * width + cx, ny * width + cx)
                cy = ny

        if sx != ex and sy != ey:
            # L-path 1: horizontal then vertical
            open_line(sx, sy, ex, sy)
            open_line(ex, sy, ex, ey)
            # L-path 2: vertical then horizontal
            open_line(sx, sy, sx, ey)
            open_line(sx, ey, ex, ey)
        elif sx == ex:
            # Same column: direct line + detoured parallel column
            open_line(sx, sy, ex, ey)
            alt_x = sx + 1 if sx + 1 < width else sx - 1
            open_line(sx, sy, alt_x, sy)
            open_line(alt_x, sy, alt_x, ey)
            open_line(alt_x, ey, ex, ey)
        else:
            # Same row: direct line + detoured parallel row
            open_line(sx, sy, ex, ey)
            alt_y = sy + 1 if sy + 1 < height else sy - 1
            open_line(sx, sy, sx, alt_y)
            open_line(sx, alt_y, ex, alt_y)
            open_line(ex, alt_y, ex, ey)
