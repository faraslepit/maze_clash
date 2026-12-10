import { useEffect, useState, type FormEvent } from 'react';
import { ApiClient, ApiError, apiClient } from '../api/client';
import type { ComplaintDTO } from '../types/contracts';
import { AlertIcon } from './Icons';

interface ComplaintModalProps {
  matchId: string;
  isOpen: boolean;
  onClose: () => void;
  onSubmitted?: (complaint: ComplaintDTO) => void;
  client?: ApiClient;
}

export function ComplaintModal({
  matchId,
  isOpen,
  onClose,
  onSubmitted,
  client = apiClient,
}: ComplaintModalProps) {
  const [reason, setReason] = useState('');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    if (isOpen) {
      setReason('');
      setErrorMessage(null);
      setIsSubmitting(false);
    }
  }, [isOpen, matchId]);

  if (!isOpen) {
    return null;
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleaned = reason.trim();
    if (!cleaned) {
      setErrorMessage('Укажите причину жалобы');
      return;
    }

    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      const created = await client.submitComplaint({
        match_id: matchId,
        reason: cleaned,
      });
      onSubmitted?.(created);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage('Не удалось отправить жалобу');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="complaint-modal-title"
    >
      <div className="panel modal-card">
        <div className="modal-card__header">
          <h2 id="complaint-modal-title" className="view-title">
            Пожаловаться на соперника
          </h2>
          <span className="mono modal-card__meta">Матч {matchId.slice(0, 8)}</span>
        </div>

        <p className="view-subtitle">
          Опишите нарушение. Жалобу можно подать один раз по завершённому матчу.
        </p>

        {errorMessage && (
          <div className="alert alert--error modal-alert" role="alert">
            <AlertIcon className="alert__icon" />
            <span>{errorMessage}</span>
          </div>
        )}

        <form className="complaint-form" onSubmit={handleSubmit} noValidate>
          <div className="field">
            <label htmlFor="complaint-reason" className="field__label">
              Причина жалобы
            </label>
            <textarea
              id="complaint-reason"
              className={`field__textarea ${errorMessage ? 'field__input--error' : ''}`}
              rows={4}
              maxLength={1000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Опишите подозрительное поведение или нарушение правил"
              disabled={isSubmitting}
            />
          </div>

          <div className="modal-card__actions">
            <button
              type="button"
              className="btn btn--secondary"
              onClick={onClose}
              disabled={isSubmitting}
            >
              Отмена
            </button>
            <button type="submit" className="btn btn--primary" disabled={isSubmitting}>
              {isSubmitting ? 'Отправка...' : 'Отправить жалобу'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
