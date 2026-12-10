import { useCallback, useEffect, useState } from 'react';
import { ApiClient, ApiError, apiClient } from '../api/client';
import { AlertIcon } from '../components/Icons';
import type { LeaderboardResponseDTO } from '../types/contracts';

interface LeaderboardViewProps {
  client?: ApiClient;
  pageSize?: number;
}

export function LeaderboardView({ client = apiClient, pageSize = 20 }: LeaderboardViewProps) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState<LeaderboardResponseDTO | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const loadPage = useCallback(
    async (targetPage: number) => {
      setIsLoading(true);
      setErrorMessage(null);
      try {
        const response = await client.getLeaderboard(targetPage, pageSize);
        setData(response);
      } catch (err) {
        if (err instanceof ApiError) {
          setErrorMessage(err.message);
        } else {
          setErrorMessage('Не удалось загрузить таблицу лидеров');
        }
      } finally {
        setIsLoading(false);
      }
    },
    [client, pageSize],
  );

  useEffect(() => {
    void loadPage(page);
  }, [loadPage, page]);

  const currentUserId = data?.current_user?.user_id ?? null;

  return (
    <section className="panel leaderboard-panel" aria-labelledby="leaderboard-title">
      <div className="view-header">
        <div>
          <h1 id="leaderboard-title" className="view-title">
            Лидерборд
          </h1>
          <p className="view-subtitle">
            Единый рейтинг игроков по сумме набранных очков
          </p>
        </div>
      </div>

      {data?.current_user && (
        <div className="leaderboard-self-card" data-testid="current-user-rank">
          <div className="leaderboard-self-card__meta">
            <span className="leaderboard-self-card__label">Ваше место в рейтинге</span>
            <span className="leaderboard-self-card__name">{data.current_user.username}</span>
          </div>
          <div className="leaderboard-self-card__stats">
            <div className="leaderboard-stat">
              <span className="leaderboard-stat__label">Место</span>
              <span className="leaderboard-stat__value">#{data.current_user.rank}</span>
            </div>
            <div className="leaderboard-stat">
              <span className="leaderboard-stat__label">Очки</span>
              <span className="leaderboard-stat__value">{data.current_user.total_points}</span>
            </div>
          </div>
        </div>
      )}

      {errorMessage && (
        <div className="alert alert--error leaderboard-alert" role="alert">
          <AlertIcon />
          <div className="leaderboard-alert__content">
            <span>{errorMessage}</span>
            <button
              type="button"
              className="btn btn--secondary btn--compact"
              onClick={() => void loadPage(page)}
            >
              Повторить
            </button>
          </div>
        </div>
      )}

      {isLoading && !data ? (
        <div className="leaderboard-empty">Загрузка таблицы лидеров...</div>
      ) : data && data.items.length === 0 ? (
        <div className="leaderboard-empty">В рейтинге пока нет игроков</div>
      ) : data ? (
        <>
          <div className="leaderboard-table-wrap">
            <table className="leaderboard-table">
              <thead>
                <tr>
                  <th className="leaderboard-table__rank">Место</th>
                  <th>Игрок</th>
                  <th className="leaderboard-table__points">Очки</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((entry) => {
                  const isSelf = currentUserId !== null && entry.user_id === currentUserId;
                  return (
                    <tr
                      key={entry.user_id}
                      className={isSelf ? 'leaderboard-row leaderboard-row--self' : 'leaderboard-row'}
                    >
                      <td className="leaderboard-table__rank">#{entry.rank}</td>
                      <td>
                        <span className="leaderboard-player">
                          <span>{entry.username}</span>
                          {isSelf && <span className="leaderboard-self-badge">Вы</span>}
                        </span>
                      </td>
                      <td className="leaderboard-table__points">{entry.total_points}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="leaderboard-pagination">
            <button
              type="button"
              className="btn btn--secondary btn--compact"
              disabled={isLoading || data.page <= 1}
              onClick={() => setPage((prev) => Math.max(1, prev - 1))}
            >
              Назад
            </button>
            <span className="leaderboard-pagination__info">
              Страница {data.page} из {data.total_pages}
            </span>
            <button
              type="button"
              className="btn btn--secondary btn--compact"
              disabled={isLoading || data.page >= data.total_pages}
              onClick={() => setPage((prev) => Math.min(data.total_pages, prev + 1))}
            >
              Вперёд
            </button>
          </div>
        </>
      ) : null}
    </section>
  );
}
