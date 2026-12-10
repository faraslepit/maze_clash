import { useCallback, useEffect, useState } from 'react';
import { ApiClient, ApiError, apiClient } from '../api/client';
import { AlertIcon, InfoSquareIcon } from '../components/Icons';
import type {
  ComplaintDecision,
  ModerationComplaintItemDTO,
  ModerationQueueDTO,
} from '../types/contracts';

interface ModerationViewProps {
  client?: ApiClient;
}

type ModerationTab = 'submitted' | 'in_review';

export function ModerationView({ client = apiClient }: ModerationViewProps) {
  const [activeTab, setActiveTab] = useState<ModerationTab>('submitted');
  const [queue, setQueue] = useState<ModerationQueueDTO | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [notesById, setNotesById] = useState<Record<string, string>>({});

  const loadQueue = useCallback(
    async (clearError = true) => {
      setIsLoading(true);
      if (clearError) {
        setErrorMessage(null);
      }
      try {
        const data = await client.getModerationComplaints();
        setQueue(data);
      } catch (err) {
        if (err instanceof ApiError) {
          setErrorMessage(err.message);
        } else {
          setErrorMessage('Не удалось загрузить очередь жалоб');
        }
      } finally {
        setIsLoading(false);
      }
    },
    [client],
  );

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  const handleClaim = async (item: ModerationComplaintItemDTO) => {
    setBusyId(item.id);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      await client.claimComplaint(item.id);
      setStatusMessage('Жалоба взята на рассмотрение');
      await loadQueue();
      setActiveTab('in_review');
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage('Не удалось взять жалобу на рассмотрение');
      }
      await loadQueue(false);
    } finally {
      setBusyId(null);
    }
  };

  const handleDecide = async (item: ModerationComplaintItemDTO, decision: ComplaintDecision) => {
    setBusyId(item.id);
    setErrorMessage(null);
    setStatusMessage(null);
    const note = notesById[item.id]?.trim();
    try {
      await client.resolveComplaint(item.id, {
        decision,
        ...(note ? { resolution_note: note } : {}),
      });
      setStatusMessage(
        decision === 'BAN'
          ? `Игрок ${item.accused_username} заблокирован, жалоба закрыта`
          : 'Жалоба отклонена',
      );
      await loadQueue();
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage('Не удалось сохранить решение по жалобе');
      }
    } finally {
      setBusyId(null);
    }
  };

  const submittedList = queue?.submitted ?? [];
  const inReviewList = queue?.in_review ?? [];
  const displayedItems = activeTab === 'submitted' ? submittedList : inReviewList;

  return (
    <section className="panel moderation-panel" aria-labelledby="moderation-title">
      <div className="view-header">
        <div>
          <h1 id="moderation-title" className="view-title">
            Модерация жалоб
          </h1>
          <p className="view-subtitle">
            Разбор обращений игроков по завершённым партиям
          </p>
        </div>
        <button
          type="button"
          className="btn btn--secondary btn--compact"
          onClick={() => void loadQueue()}
          disabled={isLoading || busyId !== null}
        >
          Обновить
        </button>
      </div>

      <div className="moderation-tabs" role="tablist" aria-label="Разделы модерации">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'submitted'}
          className={`tab-btn ${activeTab === 'submitted' ? 'tab-btn--active' : ''}`}
          onClick={() => setActiveTab('submitted')}
        >
          Очередь жалоб ({submittedList.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'in_review'}
          className={`tab-btn ${activeTab === 'in_review' ? 'tab-btn--active' : ''}`}
          onClick={() => setActiveTab('in_review')}
        >
          В работе у меня ({inReviewList.length})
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

      {isLoading && !queue ? (
        <div className="leaderboard-empty">Загрузка жалоб...</div>
      ) : displayedItems.length === 0 ? (
        <div className="leaderboard-empty">
          {activeTab === 'submitted'
            ? 'Новых жалоб в очереди нет'
            : 'У вас нет жалоб на рассмотрении'}
        </div>
      ) : (
        <div className="moderation-list">
          {displayedItems.map((item) => {
            const isBusy = busyId === item.id;
            return (
              <article key={item.id} className="moderation-card">
                <div className="moderation-card__head">
                  <div className="moderation-card__users">
                    <strong>{item.reporter_username}</strong>
                    <span className="moderation-card__arrow">на</span>
                    <strong className="moderation-card__accused">{item.accused_username}</strong>
                  </div>
                  <div className="moderation-card__meta mono">
                    <span>Матч {item.match_id.slice(0, 8)}</span>
                    {item.match_level && <span>{item.match_level}</span>}
                    {item.match_outcome && <span>{item.match_outcome}</span>}
                  </div>
                </div>

                <p className="moderation-card__reason">{item.reason}</p>

                {activeTab === 'submitted' ? (
                  <div className="moderation-card__actions">
                    {!item.can_claim && (
                      <span className="moderation-card__hint">
                        Вы участвовали в этом матче — рассмотрение запрещено
                      </span>
                    )}
                    <button
                      type="button"
                      className="btn btn--primary btn--compact"
                      disabled={!item.can_claim || isBusy}
                      onClick={() => void handleClaim(item)}
                    >
                      {isBusy ? 'Назначение...' : 'Взять на рассмотрение'}
                    </button>
                  </div>
                ) : (
                  <div className="moderation-card__resolve">
                    <input
                      type="text"
                      className="field__input"
                      placeholder="Комментарий модератора (необязательно)"
                      value={notesById[item.id] ?? ''}
                      onChange={(e) =>
                        setNotesById((prev) => ({ ...prev, [item.id]: e.target.value }))
                      }
                      disabled={isBusy}
                    />
                    <div className="moderation-card__actions">
                      <button
                        type="button"
                        className="btn btn--secondary btn--compact"
                        disabled={isBusy}
                        onClick={() => void handleDecide(item, 'REJECT')}
                      >
                        Отклонить жалобу
                      </button>
                      <button
                        type="button"
                        className="btn btn--danger btn--compact"
                        disabled={isBusy}
                        onClick={() => void handleDecide(item, 'BAN')}
                      >
                        Заблокировать нарушителя
                      </button>
                    </div>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
