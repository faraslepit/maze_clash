import { useEffect, useMemo, useRef, useState } from 'react';
import type { CellDTO, Position } from '../types/contracts';
import { computeCellSize } from './geometry';
import { MazeRenderer } from './MazeRenderer';

export interface CanvasMazeProps {
  mazeWidth: number;
  mazeHeight: number;
  visionRadius: number;
  position: Position;
  opponentPos: Position | null;
  visibleCells: readonly CellDTO[];
  memoryCells: ReadonlyMap<string, CellDTO>;
  renderer?: MazeRenderer;
}

function computeStageBounds(): { maxWidth: number; maxHeight: number } {
  if (typeof window === 'undefined') {
    return { maxWidth: 580, maxHeight: 580 };
  }
  const availHeight = Math.max(320, window.innerHeight - 130);
  const availWidth = Math.max(320, window.innerWidth - 440);
  const square = Math.min(availWidth, availHeight, 620);
  return { maxWidth: square, maxHeight: square };
}

export function CanvasMaze({
  mazeWidth,
  mazeHeight,
  visionRadius,
  position,
  opponentPos,
  visibleCells,
  memoryCells,
  renderer: providedRenderer,
}: CanvasMazeProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const renderer = useMemo(
    () => providedRenderer ?? new MazeRenderer(),
    [providedRenderer],
  );

  const [bounds, setBounds] = useState(computeStageBounds);

  useEffect(() => {
    const handleResize = () => {
      setBounds(computeStageBounds());
    };
    window.addEventListener('resize', handleResize);
    return () => {
      window.removeEventListener('resize', handleResize);
    };
  }, []);

  const cellSize = computeCellSize(
    mazeWidth,
    mazeHeight,
    bounds.maxWidth,
    bounds.maxHeight,
  );
  const logicalWidth = mazeWidth * cellSize;
  const logicalHeight = mazeHeight * cellSize;
  const dpr = typeof window !== 'undefined' ? Math.max(1, window.devicePixelRatio || 1) : 1;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) {
      return;
    }

    const pixelWidth = Math.max(1, Math.round(logicalWidth * dpr));
    const pixelHeight = Math.max(1, Math.round(logicalHeight * dpr));
    if (canvas.width !== pixelWidth) {
      canvas.width = pixelWidth;
    }
    if (canvas.height !== pixelHeight) {
      canvas.height = pixelHeight;
    }

    const ctx = canvas.getContext('2d');
    if (!ctx) {
      return;
    }

    renderer.render(ctx, {
      mazeWidth,
      mazeHeight,
      cellSize,
      dpr,
      visionRadius,
      position,
      opponentPos,
      visibleCells,
      memoryCells,
    });
  }, [
    cellSize,
    dpr,
    logicalHeight,
    logicalWidth,
    mazeHeight,
    mazeWidth,
    memoryCells,
    opponentPos,
    position,
    renderer,
    visibleCells,
    visionRadius,
  ]);

  return (
    <div className="maze-stage">
      <canvas
        ref={canvasRef}
        className="maze-canvas"
        style={{ width: `${logicalWidth}px`, height: `${logicalHeight}px` }}
        aria-label={`Игровое поле лабиринта ${mazeWidth} на ${mazeHeight}`}
        role="img"
      />
    </div>
  );
}
