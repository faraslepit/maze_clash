import { describe, expect, it } from 'vitest';
import {
  buildWallPolyline,
  canonicalEdge,
  canonicalEdgeKey,
  computeCellSize,
  edgeVertexOffset,
} from '../canvas/geometry';
import {
  cellKey,
  computeRemainingSeconds,
  initMemoryFromState,
  mergeVisibleCells,
} from '../state/matchMemory';
import type { CellDTO, MatchStateDTO } from '../types/contracts';

function makeCell(x: number, y: number, overrides: Partial<CellDTO> = {}): CellDTO {
  return {
    x,
    y,
    wall_up: false,
    wall_down: false,
    wall_left: false,
    wall_right: false,
    is_exit: false,
    ...overrides,
  };
}

describe('matchMemory pure functions', () => {
  it('merges visible_cells into Map across turns and replaces memory on reconnect/start', () => {
    const startState: MatchStateDTO = {
      match_id: 'm-1',
      position: { x: 0, y: 0 },
      opponent_pos: null,
      visible_cells: [makeCell(0, 0), makeCell(1, 0)],
      discovered_cells: [makeCell(0, 0), makeCell(1, 0)],
      maze_width: 14,
      maze_height: 14,
      vision_radius: 2,
      turn_number: 1,
      turn_deadline_utc: '2026-12-09T00:00:15Z',
      waiting_for_opponent: false,
      status: 'RUNNING',
    };

    const mem1 = initMemoryFromState(startState);
    expect(mem1.size).toBe(2);

    const mem2 = mergeVisibleCells(mem1, [
      makeCell(1, 0),
      makeCell(2, 0, { is_exit: true }),
    ]);
    expect(mem2.size).toBe(3);
    expect(mem1.size).toBe(2); // Не мутирует исходный Map
    expect(mem2.get(cellKey(2, 0))?.is_exit).toBe(true);

    // На player.reconnected память полностью заменяется серверной
    const reconnectState: MatchStateDTO = {
      ...startState,
      position: { x: 5, y: 5 },
      visible_cells: [makeCell(5, 5)],
      discovered_cells: [makeCell(5, 5), makeCell(4, 5)],
    };
    const memReset = initMemoryFromState(reconnectState);
    expect(memReset.size).toBe(2);
    expect(memReset.has(cellKey(0, 0))).toBe(false);
    expect(memReset.has(cellKey(4, 5))).toBe(true);
  });

  it('clamps remaining seconds between 0 and maxSec', () => {
    const now = Date.parse('2026-12-09T00:00:10.000Z');
    expect(computeRemainingSeconds('2026-12-09T00:00:22.000Z', now, 15)).toBe(12);
    expect(computeRemainingSeconds('2026-12-09T00:00:50.000Z', now, 15)).toBe(15);
    expect(computeRemainingSeconds('2026-12-09T00:00:05.000Z', now, 15)).toBe(0);
    expect(computeRemainingSeconds('not-a-date', now, 15)).toBe(0);
  });
});

describe('canvas geometry pure functions', () => {
  it('computes identical canonical edge and vertex jitter from both sides of a shared wall', () => {
    const rightOfLeftCell = canonicalEdge(3, 4, 'right');
    const leftOfRightCell = canonicalEdge(4, 4, 'left');
    expect(canonicalEdgeKey(rightOfLeftCell)).toBe(canonicalEdgeKey(leftOfRightCell));

    const bottomOfTopCell = canonicalEdge(2, 7, 'down');
    const topOfBottomCell = canonicalEdge(2, 8, 'up');
    expect(canonicalEdgeKey(bottomOfTopCell)).toBe(canonicalEdgeKey(topOfBottomCell));

    const o1a = edgeVertexOffset(rightOfLeftCell, 1);
    const o1b = edgeVertexOffset(leftOfRightCell, 1);
    expect(o1a).toBe(o1b);
    expect(Math.abs(o1a)).toBeLessThanOrEqual(1.5);

    const polyA = buildWallPolyline(bottomOfTopCell, 25);
    const polyB = buildWallPolyline(topOfBottomCell, 25);
    expect(polyA).toEqual(polyB);
    expect(polyA).toHaveLength(4);
  });

  it('computes cell size so 24x24 maze fits inside 1280x720 bounds without scrolling', () => {
    const cell24 = computeCellSize(24, 24, 586, 586);
    expect(cell24).toBe(24);
    expect(cell24 * 24).toBeLessThanOrEqual(586);

    const cell14 = computeCellSize(14, 14, 586, 586);
    expect(cell14).toBe(41);
    expect(cell14 * 14).toBeLessThanOrEqual(586);
  });
});
