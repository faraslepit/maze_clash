import type { DifficultyLevel } from '../types/contracts';
import {
  WsSessionClient,
  type WebSocketFactory,
  type WsSessionHandlers,
} from './ws';

export type QueueWsHandlers = WsSessionHandlers;

export interface IQueueWsClient {
  connect(token: string): void;
  disconnect(): void;
  joinQueue(level: DifficultyLevel): void;
  leaveQueue(level?: DifficultyLevel): void;
  setHandlers(handlers: QueueWsHandlers): void;
}

export { WsSessionClient as QueueWsClient, type WebSocketFactory };
