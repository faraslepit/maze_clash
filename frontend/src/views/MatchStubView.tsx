import { useLocation, useNavigate, useParams } from 'react-router-dom';
import type { MatchStateDTO } from '../types/contracts';

interface MatchStubLocationState {
  matchState?: MatchStateDTO;
}

export function MatchStubView() {
  const { matchId } = useParams<{ matchId: string }>();
  const location = useLocation();
  const navigate = useNavigate();
  const state = (location.state as MatchStubLocationState | null)?.matchState;

  return (
    <section className="panel stub-card" aria-label="Матч">
      <span className="panel__corner panel__corner--tl" aria-hidden="true" />
      <span className="panel__corner panel__corner--tr" aria-hidden="true" />
      <span className="panel__corner panel__corner--bl" aria-hidden="true" />
      <span className="panel__corner panel__corner--br" aria-hidden="true" />

      <h1 className="view-title">Матч найден</h1>
      <p className="view-subtitle">
        Игровой экран и отрисовка лабиринта на Canvas будут реализованы на шаге 4.5.
      </p>

      <div className="lobby-specs">
        <span className="lobby-specs__item">
          ID матча: <strong className="mono">{matchId ?? '—'}</strong>
        </span>
        {state && (
          <span className="lobby-specs__item">
            Поле:{' '}
            <strong className="mono">
              {state.maze_width} × {state.maze_height}
            </strong>
          </span>
        )}
      </div>

      <div className="stub-card__actions">
        <button
          type="button"
          className="btn"
          onClick={() => navigate('/lobby', { replace: true })}
        >
          Вернуться в лобби
        </button>
      </div>
    </section>
  );
}
