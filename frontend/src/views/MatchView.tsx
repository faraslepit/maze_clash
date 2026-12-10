import { useEffect, useMemo, useRef, useState } from 'react';
import { useParams } from 'react-router-dom';
import { CanvasMaze } from '../canvas/CanvasMaze';
import { ComplaintModal } from '../components/ComplaintModal';
import { ConnectionBanner } from '../components/ConnectionBanner';
import {
  AlertIcon,
  ArrowDownIcon,
  ArrowLeftIcon,
  ArrowRightIcon,
  ArrowUpIcon,
  ExitMarkerIcon,
  InfoSquareIcon,
  OpponentMarkerIcon,
  SelfMarkerIcon,
} from '../components/Icons';
import { GAME_CONFIG, OUTCOME_COPY } from '../constants/game';
import { computeRemainingSeconds } from '../state/matchMemory';
import { useWsSession } from '../state/wsSessionContext';
import type { Direction } from '../types/contracts';

function mapKeyToDirection(event: KeyboardEvent): Direction | null {
  switch (event.code) {
    case 'ArrowUp':
    case 'KeyW':
      return 'UP';
    case 'ArrowDown':
    case 'KeyS':
      return 'DOWN';
    case 'ArrowLeft':
    case 'KeyA':
      return 'LEFT';
    case 'ArrowRight':
    case 'KeyD':
      return 'RIGHT';
  }
  switch (event.key.toLowerCase()) {
    case 'arrowup':
    case 'w':
      return 'UP';
    case 'arrowdown':
    case 's':
      return 'DOWN';
    case 'arrowleft':
    case 'a':
      return 'LEFT';
    case 'arrowright':
    case 'd':
      return 'RIGHT';
    default:
      return null;
  }
}

function isEditableElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  const tag = target.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
}

export function MatchView() {
  const { matchId: routeMatchId } = useParams<{ matchId: string }>();
  const {
    connectionStatus,
    connectionReason,
    reconnectAttempt,
    activeMatch,
    lastError,
    sendMove,
    reconnectNow,
    exitMatchView,
  } = useWsSession();

  const state = activeMatch?.state ?? null;
  const memory = activeMatch?.memory ?? null;
  const finishedResult = activeMatch?.finishedResult ?? null;
  const pauseDeadlineUtc = activeMatch?.pauseDeadlineUtc ?? null;
  const isWaitingForOpponent = Boolean(
    activeMatch && (activeMatch.turnSubmitted || state?.waiting_for_opponent),
  );
  const isPaused = state?.status === 'PAUSED';
  const isFinished = finishedResult !== null || state?.status === 'FINISHED';
  const canMove = Boolean(
    activeMatch &&
      state &&
      state.status === 'RUNNING' &&
      !isWaitingForOpponent &&
      !isFinished,
  );

  const [turnRemainingSec, setTurnRemainingSec] = useState<number>(() =>
    state
      ? computeRemainingSeconds(
          state.turn_deadline_utc,
          Date.now(),
          GAME_CONFIG.TURN_TIMEOUT_SEC,
        )
      : GAME_CONFIG.TURN_TIMEOUT_SEC,
  );
  const [pauseRemainingSec, setPauseRemainingSec] = useState<number>(() =>
    pauseDeadlineUtc
      ? computeRemainingSeconds(
          pauseDeadlineUtc,
          Date.now(),
          GAME_CONFIG.RECONNECT_TIMEOUT_SEC,
        )
      : GAME_CONFIG.RECONNECT_TIMEOUT_SEC,
  );

  const prevStatusRef = useRef(state?.status ?? null);
  const [isComplaintOpen, setIsComplaintOpen] = useState(false);
  const [complaintSubmitted, setComplaintSubmitted] = useState(false);

  useEffect(() => {
    setIsComplaintOpen(false);
    setComplaintSubmitted(false);
  }, [activeMatch?.matchId]);

  useEffect(() => {
    if (!state) {
      return;
    }

    const prevStatus = prevStatusRef.current;
    prevStatusRef.current = state.status;

    if (state.status === 'PAUSED') {
      // На паузе таймер хода замирает; обновляется только 30 с отсчёт переподключения.
      if (prevStatus !== 'PAUSED') {
        setTurnRemainingSec((prev) => prev);
      }
      const updatePause = () => {
        if (pauseDeadlineUtc) {
          setPauseRemainingSec(
            computeRemainingSeconds(
              pauseDeadlineUtc,
              Date.now(),
              GAME_CONFIG.RECONNECT_TIMEOUT_SEC,
            ),
          );
        }
      };
      updatePause();
      const timerId = window.setInterval(updatePause, 250);
      return () => {
        window.clearInterval(timerId);
      };
    }

    if (state.status !== 'RUNNING') {
      return;
    }

    const updateTurn = () => {
      setTurnRemainingSec(
        computeRemainingSeconds(
          state.turn_deadline_utc,
          Date.now(),
          GAME_CONFIG.TURN_TIMEOUT_SEC,
        ),
      );
    };
    updateTurn();
    const timerId = window.setInterval(updateTurn, 250);
    return () => {
      window.clearInterval(timerId);
    };
  }, [pauseDeadlineUtc, state]);

  useEffect(() => {
    if (!activeMatch || !canMove) {
      return;
    }
    const targetMatchId = activeMatch.matchId;

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.repeat) {
        return;
      }
      if (isEditableElement(event.target)) {
        return;
      }
      const direction = mapKeyToDirection(event);
      if (!direction) {
        return;
      }
      event.preventDefault();
      sendMove(targetMatchId, direction);
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [activeMatch, canMove, sendMove]);

  const discoveredExit = useMemo(() => {
    if (!memory) {
      return null;
    }
    for (const cell of memory.values()) {
      if (cell.is_exit) {
        return cell;
      }
    }
    return null;
  }, [memory]);

  if (!activeMatch || !state || !memory) {
    return (
      <section className="panel stub-card" aria-label="Матч">
        <span className="panel__corner panel__corner--tl" aria-hidden="true" />
        <span className="panel__corner panel__corner--tr" aria-hidden="true" />
        <span className="panel__corner panel__corner--bl" aria-hidden="true" />
        <span className="panel__corner panel__corner--br" aria-hidden="true" />

        <ConnectionBanner
          status={connectionStatus}
          reason={connectionReason}
          reconnectAttempt={reconnectAttempt}
          onReconnect={reconnectNow}
        />

        <h1 className="view-title">Матч</h1>
        <p className="view-subtitle">
          {connectionStatus === 'connecting' || connectionStatus === 'reconnecting'
            ? `Восстановление состояния матча ${routeMatchId ?? ''}...`
            : 'Активный матч не найден.'}
        </p>
        <div className="stub-card__actions">
          <button type="button" className="btn" onClick={exitMatchView}>
            В лобби
          </button>
        </div>
      </section>
    );
  }

  const statusLabel = isFinished
    ? 'Завершён'
    : isPaused
      ? 'Пауза'
      : isWaitingForOpponent
        ? 'Ожидание хода соперника'
        : 'Идёт';

  const statusHint = isFinished
    ? OUTCOME_COPY[finishedResult?.outcome ?? 'ABORTED'].title
    : isPaused
      ? `Матч приостановлен. Переподключение: ${Math.ceil(pauseRemainingSec)} с.`
      : isWaitingForOpponent
        ? 'Ход принят. Ожидание хода соперника.'
        : 'Сделайте ход (стрелки, WASD или кнопки).';

  const handleMoveClick = (direction: Direction) => {
    if (!canMove) {
      return;
    }
    sendMove(activeMatch.matchId, direction);
  };

  return (
    <section className="match-layout" aria-label="Игровой экран матча">
      <div className="panel match-board-panel">
        <span className="panel__corner panel__corner--tl" aria-hidden="true" />
        <span className="panel__corner panel__corner--tr" aria-hidden="true" />
        <span className="panel__corner panel__corner--bl" aria-hidden="true" />
        <span className="panel__corner panel__corner--br" aria-hidden="true" />

        <CanvasMaze
          mazeWidth={state.maze_width}
          mazeHeight={state.maze_height}
          visionRadius={state.vision_radius}
          position={state.position}
          opponentPos={state.opponent_pos}
          visibleCells={state.visible_cells}
          memoryCells={memory}
        />
      </div>

      <aside className="match-sidebar">
        <ConnectionBanner
          status={connectionStatus}
          reason={connectionReason}
          reconnectAttempt={reconnectAttempt}
          onReconnect={reconnectNow}
        />

        {lastError && (
          <div className="alert alert--error match-alert" role="alert">
            <AlertIcon className="alert__icon" />
            <span>{lastError.message}</span>
          </div>
        )}

        {isPaused && (
          <div className="alert alert--info match-alert" role="status">
            <InfoSquareIcon className="alert__icon" />
            <div>
              <div>Соперник отключился. Матч на паузе.</div>
              <div className="mono">
                Ожидание переподключения: {Math.ceil(pauseRemainingSec)} с
              </div>
            </div>
          </div>
        )}

        <div className="panel match-card">
          <div className="match-hud__header">
            <h1 className="match-hud__title">Матч 1×1</h1>
            <span
              className={`status-tag ${
                isPaused
                  ? 'status-tag--paused'
                  : isWaitingForOpponent
                    ? 'status-tag--waiting'
                    : ''
              }`}
            >
              {statusLabel}
            </span>
          </div>

          <div className="match-timer-block">
            <span className="match-timer-block__label">
              {isPaused ? 'Таймер хода (пауза)' : 'Таймер хода'}
            </span>
            <span className="match-timer-block__value mono" data-testid="turn-timer">
              {Math.ceil(turnRemainingSec)} с
            </span>
          </div>

          <dl className="match-metrics">
            <div className="match-metrics__row">
              <dt>Ход</dt>
              <dd className="mono">{state.turn_number}</dd>
            </div>
            <div className="match-metrics__row">
              <dt>Радиус видимости</dt>
              <dd className="mono">{state.vision_radius}</dd>
            </div>
            <div className="match-metrics__row">
              <dt>Лабиринт</dt>
              <dd className="mono">
                {state.maze_width} × {state.maze_height}
              </dd>
            </div>
            <div className="match-metrics__row">
              <dt>Позиция</dt>
              <dd className="mono">
                ({state.position.x}, {state.position.y})
              </dd>
            </div>
            {discoveredExit && (
              <div className="match-metrics__row">
                <dt>Выход</dt>
                <dd className="mono">
                  ({discoveredExit.x}, {discoveredExit.y})
                </dd>
              </div>
            )}
          </dl>

          <p className="match-live-status" aria-live="polite">
            {statusHint}
          </p>
        </div>

        {finishedResult ? (
          <div className="panel match-card match-result" role="region" aria-label="Итог матча">
            <h2 className="view-title">{OUTCOME_COPY[finishedResult.outcome].title}</h2>
            <p className="view-subtitle">{OUTCOME_COPY[finishedResult.outcome].description}</p>
            <div className="match-result__points">
              <span>Начислено очков:</span>
              <strong className="mono">
                {finishedResult.points_delta > 0
                  ? `+${finishedResult.points_delta}`
                  : finishedResult.points_delta}
              </strong>
            </div>
            <div className="match-result__actions">
              <button type="button" className="btn btn--primary btn--full" onClick={exitMatchView}>
                В лобби
              </button>
              <button
                type="button"
                className="btn btn--secondary btn--full"
                disabled={complaintSubmitted}
                onClick={() => setIsComplaintOpen(true)}
              >
                {complaintSubmitted ? 'Жалоба отправлена' : 'Пожаловаться'}
              </button>
            </div>
          </div>
        ) : (
          <div className="panel match-card">
            <div className="dpad-label">Управление (WASD / Стрелки)</div>
            <div className="dpad-grid" role="group" aria-label="Кнопки движения">
              <span />
              <button
                type="button"
                className="btn dpad-btn"
                aria-label="Вверх"
                disabled={!canMove}
                onClick={() => handleMoveClick('UP')}
              >
                <ArrowUpIcon />
              </button>
              <span />
              <button
                type="button"
                className="btn dpad-btn"
                aria-label="Влево"
                disabled={!canMove}
                onClick={() => handleMoveClick('LEFT')}
              >
                <ArrowLeftIcon />
              </button>
              <button
                type="button"
                className="btn dpad-btn"
                aria-label="Вниз"
                disabled={!canMove}
                onClick={() => handleMoveClick('DOWN')}
              >
                <ArrowDownIcon />
              </button>
              <button
                type="button"
                className="btn dpad-btn"
                aria-label="Вправо"
                disabled={!canMove}
                onClick={() => handleMoveClick('RIGHT')}
              >
                <ArrowRightIcon />
              </button>
            </div>
          </div>
        )}

        <div className="panel match-card match-legend" aria-label="Обозначения карты">
          <div className="match-legend__item">
            <SelfMarkerIcon />
            <span>Вы</span>
          </div>
          <div className="match-legend__item">
            <OpponentMarkerIcon />
            <span>Соперник</span>
          </div>
          <div className="match-legend__item">
            <ExitMarkerIcon />
            <span>Выход</span>
          </div>
        </div>
      </aside>

      <ComplaintModal
        matchId={activeMatch.matchId}
        isOpen={isComplaintOpen}
        onClose={() => setIsComplaintOpen(false)}
        onSubmitted={() => {
          setComplaintSubmitted(true);
          setIsComplaintOpen(false);
        }}
      />
    </section>
  );
}
