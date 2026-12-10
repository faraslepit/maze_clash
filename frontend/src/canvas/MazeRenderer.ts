import { DESIGN_COLORS } from '../constants/game';
import { cellKey } from '../state/matchMemory';
import type { CellDTO, Position } from '../types/contracts';
import {
  buildWallPolyline,
  canonicalEdge,
  canonicalEdgeKey,
  memoryDotPosition,
  type CanonicalEdge,
  type WallSide,
} from './geometry';

export interface RenderMazeInput {
  mazeWidth: number;
  mazeHeight: number;
  cellSize: number;
  dpr: number;
  visionRadius: number;
  position: Position;
  opponentPos: Position | null;
  visibleCells: readonly CellDTO[];
  memoryCells: ReadonlyMap<string, CellDTO>;
}

const WALL_SIDES: readonly { side: WallSide; prop: keyof CellDTO }[] = [
  { side: 'up', prop: 'wall_up' },
  { side: 'down', prop: 'wall_down' },
  { side: 'left', prop: 'wall_left' },
  { side: 'right', prop: 'wall_right' },
];

export type OffscreenCanvasFactory = (
  widthPx: number,
  heightPx: number,
) => HTMLCanvasElement | null;

function defaultOffscreenFactory(widthPx: number, heightPx: number): HTMLCanvasElement | null {
  if (typeof document === 'undefined') {
    return null;
  }
  const canvas = document.createElement('canvas');
  canvas.width = widthPx;
  canvas.height = heightPx;
  return canvas;
}

function drawWallPolylines(
  ctx: CanvasRenderingContext2D,
  edges: ReadonlyMap<string, CanonicalEdge>,
  cellSize: number,
  strokeStyle: string,
  lineWidth: number,
): void {
  if (edges.size === 0) {
    return;
  }
  ctx.save();
  ctx.imageSmoothingEnabled = true;
  ctx.strokeStyle = strokeStyle;
  ctx.lineWidth = lineWidth;
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';

  ctx.beginPath();
  for (const edge of edges.values()) {
    const pts = buildWallPolyline(edge, cellSize);
    ctx.moveTo(pts[0].x, pts[0].y);
    for (let i = 1; i < pts.length; i += 1) {
      ctx.lineTo(pts[i].x, pts[i].y);
    }
  }
  ctx.stroke();
  ctx.restore();
}

function drawExitPortal(
  ctx: CanvasRenderingContext2D,
  cellX: number,
  cellY: number,
  cellSize: number,
  strokeColor: string,
): void {
  const outerPad = Math.max(3, cellSize * 0.16);
  const innerPad = Math.max(6, cellSize * 0.31);
  const x = cellX * cellSize;
  const y = cellY * cellSize;

  ctx.save();
  ctx.strokeStyle = strokeColor;
  ctx.lineWidth = 1.5;
  ctx.strokeRect(
    x + outerPad,
    y + outerPad,
    Math.max(2, cellSize - outerPad * 2),
    Math.max(2, cellSize - outerPad * 2),
  );
  ctx.strokeRect(
    x + innerPad,
    y + innerPad,
    Math.max(2, cellSize - innerPad * 2),
    Math.max(2, cellSize - innerPad * 2),
  );
  ctx.restore();
}

/**
 * 2D-рендерер лабиринта (DESIGN.md, Шаг 4.5).
 * Статичные слои (туман, память, видимая зона, стены, выход) кэшируются в offscreen-canvas
 * и перерисовываются только при изменении состояния или геометрии.
 */
export class MazeRenderer {
  private readonly offscreenFactory: OffscreenCanvasFactory;
  private offscreenCanvas: HTMLCanvasElement | null = null;
  private cachedSignature: string | null = null;

  constructor(offscreenFactory: OffscreenCanvasFactory = defaultOffscreenFactory) {
    this.offscreenFactory = offscreenFactory;
  }

  invalidateCache(): void {
    this.cachedSignature = null;
  }

  render(ctx: CanvasRenderingContext2D, input: RenderMazeInput): void {
    const {
      mazeWidth,
      mazeHeight,
      cellSize,
      dpr,
      position,
      opponentPos,
    } = input;

    const logicalWidth = mazeWidth * cellSize;
    const logicalHeight = mazeHeight * cellSize;
    const pixelWidth = Math.max(1, Math.round(logicalWidth * dpr));
    const pixelHeight = Math.max(1, Math.round(logicalHeight * dpr));

    const signature = this.buildStaticSignature(input, pixelWidth, pixelHeight);
    let renderedFromOffscreen = false;

    if (this.cachedSignature !== signature || !this.offscreenCanvas) {
      const offscreen = this.ensureOffscreen(pixelWidth, pixelHeight);
      const offCtx = offscreen ? offscreen.getContext('2d') : null;
      if (offscreen && offCtx) {
        offCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
        this.drawStaticLayers(offCtx, input, logicalWidth, logicalHeight);
        this.cachedSignature = signature;
        renderedFromOffscreen = true;
      } else {
        // Fallback (например, в jsdom без реального offscreen 2d контекста)
        ctx.save();
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        this.drawStaticLayers(ctx, input, logicalWidth, logicalHeight);
        ctx.restore();
        this.cachedSignature = signature;
      }
    } else {
      renderedFromOffscreen = true;
    }

    if (renderedFromOffscreen && this.offscreenCanvas) {
      ctx.save();
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, pixelWidth, pixelHeight);
      ctx.drawImage(this.offscreenCanvas, 0, 0);
      ctx.restore();
    }

    ctx.save();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.drawDynamicMarkers(ctx, cellSize, position, opponentPos);
    ctx.restore();
  }

  private ensureOffscreen(pixelWidth: number, pixelHeight: number): HTMLCanvasElement | null {
    if (!this.offscreenCanvas) {
      this.offscreenCanvas = this.offscreenFactory(pixelWidth, pixelHeight);
    } else if (
      this.offscreenCanvas.width !== pixelWidth ||
      this.offscreenCanvas.height !== pixelHeight
    ) {
      this.offscreenCanvas.width = pixelWidth;
      this.offscreenCanvas.height = pixelHeight;
    }
    return this.offscreenCanvas;
  }

  private buildStaticSignature(
    input: RenderMazeInput,
    pixelWidth: number,
    pixelHeight: number,
  ): string {
    const visibleSig = input.visibleCells
      .map((c) => `${c.x},${c.y},${c.is_exit ? 1 : 0}`)
      .join(';');
    return [
      pixelWidth,
      pixelHeight,
      input.cellSize,
      input.visionRadius,
      input.position.x,
      input.position.y,
      input.memoryCells.size,
      visibleSig,
    ].join('|');
  }

  private drawStaticLayers(
    ctx: CanvasRenderingContext2D,
    input: RenderMazeInput,
    logicalWidth: number,
    logicalHeight: number,
  ): void {
    const { mazeWidth, mazeHeight, cellSize, visionRadius, position, visibleCells, memoryCells } =
      input;

    // Слой 0: Туман войны (фон + диагональная штриховка #1A1A1D под 45°)
    ctx.fillStyle = DESIGN_COLORS.FOG_BG;
    ctx.fillRect(0, 0, logicalWidth, logicalHeight);

    ctx.save();
    ctx.strokeStyle = DESIGN_COLORS.FOG_HATCH;
    ctx.lineWidth = 1;
    ctx.beginPath();
    const step = 6;
    for (let offset = -logicalHeight; offset < logicalWidth + logicalHeight; offset += step) {
      ctx.moveTo(offset, 0);
      ctx.lineTo(offset + logicalHeight, logicalHeight);
    }
    ctx.stroke();
    ctx.restore();

    const visibleKeys = new Set<string>();
    for (const cell of visibleCells) {
      visibleKeys.add(cellKey(cell.x, cell.y));
    }

    const visibleWalls = new Map<string, CanonicalEdge>();
    for (const cell of visibleCells) {
      for (const { side, prop } of WALL_SIDES) {
        if (cell[prop]) {
          const edge = canonicalEdge(cell.x, cell.y, side);
          visibleWalls.set(canonicalEdgeKey(edge), edge);
        }
      }
    }

    // Слой 1: Память карты (открытые ранее клетки вне текущей видимой зоны)
    const memoryWalls = new Map<string, CanonicalEdge>();
    for (const [key, cell] of memoryCells.entries()) {
      if (visibleKeys.has(key)) {
        continue;
      }
      const px = cell.x * cellSize;
      const py = cell.y * cellSize;
      ctx.fillStyle = DESIGN_COLORS.MEMORY_BG;
      ctx.fillRect(px, py, cellSize, cellSize);

      // Редкие детерминированные точки (фактура памяти карты)
      ctx.fillStyle = DESIGN_COLORS.MEMORY_DOT;
      const d1 = memoryDotPosition(cell.x, cell.y, 0, cellSize);
      const d2 = memoryDotPosition(cell.x, cell.y, 1, cellSize);
      ctx.fillRect(Math.round(d1.x), Math.round(d1.y), 1.5, 1.5);
      ctx.fillRect(Math.round(d2.x), Math.round(d2.y), 1.5, 1.5);

      if (cell.is_exit) {
        drawExitPortal(ctx, cell.x, cell.y, cellSize, DESIGN_COLORS.MEMORY_WALL);
      }

      for (const { side, prop } of WALL_SIDES) {
        if (cell[prop]) {
          const edge = canonicalEdge(cell.x, cell.y, side);
          const ek = canonicalEdgeKey(edge);
          if (!visibleWalls.has(ek)) {
            memoryWalls.set(ek, edge);
          }
        }
      }
    }

    drawWallPolylines(ctx, memoryWalls, cellSize, DESIGN_COLORS.MEMORY_WALL, 2);

    // Слой 2: Активная видимая зона
    for (const cell of visibleCells) {
      const px = cell.x * cellSize;
      const py = cell.y * cellSize;
      ctx.fillStyle = DESIGN_COLORS.VISIBLE_BG;
      ctx.fillRect(px, py, cellSize, cellSize);

      ctx.strokeStyle = DESIGN_COLORS.VISIBLE_GRID;
      ctx.lineWidth = 1;
      ctx.strokeRect(px + 0.5, py + 0.5, cellSize - 1, cellSize - 1);

      if (cell.is_exit) {
        drawExitPortal(ctx, cell.x, cell.y, cellSize, DESIGN_COLORS.TEXT_BONE);
      }
    }

    // Рамка окна видимости вокруг игрока (vision_radius по Чебышёву)
    if (visibleCells.length > 0) {
      const minX = Math.max(0, position.x - visionRadius);
      const minY = Math.max(0, position.y - visionRadius);
      const maxX = Math.min(mazeWidth - 1, position.x + visionRadius);
      const maxY = Math.min(mazeHeight - 1, position.y + visionRadius);
      ctx.save();
      ctx.strokeStyle = DESIGN_COLORS.VISIBLE_FRAME;
      ctx.lineWidth = 1.5;
      ctx.setLineDash([4, 3]);
      ctx.strokeRect(
        minX * cellSize + 0.5,
        minY * cellSize + 0.5,
        (maxX - minX + 1) * cellSize - 1,
        (maxY - minY + 1) * cellSize - 1,
      );
      ctx.restore();
    }

    // Слой 3: Живые стены видимой зоны (проходы остаются открытым полом #232327)
    drawWallPolylines(ctx, visibleWalls, cellSize, DESIGN_COLORS.VISIBLE_WALL, 2.5);
  }

  private drawDynamicMarkers(
    ctx: CanvasRenderingContext2D,
    cellSize: number,
    position: Position,
    opponentPos: Position | null,
  ): void {
    const sameCell =
      opponentPos !== null &&
      opponentPos.x === position.x &&
      opponentPos.y === position.y;

    const shift = sameCell ? cellSize * 0.16 : 0;

    // Соперник: приглушённый ржаво-красный ромб (только если в зоне видимости)
    if (opponentPos !== null) {
      const cx = (opponentPos.x + 0.5) * cellSize + shift;
      const cy = (opponentPos.y + 0.5) * cellSize + shift;
      const radius = Math.max(4, cellSize * (sameCell ? 0.24 : 0.3));

      ctx.save();
      ctx.fillStyle = DESIGN_COLORS.PLAYER_OPPONENT;
      ctx.strokeStyle = DESIGN_COLORS.BG_VOID;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(cx, cy - radius);
      ctx.lineTo(cx + radius, cy);
      ctx.lineTo(cx, cy + radius);
      ctx.lineTo(cx - radius, cy);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    }

    // Игрок: костяно-белый квадрат
    const selfCx = (position.x + 0.5) * cellSize - shift;
    const selfCy = (position.y + 0.5) * cellSize - shift;
    const half = Math.max(4, cellSize * (sameCell ? 0.22 : 0.28));

    ctx.save();
    ctx.fillStyle = DESIGN_COLORS.PLAYER_SELF;
    ctx.strokeStyle = DESIGN_COLORS.BG_VOID;
    ctx.lineWidth = 1.5;
    ctx.fillRect(selfCx - half, selfCy - half, half * 2, half * 2);
    ctx.strokeRect(selfCx - half, selfCy - half, half * 2, half * 2);
    ctx.restore();
  }
}
