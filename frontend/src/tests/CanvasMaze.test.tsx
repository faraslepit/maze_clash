import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { CanvasMaze } from '../canvas/CanvasMaze';
import { MazeRenderer } from '../canvas/MazeRenderer';
import { DESIGN_COLORS } from '../constants/game';
import { cellKey } from '../state/matchMemory';
import type { CellDTO } from '../types/contracts';

interface MockCtxRecorder {
  fillStyles: string[];
  strokeStyles: string[];
  fillRectCalls: Array<[number, number, number, number]>;
  strokeRectCalls: Array<[number, number, number, number]>;
  drawImageCount: number;
  ctx: CanvasRenderingContext2D;
}

function createMockCtx(): MockCtxRecorder {
  const fillStyles: string[] = [];
  const strokeStyles: string[] = [];
  const fillRectCalls: Array<[number, number, number, number]> = [];
  const strokeRectCalls: Array<[number, number, number, number]> = [];
  let currentFill = '';
  let currentStroke = '';
  let drawImageCount = 0;

  const ctx = {
    imageSmoothingEnabled: false,
    lineWidth: 1,
    lineCap: 'butt',
    lineJoin: 'miter',
    set fillStyle(val: string) {
      currentFill = val;
      fillStyles.push(val);
    },
    get fillStyle() {
      return currentFill;
    },
    set strokeStyle(val: string) {
      currentStroke = val;
      strokeStyles.push(val);
    },
    get strokeStyle() {
      return currentStroke;
    },
    save: vi.fn(),
    restore: vi.fn(),
    setTransform: vi.fn(),
    setLineDash: vi.fn(),
    clearRect: vi.fn(),
    fillRect: vi.fn((x: number, y: number, w: number, h: number) => {
      fillRectCalls.push([x, y, w, h]);
    }),
    strokeRect: vi.fn((x: number, y: number, w: number, h: number) => {
      strokeRectCalls.push([x, y, w, h]);
    }),
    beginPath: vi.fn(),
    closePath: vi.fn(),
    moveTo: vi.fn(),
    lineTo: vi.fn(),
    stroke: vi.fn(),
    fill: vi.fn(),
    drawImage: vi.fn(() => {
      drawImageCount += 1;
    }),
  } as unknown as CanvasRenderingContext2D;

  return {
    fillStyles,
    strokeStyles,
    fillRectCalls,
    strokeRectCalls,
    get drawImageCount() {
      return drawImageCount;
    },
    ctx,
  };
}

describe('CanvasMaze and MazeRenderer', () => {
  const visibleCells: CellDTO[] = [
    {
      x: 2,
      y: 2,
      wall_up: true,
      wall_down: false,
      wall_left: true,
      wall_right: false,
      is_exit: false,
    },
    {
      x: 3,
      y: 2,
      wall_up: true,
      wall_down: false,
      wall_left: false,
      wall_right: true,
      is_exit: true,
    },
  ];

  const memoryCells = new Map<string, CellDTO>([
    [
      cellKey(0, 0),
      {
        x: 0,
        y: 0,
        wall_up: true,
        wall_down: false,
        wall_left: true,
        wall_right: false,
        is_exit: false,
      },
    ],
    [cellKey(2, 2), visibleCells[0]],
    [cellKey(3, 2), visibleCells[1]],
  ]);

  it('renders fog, memory, visible zone, walls, exit and opponent marker only when opponent_pos is not null', () => {
    const mainMock = createMockCtx();
    const offscreenMock = createMockCtx();
    const fakeOffscreen = {
      width: 0,
      height: 0,
      getContext: vi.fn(() => offscreenMock.ctx),
    } as unknown as HTMLCanvasElement;

    const renderer = new MazeRenderer(() => fakeOffscreen);

    // 1) Без соперника
    renderer.render(mainMock.ctx, {
      mazeWidth: 6,
      mazeHeight: 6,
      cellSize: 25,
      dpr: 2,
      visionRadius: 2,
      position: { x: 2, y: 2 },
      opponentPos: null,
      visibleCells,
      memoryCells,
    });

    // Offscreen нарисовал все статичные слои
    expect(offscreenMock.fillStyles).toContain(DESIGN_COLORS.FOG_BG);
    expect(offscreenMock.strokeStyles).toContain(DESIGN_COLORS.FOG_HATCH);
    expect(offscreenMock.fillStyles).toContain(DESIGN_COLORS.MEMORY_BG);
    expect(offscreenMock.fillStyles).toContain(DESIGN_COLORS.MEMORY_DOT);
    expect(offscreenMock.strokeStyles).toContain(DESIGN_COLORS.MEMORY_WALL);
    expect(offscreenMock.fillStyles).toContain(DESIGN_COLORS.VISIBLE_BG);
    expect(offscreenMock.strokeStyles).toContain(DESIGN_COLORS.VISIBLE_GRID);
    expect(offscreenMock.strokeStyles).toContain(DESIGN_COLORS.VISIBLE_FRAME);
    expect(offscreenMock.strokeStyles).toContain(DESIGN_COLORS.VISIBLE_WALL);
    // Выход (двойной контур) нарисован костяным цветом
    expect(offscreenMock.strokeStyles).toContain(DESIGN_COLORS.TEXT_BONE);

    // Основной canvas получил 1:1 blit и маркер игрока, но НЕ маркер соперника
    expect(mainMock.drawImageCount).toBe(1);
    expect(mainMock.fillStyles).toContain(DESIGN_COLORS.PLAYER_SELF);
    expect(mainMock.fillStyles).not.toContain(DESIGN_COLORS.PLAYER_OPPONENT);

    // 2) Соперник появился в зоне видимости -> offscreen кэширован, но маркер соперника нарисован
    const offscreenDrawsBefore = offscreenMock.fillRectCalls.length;
    renderer.render(mainMock.ctx, {
      mazeWidth: 6,
      mazeHeight: 6,
      cellSize: 25,
      dpr: 2,
      visionRadius: 2,
      position: { x: 2, y: 2 },
      opponentPos: { x: 3, y: 2 },
      visibleCells,
      memoryCells,
    });

    expect(offscreenMock.fillRectCalls.length).toBe(offscreenDrawsBefore);
    expect(mainMock.drawImageCount).toBe(2);
    expect(mainMock.fillStyles).toContain(DESIGN_COLORS.PLAYER_OPPONENT);
  });

  it('mounts CanvasMaze component and renders via provided MazeRenderer', () => {
    const mainMock = createMockCtx();
    const getContextSpy = vi
      .spyOn(HTMLCanvasElement.prototype, 'getContext')
      .mockReturnValue(mainMock.ctx);

    const renderer = new MazeRenderer(() => null);
    const renderSpy = vi.spyOn(renderer, 'render');

    render(
      <CanvasMaze
        mazeWidth={14}
        mazeHeight={14}
        visionRadius={2}
        position={{ x: 1, y: 1 }}
        opponentPos={null}
        visibleCells={visibleCells}
        memoryCells={memoryCells}
        renderer={renderer}
      />,
    );

    expect(screen.getByRole('img', { name: /Игровое поле лабиринта 14 на 14/i })).toBeInTheDocument();
    expect(renderSpy).toHaveBeenCalledTimes(1);
    getContextSpy.mockRestore();
  });
});
