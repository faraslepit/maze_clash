import type { CellDTO, MatchStateDTO } from '../types/contracts';

export function cellKey(x: number, y: number): string {
  return `${x}:${y}`;
}

/**
 * Инициализирует или полностью заменяет клиентскую память карты при match.started и player.reconnected.
 * Сначала загружает discovered_cells (если переданы сервером), затем актуальные visible_cells.
 */
export function initMemoryFromState(state: MatchStateDTO): Map<string, CellDTO> {
  const memory = new Map<string, CellDTO>();
  if (state.discovered_cells) {
    for (const cell of state.discovered_cells) {
      memory.set(cellKey(cell.x, cell.y), cell);
    }
  }
  for (const cell of state.visible_cells) {
    memory.set(cellKey(cell.x, cell.y), cell);
  }
  return memory;
}

/**
 * Накапливает память карты слиянием visible_cells очередного turn.state в новый Map.
 */
export function mergeVisibleCells(
  prevMemory: ReadonlyMap<string, CellDTO>,
  visibleCells: readonly CellDTO[],
): Map<string, CellDTO> {
  const next = new Map<string, CellDTO>(prevMemory);
  for (const cell of visibleCells) {
    next.set(cellKey(cell.x, cell.y), cell);
  }
  return next;
}

/**
 * Вычисляет остаток времени (в секундах) до серверного UTC-дедлайна, зажатый в [0, maxSec].
 * Сервер остаётся источником истины; клиент использует значение только для индикации.
 */
export function computeRemainingSeconds(
  deadlineUtc: string,
  nowMs: number,
  maxSec: number,
): number {
  const deadlineMs = Date.parse(deadlineUtc);
  if (Number.isNaN(deadlineMs)) {
    return 0;
  }
  const diffSec = (deadlineMs - nowMs) / 1000;
  return Math.max(0, Math.min(maxSec, diffSec));
}
