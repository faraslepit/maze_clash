export type UserRole = 'PLAYER' | 'MODERATOR' | 'ADMIN';
export type UserStatus = 'ACTIVE' | 'BLOCKED';
export type DifficultyLevel = 'easy' | 'medium' | 'hard';
export type Direction = 'UP' | 'DOWN' | 'LEFT' | 'RIGHT';
export type MatchStatus = 'RUNNING' | 'PAUSED' | 'FINISHED' | 'CANCELLED';
export type PlayerOutcome = 'WIN' | 'LOSS' | 'DRAW' | 'TECH_WIN' | 'TECH_LOSS' | 'ABORTED';

export interface UserDTO {
  id: string;
  username: string;
  role: UserRole;
  status: UserStatus;
}

export interface AuthResultDTO {
  access_token: string;
  token_type: string;
  user: UserDTO;
}

export interface RegisterRequest {
  username: string;
  password: string;
  password_confirm: string;
}

export interface LoginRequest {
  username: string;
  password: string;
}

export interface ApiErrorDetail {
  field: string;
  message: string;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  details?: ApiErrorDetail[];
}

export interface ApiErrorPayload {
  error: ApiErrorBody;
}

export interface Position {
  x: number;
  y: number;
}

export interface CellDTO {
  x: number;
  y: number;
  wall_up: boolean;
  wall_down: boolean;
  wall_left: boolean;
  wall_right: boolean;
  is_exit: boolean;
}

export interface MatchStateDTO {
  match_id: string;
  position: Position;
  opponent_pos: Position | null;
  visible_cells: CellDTO[];
  discovered_cells?: CellDTO[] | null;
  maze_width: number;
  maze_height: number;
  vision_radius: number;
  turn_number: number;
  turn_deadline_utc: string;
  waiting_for_opponent: boolean;
  status: MatchStatus;
}

export interface QueueJoinedPayload {
  level: DifficultyLevel;
}

export interface QueueLeftPayload {
  reason: string;
}

export interface MatchStartedPayload {
  match_id: string;
  state: MatchStateDTO;
}

export interface WsErrorPayload {
  code: string;
  message: string;
}

export type WsIncomingEvent =
  | { type: 'ping'; payload: Record<string, never> }
  | { type: 'queue.joined'; payload: QueueJoinedPayload }
  | { type: 'queue.left'; payload: QueueLeftPayload }
  | { type: 'match.started'; payload: MatchStartedPayload }
  | { type: 'error'; payload: WsErrorPayload };

export type WsOutgoingEvent =
  | { type: 'pong'; payload: Record<string, never> }
  | { type: 'queue.join'; payload: { level: DifficultyLevel } }
  | { type: 'queue.leave'; payload: { level?: DifficultyLevel } };
