import { useCallback, useEffect, useState } from 'react';
import { ApiClient, ApiError, apiClient } from '../api/client';
import { ComplaintModal } from '../components/ComplaintModal';
import { AlertIcon } from '../components/Icons';
import { DIFFICULTY_OPTIONS, OUTCOME_COPY } from '../constants/game';
import type { DifficultyLevel, MatchHistoryResponseDTO } from '../types/contracts';

interface HistoryViewProps {
  client?: ApiClient;
  pageSize?: number;
}

function formatLevelLabel(level: DifficultyLevel): string {
  const found = DIFFICULTY_OPTIONS.find((opt) => opt.level === level);
  return found ? found.label : level;
}

function formatDateTime(iso: string | null): string {
  if (!iso) {
    return '—';
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return date.toLocaleString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function HistoryView({ client = apiClient, pageSize = 20 }: HistoryViewProps) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState<MatchHistoryResponseDTO | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [complaintMatchId, setComplaintMatchId] = useState<string | null>(null);
  const [reportedMatchIds, setReportedMatchIds] = useState<Set<string>>(() => new Set());

  const loadHistory = useCallback(
    async (targetPage: number) => {
      setIsLoading(true);
      setErrorMessage(null);
      try {
        const response = await client.getMatchHistory(targetPage, pageSize);
        setData(response);
      } catch (err) {
        setErrorMessage(
          err instanceof ApiError ? err.message : 'Не удалось загрузить историю партий',
        );
      } finally {
        setIsLoading(false);
      }
    },
    [client, pageSize],
  );

  useEffect(() => {
    void loadHistory(page);
  }, [loadHistory, page]);

  return (
    <section className="panel history-panel" aria-labelledby="history-title">
      <div className="view-header">
        <div>
          <h1 id="history-title" className="view-title">
            История партий
          </h1>
          <p className="view-subtitle">
            Ваши завершённые и отменённые матчи 1×1
          </p>
        </div>
      </div>

      {errorMessage && (
        <div className="alert alert--error leaderboard-alert" role="alert">
          <AlertIcon className="alert__icon" />
          <div className="leaderboard-alert__content">
            <span>{errorMessage}</span>
            <button
              type="button"
              className="btn btn--secondary btn--compact"
              onClick={() => void loadHistory(page)}
            >
              Повторить
            </button>
          </div>
        </div>
      )}

      {isLoading && !data ? (
        <div className="leaderboard-empty">Загрузка истории партий...</div>
      ) : data && data.items.length === 0 ? (
        <div className="leaderboard-empty">Вы ещё не сыграли ни одной партии</div>
      ) : data ? (
        <>
          <div className="leaderboard-table-wrap">
            <table className="leaderboard-table history-table">
              <thead>
                <tr>
                  <th>Дата</th>
                  <th>Соперник</th>
                  <th>Уровень</th>
                  <th>Исход</th>
                  <th className="leaderboard-table__points">Очки</th>
                  <th>Действия</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((item) => {
                  const isReported = item.has_complaint || reportedMatchIds.has(item.match_id);
                  const pointsText = item.is_cancelled
                    ? '0'
                    : item.points_delta > 0
                      ? `+${item.points_delta}`
                      : String(item.points_delta);

                  return (
                    <tr key={item.match_id} className="leaderboard-row">
                      <td className="mono">{formatDateTime(item.finished_at ?? item.created_at)}</td>
                      <td>{item.opponent_username}</td>
                      <td>{formatLevelLabel(item.level)}</td>
                      <td>
                        <div className="history-outcome">
                          <span>{OUTCOME_COPY[item.outcome].title}</span>
                          {item.is_cancelled && (
                            <span className="history-cancelled-badge">Результат отменён</span>
                          )}
                        </div>
                      </td>
                      <td className="leaderboard-table__points">{pointsText}</td>
                      <td>
                        <button
                          type="button"
                          className="btn btn--secondary btn--compact"
                          disabled={isReported}
                          onClick={() => setComplaintMatchId(item.match_id)}
                        >
                          {isReported ? 'Жалоба отправлена' : 'Пожаловаться'}
                        </button>
                      </td>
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

      <ComplaintModal
        matchId={complaintMatchId ?? ''}
        isOpen={complaintMatchId !== null}
        onClose={() => setComplaintMatchId(null)}
        onSubmitted={(created) => {
          setReportedMatchIds((prev) => {
            const next = new Set(prev);
            next.add(created.match_id);
            return next;
          });
          setComplaintMatchId(null);
        }}
        client={client}
      />
    </section>
  );
}
