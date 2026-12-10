import type { WsConnectionStatus } from '../api/ws';
import { AlertIcon, InfoSquareIcon } from './Icons';

export interface ConnectionBannerProps {
  status: WsConnectionStatus;
  reason: string | null;
  reconnectAttempt: number;
  onReconnect: () => void;
}

export function ConnectionBanner({
  status,
  reason,
  reconnectAttempt,
  onReconnect,
}: ConnectionBannerProps) {
  if (status === 'connected' || status === 'connecting') {
    return null;
  }

  if (status === 'reconnecting') {
    return (
      <div className="alert alert--info connection-banner" role="status" aria-live="polite">
        <InfoSquareIcon className="alert__icon" />
        <span>
          Переподключение к серверу (попытка{' '}
          <span className="mono">{Math.max(1, reconnectAttempt)}</span>)...
        </span>
      </div>
    );
  }

  const message =
    status === 'replaced'
      ? reason || 'Соединение перенесено в другую вкладку.'
      : status === 'auth_blocked'
        ? reason || 'Соединение отклонено сервером.'
        : reason || 'Соединение с сервером потеряно.';

  return (
    <div className="alert alert--error connection-banner" role="alert" aria-live="assertive">
      <AlertIcon className="alert__icon" />
      <div className="connection-banner__body">
        <span>{message}</span>
        <button type="button" className="btn btn--compact" onClick={onReconnect}>
          Подключиться снова
        </button>
      </div>
    </div>
  );
}
