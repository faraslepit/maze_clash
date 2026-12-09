import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { QueueWsClient, type IQueueWsClient } from '../api/queueWs';
import { AlertIcon } from '../components/Icons';
import { DIFFICULTY_OPTIONS, GAME_CONFIG } from '../constants/game';
import { useAuth } from '../state/authContext';
import type { DifficultyLevel } from '../types/contracts';

type LobbyPhase = 'idle' | 'selecting' | 'joining' | 'searching';

export interface LobbyViewProps {
  queueClient?: IQueueWsClient;
}

function getLevelLabel(level: DifficultyLevel): string {
  const found = DIFFICULTY_OPTIONS.find((item) => item.level === level);
  return found ? `${found.label} (${found.width} × ${found.height})` : level;
}

export function LobbyView({ queueClient }: LobbyViewProps) {
  const { token } = useAuth();
  const navigate = useNavigate();

  const client = useMemo<IQueueWsClient>(
    () => queueClient ?? new QueueWsClient(),
    [queueClient],
  );

  const [phase, setPhase] = useState<LobbyPhase>('idle');
  const [selectedLevel, setSelectedLevel] = useState<DifficultyLevel | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const phaseRef = useRef<LobbyPhase>('idle');

  useEffect(() => {
    phaseRef.current = phase;
  }, [phase]);

  useEffect(() => {
    if (!token) {
      return;
    }

    client.setHandlers({
      onQueueJoined: (payload) => {
        setSelectedLevel(payload.level);
        setPhase('searching');
        setErrorMessage(null);
      },
      onQueueLeft: () => {
        setPhase('idle');
        setSelectedLevel(null);
      },
      onMatchStarted: (payload) => {
        setPhase('idle');
        navigate(`/match/${payload.match_id}`, {
          state: { matchState: payload.state },
        });
      },
      onError: (payload) => {
        setErrorMessage(payload.message);
        setPhase('idle');
        setSelectedLevel(null);
      },
      onConnectionError: () => {
        if (phaseRef.current === 'joining' || phaseRef.current === 'searching') {
          setErrorMessage('Потеряно соединение с сервером подбора');
          setPhase('idle');
          setSelectedLevel(null);
        }
      },
      onConnectionClosed: () => {
        if (phaseRef.current === 'joining' || phaseRef.current === 'searching') {
          setErrorMessage('Соединение с сервером закрыто');
          setPhase('idle');
          setSelectedLevel(null);
        }
      },
    });

    client.connect(token);

    return () => {
      client.disconnect();
    };
  }, [client, navigate, token]);

  const handleStartClick = () => {
    setErrorMessage(null);
    setPhase('selecting');
  };

  const handleSelectLevel = (level: DifficultyLevel) => {
    setErrorMessage(null);
    setSelectedLevel(level);
    setPhase('joining');
    client.joinQueue(level);
  };

  const handleCancelSearch = () => {
    setErrorMessage(null);
    client.leaveQueue(selectedLevel ?? undefined);
  };

  return (
    <section className="panel panel--lobby" aria-label="Лобби подбора матча">
      <span className="panel__corner panel__corner--tl" aria-hidden="true" />
      <span className="panel__corner panel__corner--tr" aria-hidden="true" />
      <span className="panel__corner panel__corner--bl" aria-hidden="true" />
      <span className="panel__corner panel__corner--br" aria-hidden="true" />

      <h1 className="view-title">Поиск соперника</h1>
      <p className="view-subtitle">
        Синхронный матч 1×1 в закрытом лабиринте с туманом войны.
      </p>

      <div className="lobby-specs">
        <span className="lobby-specs__item">
          Таймер хода: <strong className="mono">{GAME_CONFIG.TURN_TIMEOUT_SEC} с</strong>
        </span>
        <span className="lobby-specs__item">
          Радиус видимости: <strong className="mono">{GAME_CONFIG.VISION_RADIUS}</strong>
        </span>
        <span className="lobby-specs__item">
          Тайм-аут переподключения:{' '}
          <strong className="mono">{GAME_CONFIG.RECONNECT_TIMEOUT_SEC} с</strong>
        </span>
      </div>

      {errorMessage && (
        <div className="alert alert--error" role="alert">
          <AlertIcon className="alert__icon" />
          <span>{errorMessage}</span>
        </div>
      )}

      {phase === 'idle' && (
        <div>
          <button
            type="button"
            className="btn btn--primary btn--start"
            onClick={handleStartClick}
          >
            Старт
          </button>
        </div>
      )}

      {phase === 'selecting' && (
        <div>
          <p className="field__label">Выберите уровень сложности</p>
          <div className="level-grid">
            {DIFFICULTY_OPTIONS.map((option) => (
              <button
                key={option.level}
                type="button"
                className="level-card"
                onClick={() => handleSelectLevel(option.level)}
              >
                <span className="level-card__title">{option.label}</span>
                <span className="level-card__size">
                  {option.width} × {option.height}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      {(phase === 'joining' || phase === 'searching') && (
        <div className="queue-box" role="status">
          <div className="queue-box__status">
            <span className="queue-box__title">Ожидание соперника</span>
            <span className="queue-box__meta">
              Уровень:{' '}
              <span className="mono">
                {selectedLevel ? getLevelLabel(selectedLevel) : '—'}
              </span>
            </span>
          </div>
          <button
            type="button"
            className="btn btn--danger"
            onClick={handleCancelSearch}
          >
            Отменить поиск
          </button>
        </div>
      )}
    </section>
  );
}
