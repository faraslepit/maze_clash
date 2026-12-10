export type WallSide = 'up' | 'down' | 'left' | 'right';

export interface CanonicalEdge {
  orientation: 'H' | 'V';
  ex: number;
  ey: number;
}

export interface Point2D {
  x: number;
  y: number;
}

const MAX_JITTER_PX = 1.5;

/**
 * Приводит стену клетки (x, y, side) к каноническому ребру сетки.
 * Соседние клетки, разделяющие общую стену, получают одинаковый ключ.
 */
export function canonicalEdge(x: number, y: number, side: WallSide): CanonicalEdge {
  switch (side) {
    case 'up':
      return { orientation: 'H', ex: x, ey: y };
    case 'down':
      return { orientation: 'H', ex: x, ey: y + 1 };
    case 'left':
      return { orientation: 'V', ex: x, ey: y };
    case 'right':
      return { orientation: 'V', ex: x + 1, ey: y };
  }
}

export function canonicalEdgeKey(edge: CanonicalEdge): string {
  return `${edge.orientation}:${edge.ex}:${edge.ey}`;
}

function hashEdge32(edge: CanonicalEdge, segmentIndex: number): number {
  let h = 2166136261;
  const o = edge.orientation === 'H' ? 72 : 86;
  const values = [o, edge.ex, edge.ey, segmentIndex];
  for (const val of values) {
    h ^= val & 0xff;
    h = Math.imul(h, 16777619);
    h ^= (val >>> 8) & 0xff;
    h = Math.imul(h, 16777619);
  }
  h ^= h >>> 16;
  h = Math.imul(h, 0x85ebca6b);
  h ^= h >>> 13;
  h = Math.imul(h, 0xc2b2ae35);
  h ^= h >>> 16;
  return h >>> 0;
}

/**
 * Детерминированное смещение промежуточной вершины стены в диапазоне [-maxAmplitude, +maxAmplitude].
 * Гарантирует отсутствие дрожания между кадрами (без случайных чисел) и совпадение с обеих сторон стены.
 */
export function edgeVertexOffset(
  edge: CanonicalEdge,
  segmentIndex: number,
  maxAmplitude: number = MAX_JITTER_PX,
): number {
  const clampedAmp = Math.min(MAX_JITTER_PX, Math.max(0, maxAmplitude));
  if (clampedAmp === 0) {
    return 0;
  }
  const hashed = hashEdge32(edge, segmentIndex);
  const normalized = (hashed / 0xffffffff) * 2 - 1;
  return Number((normalized * clampedAmp).toFixed(3));
}

/**
 * Строит ломаную линию "живой" стены по каноническому ребру с 2 промежуточными вершинами.
 * Концы остаются на узлах сетки, чтобы углы стыковались без разрывов.
 */
export function buildWallPolyline(edge: CanonicalEdge, cellSize: number): Point2D[] {
  const maxAmp = Math.min(MAX_JITTER_PX, cellSize * 0.06);
  const o1 = edgeVertexOffset(edge, 1, maxAmp);
  const o2 = edgeVertexOffset(edge, 2, maxAmp);

  if (edge.orientation === 'H') {
    const y = edge.ey * cellSize;
    const x0 = edge.ex * cellSize;
    return [
      { x: x0, y },
      { x: x0 + cellSize * 0.33, y: y + o1 },
      { x: x0 + cellSize * 0.67, y: y + o2 },
      { x: x0 + cellSize, y },
    ];
  }

  const x = edge.ex * cellSize;
  const y0 = edge.ey * cellSize;
  return [
    { x, y: y0 },
    { x: x + o1, y: y0 + cellSize * 0.33 },
    { x: x + o2, y: y0 + cellSize * 0.67 },
    { x, y: y0 + cellSize },
  ];
}

/**
 * Вычисляет размер клетки (px), чтобы лабиринт до 24x24 полностью помещался
 * в доступной области экрана (1280x720 вместе с HUD) без прокрутки.
 */
export function computeCellSize(
  mazeWidth: number,
  mazeHeight: number,
  maxWidthPx: number,
  maxHeightPx: number,
): number {
  if (mazeWidth <= 0 || mazeHeight <= 0 || maxWidthPx <= 0 || maxHeightPx <= 0) {
    return 16;
  }
  const raw = Math.floor(Math.min(maxWidthPx / mazeWidth, maxHeightPx / mazeHeight));
  return Math.max(12, Math.min(44, raw));
}

/**
 * Детерминированный сдвиг декоративной точки в слое памяти карты.
 */
export function memoryDotPosition(
  x: number,
  y: number,
  dotIndex: number,
  cellSize: number,
): Point2D {
  const h1 = hashEdge32({ orientation: 'H', ex: x, ey: y }, dotIndex * 2 + 10);
  const h2 = hashEdge32({ orientation: 'V', ex: x, ey: y }, dotIndex * 2 + 11);
  const pad = Math.max(3, cellSize * 0.22);
  const span = Math.max(2, cellSize - pad * 2);
  return {
    x: x * cellSize + pad + (h1 / 0xffffffff) * span,
    y: y * cellSize + pad + (h2 / 0xffffffff) * span,
  };
}
