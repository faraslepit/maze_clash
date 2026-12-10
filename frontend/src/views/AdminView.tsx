import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { ApiClient, ApiError, apiClient } from '../api/client';
import { AlertIcon, InfoSquareIcon } from '../components/Icons';
import { useAuth } from '../state/authContext';
import type {
  AdminMatchItemDTO,
  AdminUserItemDTO,
  MatchStatus,
} from '../types/contracts';

interface AdminViewProps {
  client?: ApiClient;
}

type AdminTab = 'users' | 'matches';

export function AdminView({ client = apiClient }: AdminViewProps) {
  const { user: currentUser } = useAuth();
  const [activeTab, setActiveTab] = useState<AdminTab>('users');

  const [searchInput, setSearchInput] = useState('');
  const [appliedQuery, setAppliedQuery] = useState('');
  const [users, setUsers] = useState<AdminUserItemDTO[]>([]);
  const [usersLoading, setUsersLoading] = useState(true);

  const [statusFilter, setStatusFilter] = useState<MatchStatus | ''>('');
  const [matches, setMatches] = useState<AdminMatchItemDTO[]>([]);
  const [matchesLoading, setMatchesLoading] = useState(false);

  const [busyId, setBusyId] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const [cancelTargetId, setCancelTargetId] = useState<string | null>(null);
  const [cancelReason, setCancelReason] = useState('');

  const loadUsers = useCallback(
    async (query: string, clearMessages = true) => {
      setUsersLoading(true);
      if (clearMessages) {
        setErrorMessage(null);
      }
      try {
        const resp = await client.getAdminUsers(query);
        setUsers(resp.items);
      } catch (err) {
        setErrorMessage(
          err instanceof ApiError ? err.message : 'Не удалось загрузить список пользователей',
        );
      } finally {
        setUsersLoading(false);
      }
    },
    [client],
  );

  const loadMatches = useCallback(
    async (filter: MatchStatus | '', clearMessages = true) => {
      setMatchesLoading(true);
      if (clearMessages) {
        setErrorMessage(null);
      }
      try {
        const resp = await client.getAdminMatches(filter);
        setMatches(resp.items);
      } catch (err) {
        setErrorMessage(
          err instanceof ApiError ? err.message : 'Не удалось загрузить список матчей',
        );
      } finally {
        setMatchesLoading(false);
      }
    },
    [client],
  );

  useEffect(() => {
    if (activeTab === 'users') {
      void loadUsers(appliedQuery);
    } else {
      void loadMatches(statusFilter);
    }
  }, [activeTab, appliedQuery, statusFilter, loadUsers, loadMatches]);

  const handleSearchSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setStatusMessage(null);
    setAppliedQuery(searchInput.trim());
  };

  const handleToggleBlock = async (target: AdminUserItemDTO) => {
    const nextBlocked = target.status !== 'BLOCKED';
    setBusyId(target.id);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      await client.setUserBlock(target.id, { blocked: nextBlocked });
      setStatusMessage(
        nextBlocked
          ? `Пользователь ${target.username} заблокирован`
          : `Пользователь ${target.username} разблокирован`,
      );
      await loadUsers(appliedQuery, false);
    } catch (err) {
      setErrorMessage(err instanceof ApiError ? err.message : 'Не удалось обновить статус');
    } finally {
      setBusyId(null);
    }
  };

  const handleToggleModerator = async (target: AdminUserItemDTO) => {
    const nextMod = target.role !== 'MODERATOR';
    setBusyId(target.id);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      await client.setModeratorRole(target.id, { is_moderator: nextMod });
      setStatusMessage(
        nextMod
          ? `Пользователю ${target.username} назначена роль модератора`
          : `У пользователя ${target.username} снята роль модератора`,
      );
      await loadUsers(appliedQuery, false);
    } catch (err) {
      setErrorMessage(err instanceof ApiError ? err.message : 'Не удалось изменить роль');
    } finally {
      setBusyId(null);
    }
  };

  const handleCancelSubmit = async (matchId: string) => {
    const cleaned = cancelReason.trim();
    if (!cleaned) {
      setErrorMessage('Укажите причину отмены результата');
      return;
    }

    setBusyId(matchId);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      await client.cancelMatchResult(matchId, { reason: cleaned });
      setCancelTargetId(null);
      setCancelReason('');
      setStatusMessage('Результат матча отменён, очки скорректированы');
      await loadMatches(statusFilter, false);
    } catch (err) {
      setErrorMessage(err instanceof ApiError ? err.message : 'Не удалось отменить результат');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <section className="panel admin-panel" aria-labelledby="admin-title">
      <div className="view-header">
        <div>
          <h1 id="admin-title" className="view-title">
            Панель администратора
          </h1>
          <p className="view-subtitle">
            Управление пользователями, модераторами и результатами матчей
          </p>
        </div>
      </div>

      <div className="moderation-tabs" role="tablist" aria-label="Разделы администрирования">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'users'}
          className={`tab-btn ${activeTab === 'users' ? 'tab-btn--active' : ''}`}
          onClick={() => {
            setErrorMessage(null);
            setStatusMessage(null);
            setActiveTab('users');
          }}
        >
          Пользователи
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'matches'}
          className={`tab-btn ${activeTab === 'matches' ? 'tab-btn--active' : ''}`}
          onClick={() => {
            setErrorMessage(null);
            setStatusMessage(null);
            setActiveTab('matches');
          }}
        >
          Матчи
        </button>
      </div>

      {statusMessage && (
        <div className="alert alert--info moderation-alert" role="status">
          <InfoSquareIcon className="alert__icon" />
          <span>{statusMessage}</span>
        </div>
      )}

      {errorMessage && (
        <div className="alert alert--error moderation-alert" role="alert">
          <AlertIcon className="alert__icon" />
          <span>{errorMessage}</span>
        </div>
      )}

      {activeTab === 'users' ? (
        <div className="admin-section">
          <form className="admin-toolbar" onSubmit={handleSearchSubmit}>
            <input
              type="text"
              className="field__input"
              aria-label="Поиск по логину"
              placeholder="Поиск по логину..."
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
            />
            <button type="submit" className="btn btn--secondary btn--compact">
              Найти
            </button>
            {appliedQuery && (
              <button
                type="button"
                className="btn btn--secondary btn--compact"
                onClick={() => {
                  setSearchInput('');
                  setAppliedQuery('');
                }}
              >
                Сбросить
              </button>
            )}
          </form>

          {usersLoading && users.length === 0 ? (
            <div className="leaderboard-empty">Загрузка пользователей...</div>
          ) : users.length === 0 ? (
            <div className="leaderboard-empty">Пользователи не найдены</div>
          ) : (
            <div className="leaderboard-table-wrap">
              <table className="leaderboard-table admin-table">
                <thead>
                  <tr>
                    <th>Логин</th>
                    <th>Роль</th>
                    <th>Статус</th>
                    <th className="leaderboard-table__points">Очки</th>
                    <th>Действия</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((item) => {
                    const isSelf = currentUser?.id === item.id;
                    const isAdmin = item.role === 'ADMIN';
                    const isBusy = busyId === item.id;
                    const canGrantMod = item.role === 'PLAYER' && item.status === 'ACTIVE';
                    const canRevokeMod = item.role === 'MODERATOR';

                    return (
                      <tr key={item.id} className="leaderboard-row">
                        <td>{item.username}</td>
                        <td className="mono">{item.role}</td>
                        <td className="mono">{item.status}</td>
                        <td className="leaderboard-table__points">{item.total_points}</td>
                        <td>
                          <div className="admin-row-actions">
                            <button
                              type="button"
                              className={`btn btn--compact ${
                                item.status === 'BLOCKED' ? 'btn--secondary' : 'btn--danger'
                              }`}
                              disabled={isSelf || isAdmin || isBusy}
                              onClick={() => void handleToggleBlock(item)}
                            >
                              {item.status === 'BLOCKED' ? 'Разблокировать' : 'Заблокировать'}
                            </button>
                            {canGrantMod && (
                              <button
                                type="button"
                                className="btn btn--secondary btn--compact"
                                disabled={isBusy}
                                onClick={() => void handleToggleModerator(item)}
                              >
                                Назначить модератором
                              </button>
                            )}
                            {canRevokeMod && (
                              <button
                                type="button"
                                className="btn btn--secondary btn--compact"
                                disabled={isBusy}
                                onClick={() => void handleToggleModerator(item)}
                              >
                                Снять модератора
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : (
        <div className="admin-section">
          <div className="admin-toolbar">
            <label htmlFor="admin-match-status" className="field__label">
              Статус:
            </label>
            <select
              id="admin-match-status"
              className="field__input admin-select"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as MatchStatus | '')}
            >
              <option value="">Все</option>
              <option value="RUNNING">RUNNING</option>
              <option value="PAUSED">PAUSED</option>
              <option value="FINISHED">FINISHED</option>
              <option value="CANCELLED">CANCELLED</option>
            </select>
          </div>

          {matchesLoading && matches.length === 0 ? (
            <div className="leaderboard-empty">Загрузка матчей...</div>
          ) : matches.length === 0 ? (
            <div className="leaderboard-empty">Матчи не найдены</div>
          ) : (
            <div className="leaderboard-table-wrap">
              <table className="leaderboard-table admin-table">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Игроки</th>
                    <th>Уровень</th>
                    <th>Статус</th>
                    <th>Исход</th>
                    <th>Очки</th>
                    <th>Действия</th>
                  </tr>
                </thead>
                <tbody>
                  {matches.map((m) => {
                    const isBusy = busyId === m.id;
                    const isCancelling = cancelTargetId === m.id;
                    return (
                      <tr key={m.id} className="leaderboard-row">
                        <td className="mono">{m.id.slice(0, 8)}</td>
                        <td>
                          {m.player1_username} vs {m.player2_username}
                        </td>
                        <td className="mono">{m.level}</td>
                        <td className="mono">{m.status}</td>
                        <td className="mono">{m.outcome ?? '—'}</td>
                        <td className="mono">
                          {m.p1_points} / {m.p2_points}
                        </td>
                        <td>
                          {m.status === 'FINISHED' ? (
                            isCancelling ? (
                              <div className="admin-cancel-box">
                                <input
                                  type="text"
                                  className="field__input"
                                  aria-label="Причина отмены результата"
                                  placeholder="Причина отмены..."
                                  value={cancelReason}
                                  onChange={(e) => setCancelReason(e.target.value)}
                                  disabled={isBusy}
                                />
                                <div className="admin-row-actions">
                                  <button
                                    type="button"
                                    className="btn btn--danger btn--compact"
                                    disabled={isBusy}
                                    onClick={() => void handleCancelSubmit(m.id)}
                                  >
                                    Подтвердить отмену
                                  </button>
                                  <button
                                    type="button"
                                    className="btn btn--secondary btn--compact"
                                    disabled={isBusy}
                                    onClick={() => {
                                      setCancelTargetId(null);
                                      setCancelReason('');
                                    }}
                                  >
                                    Отмена
                                  </button>
                                </div>
                              </div>
                            ) : (
                              <button
                                type="button"
                                className="btn btn--danger btn--compact"
                                disabled={isBusy}
                                onClick={() => {
                                  setErrorMessage(null);
                                  setCancelTargetId(m.id);
                                  setCancelReason('');
                                }}
                              >
                                Отменить результат
                              </button>
                            )
                          ) : m.status === 'CANCELLED' ? (
                            <span className="admin-cancel-note">
                              Отменён{m.cancel_reason ? `: ${m.cancel_reason}` : ''}
                            </span>
                          ) : (
                            <span className="admin-cancel-note">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
