import { WS_RECONNECT_CONFIG } from '../constants/game';
import type {
  DifficultyLevel,
  Direction,
  MatchFinishedPayload,
  MatchStartedPayload,
  PlayerDisconnectedPayload,
  PlayerReconnectedPayload,
  QueueJoinedPayload,
  QueueLeftPayload,
  TurnAcceptedPayload,
  TurnStatePayload,
  WsErrorPayload,
  WsIncomingEvent,
  WsOutgoingEvent,
} from '../types/contracts';

export type WsConnectionStatus =
  | 'disconnected'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'replaced'
  | 'auth_blocked';

export interface WsSessionHandlers {
  onStatusChange?: (status: WsConnectionStatus, attempt: number, reason?: string) => void;
  onQueueJoined?: (payload: QueueJoinedPayload) => void;
  onQueueLeft?: (payload: QueueLeftPayload) => void;
  onMatchStarted?: (payload: MatchStartedPayload) => void;
  onTurnAccepted?: (payload: TurnAcceptedPayload) => void;
  onTurnState?: (payload: TurnStatePayload) => void;
  onPlayerDisconnected?: (payload: PlayerDisconnectedPayload) => void;
  onPlayerReconnected?: (payload: PlayerReconnectedPayload) => void;
  onMatchFinished?: (payload: MatchFinishedPayload) => void;
  onError?: (payload: WsErrorPayload) => void;
  onConnectionClosed?: (code: number, reason: string) => void;
  onConnectionError?: () => void;
}

export interface IWsSessionClient {
  connect(token: string): void;
  disconnect(): void;
  reconnectNow(): void;
  joinQueue(level: DifficultyLevel): void;
  leaveQueue(level?: DifficultyLevel): void;
  sendMove(matchId: string, direction: Direction): boolean;
  setHandlers(handlers: WsSessionHandlers): void;
}

export type WebSocketFactory = (url: string) => WebSocket;

export interface WsSessionClientOptions {
  wsFactory?: WebSocketFactory;
  initialReconnectDelayMs?: number;
  maxReconnectDelayMs?: number;
  maxReconnectAttempts?: number;
}

function buildWebSocketUrl(token: string): string {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}/ws?token=${encodeURIComponent(token)}`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

export function computeReconnectDelayMs(
  attempt: number,
  initialDelayMs: number = WS_RECONNECT_CONFIG.INITIAL_DELAY_MS,
  maxDelayMs: number = WS_RECONNECT_CONFIG.MAX_DELAY_MS,
): number {
  return Math.min(initialDelayMs * 2 ** Math.max(0, attempt), maxDelayMs);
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
    case 'turn.accepted':
      return {
        type: 'turn.accepted',
        payload: parsed.payload as unknown as TurnAcceptedPayload,
      };
    case 'turn.state':
      return {
        type: 'turn.state',
        payload: parsed.payload as unknown as TurnStatePayload,
      };
    case 'player.disconnected':
      return {
        type: 'player.disconnected',
        payload: parsed.payload as unknown as PlayerDisconnectedPayload,
      };
    case 'player.reconnected':
      return {
        type: 'player.reconnected',
        payload: parsed.payload as unknown as PlayerReconnectedPayload,
      };
    case 'match.finished':
      return {
        type: 'match.finished',
        payload: parsed.payload as unknown as MatchFinishedPayload,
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
 * Полноценный клиент WebSocket (/ws?token=<JWT>) для очереди и синхронного матча (Шаг 4.5).
 * Управляет одним соединением на приложение, heartbeat ping/pong и переподключением с экспоненциальной задержкой.
 */
export class WsSessionClient implements IWsSessionClient {
  private readonly wsFactory: WebSocketFactory;
  private readonly initialReconnectDelayMs: number;
  private readonly maxReconnectDelayMs: number;
  private readonly maxReconnectAttempts: number;

  private socket: WebSocket | null = null;
  private token: string | null = null;
  private pendingMessages: WsOutgoingEvent[] = [];
  private handlers: WsSessionHandlers = {};
  private manualClose = false;
  private reconnectTimer: number | null = null;
  private reconnectAttempt = 0;

  constructor(options: WsSessionClientOptions | WebSocketFactory = {}) {
    if (typeof options === 'function') {
      this.wsFactory = options;
      this.initialReconnectDelayMs = WS_RECONNECT_CONFIG.INITIAL_DELAY_MS;
      this.maxReconnectDelayMs = WS_RECONNECT_CONFIG.MAX_DELAY_MS;
      this.maxReconnectAttempts = WS_RECONNECT_CONFIG.MAX_ATTEMPTS;
    } else {
      this.wsFactory = options.wsFactory ?? ((url) => new window.WebSocket(url));
      this.initialReconnectDelayMs =
        options.initialReconnectDelayMs ?? WS_RECONNECT_CONFIG.INITIAL_DELAY_MS;
      this.maxReconnectDelayMs =
        options.maxReconnectDelayMs ?? WS_RECONNECT_CONFIG.MAX_DELAY_MS;
      this.maxReconnectAttempts =
        options.maxReconnectAttempts ?? WS_RECONNECT_CONFIG.MAX_ATTEMPTS;
    }
  }

  setHandlers(handlers: WsSessionHandlers): void {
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

    this.clearReconnectTimer();
    this.closeCurrentSocket();
    this.token = token;
    this.manualClose = false;
    this.reconnectAttempt = 0;
    this.openSocket(token, 'connecting');
  }

  reconnectNow(): void {
    if (!this.token) {
      return;
    }
    this.clearReconnectTimer();
    this.closeCurrentSocket();
    this.manualClose = false;
    this.reconnectAttempt = 0;
    this.openSocket(this.token, 'connecting');
  }

  disconnect(): void {
    this.manualClose = true;
    this.clearReconnectTimer();
    this.pendingMessages = [];
    this.closeCurrentSocket();
    this.handlers.onStatusChange?.('disconnected', 0);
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

  sendMove(matchId: string, direction: Direction): boolean {
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) {
      this.handlers.onConnectionError?.();
      return false;
    }
    this.sendRaw({
      type: 'turn.move',
      payload: { match_id: matchId, direction },
    });
    return true;
  }

  private openSocket(token: string, initialStatus: WsConnectionStatus): void {
    this.handlers.onStatusChange?.(initialStatus, this.reconnectAttempt);
    const ws = this.wsFactory(buildWebSocketUrl(token));
    this.socket = ws;

    ws.onopen = () => {
      if (this.socket !== ws) {
        return;
      }
      this.reconnectAttempt = 0;
      this.handlers.onStatusChange?.('connected', 0);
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

      switch (parsed.type) {
        case 'ping':
          this.sendRaw({ type: 'pong', payload: {} });
          return;
        case 'queue.joined':
          this.handlers.onQueueJoined?.(parsed.payload);
          return;
        case 'queue.left':
          this.handlers.onQueueLeft?.(parsed.payload);
          return;
        case 'match.started':
          this.handlers.onMatchStarted?.(parsed.payload);
          return;
        case 'turn.accepted':
          this.handlers.onTurnAccepted?.(parsed.payload);
          return;
        case 'turn.state':
          this.handlers.onTurnState?.(parsed.payload);
          return;
        case 'player.disconnected':
          this.handlers.onPlayerDisconnected?.(parsed.payload);
          return;
        case 'player.reconnected':
          this.handlers.onPlayerReconnected?.(parsed.payload);
          return;
        case 'match.finished':
          this.handlers.onMatchFinished?.(parsed.payload);
          return;
        case 'error':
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
      if (this.manualClose) {
        return;
      }

      this.handlers.onConnectionClosed?.(event.code, event.reason);

      // Коды 4000 (заменён другой вкладкой) и 1008 (отказ авторизации/политики) не переподключаются автоматически.
      if (event.code === 4000) {
        this.handlers.onStatusChange?.(
          'replaced',
          this.reconnectAttempt,
          event.reason || 'Соединение перенесено в другую вкладку',
        );
        return;
      }

      if (event.code === 1008) {
        this.handlers.onStatusChange?.(
          'auth_blocked',
          this.reconnectAttempt,
          event.reason || 'Соединение отклонено сервером',
        );
        return;
      }

      this.scheduleReconnect();
    };
  }

  private scheduleReconnect(): void {
    if (!this.token || this.reconnectAttempt >= this.maxReconnectAttempts) {
      this.handlers.onStatusChange?.(
        'disconnected',
        this.reconnectAttempt,
        'Не удалось восстановить соединение',
      );
      return;
    }

    const delayMs = computeReconnectDelayMs(
      this.reconnectAttempt,
      this.initialReconnectDelayMs,
      this.maxReconnectDelayMs,
    );
    this.reconnectAttempt += 1;
    this.handlers.onStatusChange?.('reconnecting', this.reconnectAttempt);

    const tokenSnapshot = this.token;
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      if (!this.manualClose && this.token === tokenSnapshot) {
        this.openSocket(tokenSnapshot, 'reconnecting');
      }
    }, delayMs);
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  private closeCurrentSocket(): void {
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
