import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  WsSessionClient,
  type IWsSessionClient,
  type WsConnectionStatus,
} from '../api/ws';
import { useAuth } from './authContext';
import { initMemoryFromState, mergeVisibleCells } from './matchMemory';
import type {
  CellDTO,
  DifficultyLevel,
  Direction,
  MatchFinishedPayload,
  MatchStateDTO,
  WsErrorPayload,
} from '../types/contracts';

export type QueuePhase = 'idle' | 'joining' | 'searching';

export interface ActiveMatchState {
  matchId: string;
  state: MatchStateDTO;
  memory: Map<string, CellDTO>;
  turnSubmitted: boolean;
  pauseDeadlineUtc: string | null;
  finishedResult: MatchFinishedPayload | null;
}

export interface WsSessionContextValue {
  connectionStatus: WsConnectionStatus;
  connectionReason: string | null;
  reconnectAttempt: number;
  queuePhase: QueuePhase;
  queuedLevel: DifficultyLevel | null;
  activeMatch: ActiveMatchState | null;
  lastError: WsErrorPayload | null;
  joinQueue: (level: DifficultyLevel) => void;
  leaveQueue: (level?: DifficultyLevel) => void;
  sendMove: (matchId: string, direction: Direction) => void;
  reconnectNow: () => void;
  clearError: () => void;
  exitMatchView: () => void;
}

const WsSessionContext = createContext<WsSessionContextValue | null>(null);

export interface WsSessionProviderProps {
  children: ReactNode;
  wsClient?: IWsSessionClient;
}

export function WsSessionProvider({ children, wsClient }: WsSessionProviderProps) {
  const { user, token, isAuthenticated } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const locationPathRef = useRef(location.pathname);

  useEffect(() => {
    locationPathRef.current = location.pathname;
  }, [location.pathname]);

  const client = useMemo<IWsSessionClient>(
    () => wsClient ?? new WsSessionClient(),
    [wsClient],
  );

  const [connectionStatus, setConnectionStatus] =
    useState<WsConnectionStatus>('disconnected');
  const [connectionReason, setConnectionReason] = useState<string | null>(null);
  const [reconnectAttempt, setReconnectAttempt] = useState(0);
  const [queuePhase, setQueuePhase] = useState<QueuePhase>('idle');
  const [queuedLevel, setQueuedLevel] = useState<DifficultyLevel | null>(null);
  const [activeMatch, setActiveMatch] = useState<ActiveMatchState | null>(null);
  const [lastError, setLastError] = useState<WsErrorPayload | null>(null);

  const shouldConnect =
    isAuthenticated && token !== null && user !== null && user.role !== 'ADMIN';

  useEffect(() => {
    if (!shouldConnect || !token) {
      client.disconnect();
      setConnectionStatus('disconnected');
      setConnectionReason(null);
      setReconnectAttempt(0);
      setQueuePhase('idle');
      setQueuedLevel(null);
      setActiveMatch(null);
      setLastError(null);
      return;
    }

    client.setHandlers({
      onStatusChange: (status, attempt, reason) => {
        setConnectionStatus(status);
        setReconnectAttempt(attempt);
        setConnectionReason(reason ?? null);
        if (status === 'replaced' || status === 'auth_blocked' || status === 'disconnected') {
          setQueuePhase('idle');
          setQueuedLevel(null);
        }
      },
      onQueueJoined: (payload) => {
        setQueuedLevel(payload.level);
        setQueuePhase('searching');
        setLastError(null);
      },
      onQueueLeft: () => {
        setQueuePhase('idle');
        setQueuedLevel(null);
      },
      onMatchStarted: (payload) => {
        setQueuePhase('idle');
        setQueuedLevel(null);
        setLastError(null);
        setActiveMatch({
          matchId: payload.match_id,
          state: payload.state,
          memory: initMemoryFromState(payload.state),
          turnSubmitted: payload.state.waiting_for_opponent,
          pauseDeadlineUtc: null,
          finishedResult: null,
        });
        navigate(`/match/${payload.match_id}`);
      },
      onTurnAccepted: (payload) => {
        setActiveMatch((prev) => {
          if (!prev || prev.matchId !== payload.match_id) {
            return prev;
          }
          return {
            ...prev,
            turnSubmitted: true,
          };
        });
      },
      onTurnState: (payload) => {
        setLastError(null);
        setActiveMatch((prev) => {
          if (!prev || prev.matchId !== payload.match_id) {
            return {
              matchId: payload.match_id,
              state: payload.state,
              memory: initMemoryFromState(payload.state),
              turnSubmitted: payload.state.waiting_for_opponent,
              pauseDeadlineUtc: null,
              finishedResult: null,
            };
          }
          return {
            ...prev,
            state: payload.state,
            memory: mergeVisibleCells(prev.memory, payload.state.visible_cells),
            turnSubmitted: payload.state.waiting_for_opponent,
            pauseDeadlineUtc: null,
          };
        });
      },
      onPlayerDisconnected: (payload) => {
        setActiveMatch((prev) => {
          if (!prev || prev.matchId !== payload.match_id) {
            return prev;
          }
          return {
            ...prev,
            state: {
              ...prev.state,
              status: 'PAUSED',
            },
            pauseDeadlineUtc: payload.reconnect_deadline_utc,
          };
        });
      },
      onPlayerReconnected: (payload) => {
        setQueuePhase('idle');
        setQueuedLevel(null);
        setLastError(null);
        setActiveMatch({
          matchId: payload.match_id,
          state: payload.state,
          memory: initMemoryFromState(payload.state),
          turnSubmitted: payload.state.waiting_for_opponent,
          pauseDeadlineUtc: null,
          finishedResult: null,
        });
        const targetPath = `/match/${payload.match_id}`;
        if (!locationPathRef.current.startsWith(targetPath)) {
          navigate(targetPath);
        }
      },
      onMatchFinished: (payload) => {
        setActiveMatch((prev) => {
          if (!prev || prev.matchId !== payload.match_id) {
            return prev;
          }
          return {
            ...prev,
            state: {
              ...prev.state,
              status: 'FINISHED',
            },
            turnSubmitted: false,
            pauseDeadlineUtc: null,
            finishedResult: payload,
          };
        });
      },
      onError: (payload) => {
        setLastError(payload);
        setQueuePhase('idle');
        setQueuedLevel(null);
        setActiveMatch((prev) => {
          if (!prev) {
            return prev;
          }
          return {
            ...prev,
            turnSubmitted:
              payload.code === 'TURN_ALREADY_SUBMITTED' ? true : prev.state.waiting_for_opponent,
          };
        });
      },
      onConnectionError: () => {
        setQueuePhase((prev) => (prev === 'joining' || prev === 'searching' ? 'idle' : prev));
      },
    });

    client.connect(token);

    return () => {
      client.disconnect();
    };
  }, [client, navigate, shouldConnect, token]);

  const joinQueue = useCallback(
    (level: DifficultyLevel) => {
      setLastError(null);
      setQueuedLevel(level);
      setQueuePhase('joining');
      client.joinQueue(level);
    },
    [client],
  );

  const leaveQueue = useCallback(
    (level?: DifficultyLevel) => {
      setLastError(null);
      client.leaveQueue(level ?? queuedLevel ?? undefined);
    },
    [client, queuedLevel],
  );

  const sendMove = useCallback(
    (matchId: string, direction: Direction) => {
      setLastError(null);
      const sent = client.sendMove(matchId, direction);
      if (sent) {
        setActiveMatch((prev) => {
          if (!prev || prev.matchId !== matchId) {
            return prev;
          }
          return {
            ...prev,
            turnSubmitted: true,
          };
        });
      }
    },
    [client],
  );

  const reconnectNow = useCallback(() => {
    setLastError(null);
    client.reconnectNow();
  }, [client]);

  const clearError = useCallback(() => {
    setLastError(null);
  }, []);

  const exitMatchView = useCallback(() => {
    setActiveMatch(null);
    setLastError(null);
    navigate('/lobby', { replace: true });
  }, [navigate]);

  const value = useMemo<WsSessionContextValue>(
    () => ({
      connectionStatus,
      connectionReason,
      reconnectAttempt,
      queuePhase,
      queuedLevel,
      activeMatch,
      lastError,
      joinQueue,
      leaveQueue,
      sendMove,
      reconnectNow,
      clearError,
      exitMatchView,
    }),
    [
      connectionStatus,
      connectionReason,
      reconnectAttempt,
      queuePhase,
      queuedLevel,
      activeMatch,
      lastError,
      joinQueue,
      leaveQueue,
      sendMove,
      reconnectNow,
      clearError,
      exitMatchView,
    ],
  );

  return <WsSessionContext.Provider value={value}>{children}</WsSessionContext.Provider>;
}

export function useWsSession(): WsSessionContextValue {
  const ctx = useContext(WsSessionContext);
  if (!ctx) {
    throw new Error('useWsSession must be used inside WsSessionProvider');
  }
  return ctx;
}
