import type {
  DifficultyLevel,
  MatchStartedPayload,
  QueueJoinedPayload,
  QueueLeftPayload,
  WsErrorPayload,
  WsIncomingEvent,
  WsOutgoingEvent,
} from '../types/contracts';

export interface QueueWsHandlers {
  onQueueJoined?: (payload: QueueJoinedPayload) => void;
  onQueueLeft?: (payload: QueueLeftPayload) => void;
  onMatchStarted?: (payload: MatchStartedPayload) => void;
  onError?: (payload: WsErrorPayload) => void;
  onConnectionClosed?: (code: number, reason: string) => void;
  onConnectionError?: () => void;
}

export interface IQueueWsClient {
  connect(token: string): void;
  disconnect(): void;
  joinQueue(level: DifficultyLevel): void;
  leaveQueue(level?: DifficultyLevel): void;
  setHandlers(handlers: QueueWsHandlers): void;
}

export type WebSocketFactory = (url: string) => WebSocket;

function buildWebSocketUrl(token: string): string {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}/ws?token=${encodeURIComponent(token)}`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

function parseIncomingEvent(rawData: unknown): WsIncomingEvent | null {
  if (typeof rawData !== 'string') {
    return null;
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawData);
  } catch {
    return null;
  }
  if (!isRecord(parsed) || typeof parsed.type !== 'string' || !isRecord(parsed.payload)) {
    return null;
  }

  switch (parsed.type) {
    case 'ping':
      return { type: 'ping', payload: {} };
    case 'queue.joined':
      return {
        type: 'queue.joined',
        payload: parsed.payload as unknown as QueueJoinedPayload,
      };
    case 'queue.left':
      return {
        type: 'queue.left',
        payload: parsed.payload as unknown as QueueLeftPayload,
      };
    case 'match.started':
      return {
        type: 'match.started',
        payload: parsed.payload as unknown as MatchStartedPayload,
      };
    case 'error':
      if (
        typeof parsed.payload.code === 'string' &&
        typeof parsed.payload.message === 'string'
      ) {
        return {
          type: 'error',
          payload: {
            code: parsed.payload.code,
            message: parsed.payload.message,
          },
        };
      }
      return null;
    default:
      return null;
  }
}

/**
 * Тонкий типизированный клиент очереди поверх WebSocket (/ws?token=<JWT>) для шага 4.4.
 * Реализует queue.join, queue.leave, ping/pong heartbeat и обработку queue.joined / queue.left / error / match.started.
 * В шаге 4.5 расширяется/дополняется клиентской логикой матча (turn.move, реконнект, синхронизация turn_deadline_utc).
 */
export class QueueWsClient implements IQueueWsClient {
  private readonly wsFactory: WebSocketFactory;
  private socket: WebSocket | null = null;
  private token: string | null = null;
  private pendingMessages: WsOutgoingEvent[] = [];
  private handlers: QueueWsHandlers = {};
  private manualClose = false;

  constructor(wsFactory?: WebSocketFactory) {
    this.wsFactory = wsFactory ?? ((url) => new window.WebSocket(url));
  }

  setHandlers(handlers: QueueWsHandlers): void {
    this.handlers = handlers;
  }

  connect(token: string): void {
    if (
      this.socket &&
      this.token === token &&
      (this.socket.readyState === WebSocket.OPEN ||
        this.socket.readyState === WebSocket.CONNECTING)
    ) {
      return;
    }

    this.disconnect();
    this.token = token;
    this.manualClose = false;

    const ws = this.wsFactory(buildWebSocketUrl(token));
    this.socket = ws;

    ws.onopen = () => {
      if (this.socket !== ws) {
        return;
      }
      const queued = this.pendingMessages;
      this.pendingMessages = [];
      for (const msg of queued) {
        this.sendRaw(msg);
      }
    };

    ws.onmessage = (event: MessageEvent) => {
      if (this.socket !== ws) {
        return;
      }
      const parsed = parseIncomingEvent(event.data);
      if (!parsed) {
        return;
      }

      if (parsed.type === 'ping') {
        this.sendRaw({ type: 'pong', payload: {} });
        return;
      }
      if (parsed.type === 'queue.joined') {
        this.handlers.onQueueJoined?.(parsed.payload);
        return;
      }
      if (parsed.type === 'queue.left') {
        this.handlers.onQueueLeft?.(parsed.payload);
        return;
      }
      if (parsed.type === 'match.started') {
        this.handlers.onMatchStarted?.(parsed.payload);
        return;
      }
      if (parsed.type === 'error') {
        this.handlers.onError?.(parsed.payload);
      }
    };

    ws.onerror = () => {
      if (this.socket !== ws || this.manualClose) {
        return;
      }
      this.handlers.onConnectionError?.();
    };

    ws.onclose = (event: CloseEvent) => {
      if (this.socket !== ws) {
        return;
      }
      this.socket = null;
      if (!this.manualClose) {
        this.handlers.onConnectionClosed?.(event.code, event.reason);
      }
    };
  }

  disconnect(): void {
    this.manualClose = true;
    this.pendingMessages = [];
    if (this.socket) {
      const ws = this.socket;
      this.socket = null;
      ws.onopen = null;
      ws.onmessage = null;
      ws.onerror = null;
      ws.onclose = null;
      if (
        ws.readyState === WebSocket.OPEN ||
        ws.readyState === WebSocket.CONNECTING
      ) {
        ws.close(1000, 'Client closed');
      }
    }
  }

  joinQueue(level: DifficultyLevel): void {
    this.enqueueOrSend({ type: 'queue.join', payload: { level } });
  }

  leaveQueue(level?: DifficultyLevel): void {
    this.enqueueOrSend({
      type: 'queue.leave',
      payload: level ? { level } : {},
    });
  }

  private enqueueOrSend(event: WsOutgoingEvent): void {
    if (this.socket && this.socket.readyState === WebSocket.OPEN) {
      this.sendRaw(event);
      return;
    }

    if (this.socket && this.socket.readyState === WebSocket.CONNECTING) {
      this.pendingMessages.push(event);
      return;
    }

    if (this.token) {
      this.pendingMessages.push(event);
      this.connect(this.token);
      return;
    }

    this.handlers.onConnectionError?.();
  }

  private sendRaw(event: WsOutgoingEvent): void {
    if (this.socket && this.socket.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify(event));
    }
  }
}
