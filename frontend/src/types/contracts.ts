export type UserRole = 'PLAYER' | 'MODERATOR' | 'ADMIN';
export type UserStatus = 'ACTIVE' | 'BLOCKED';
export type DifficultyLevel = 'easy' | 'medium' | 'hard';
export type Direction = 'UP' | 'DOWN' | 'LEFT' | 'RIGHT';
export type MatchStatus = 'RUNNING' | 'PAUSED' | 'FINISHED' | 'CANCELLED';
export type MatchOutcome = 'WIN' | 'DRAW' | 'TECH_WIN' | 'ABORTED';
export type PlayerOutcome = 'WIN' | 'LOSS' | 'DRAW' | 'TECH_WIN' | 'TECH_LOSS' | 'ABORTED';
export type ComplaintStatus = 'SUBMITTED' | 'IN_REVIEW' | 'RESOLVED';
export type ComplaintDecision = 'BAN' | 'REJECT';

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

export interface TurnAcceptedPayload {
  match_id: string;
}

export interface TurnStatePayload {
  match_id: string;
  state: MatchStateDTO;
}

export interface PlayerDisconnectedPayload {
  match_id: string;
  reconnect_deadline_utc: string;
}

export interface PlayerReconnectedPayload {
  match_id: string;
  state: MatchStateDTO;
}

export interface MatchFinishedPayload {
  match_id: string;
  outcome: PlayerOutcome;
  points_delta: number;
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
  | { type: 'turn.accepted'; payload: TurnAcceptedPayload }
  | { type: 'turn.state'; payload: TurnStatePayload }
  | { type: 'player.disconnected'; payload: PlayerDisconnectedPayload }
  | { type: 'player.reconnected'; payload: PlayerReconnectedPayload }
  | { type: 'match.finished'; payload: MatchFinishedPayload }
  | { type: 'error'; payload: WsErrorPayload };

export type WsOutgoingEvent =
  | { type: 'pong'; payload: Record<string, never> }
  | { type: 'queue.join'; payload: { level: DifficultyLevel } }
  | { type: 'queue.leave'; payload: { level?: DifficultyLevel } }
  | { type: 'turn.move'; payload: { match_id: string; direction: Direction } };

export interface LeaderboardEntryDTO {
  rank: number;
  user_id: string;
  username: string;
  total_points: number;
}

export interface CurrentUserRankDTO {
  user_id: string;
  username: string;
  total_points: number;
  rank: number;
}

export interface LeaderboardResponseDTO {
  page: number;
  page_size: number;
  total_items: number;
  total_pages: number;
  items: LeaderboardEntryDTO[];
  current_user: CurrentUserRankDTO | null;
}

export interface SubmitComplaintRequest {
  match_id: string;
  reason: string;
}

export interface ResolveComplaintRequest {
  decision: ComplaintDecision;
  resolution_note?: string;
}

export interface ComplaintDTO {
  id: string;
  match_id: string;
  reporter_id: string;
  accused_id: string;
  moderator_id: string | null;
  reason: string;
  status: ComplaintStatus;
  decision: ComplaintDecision | null;
  created_at: string;
  resolved_at: string | null;
}

export interface ModerationComplaintItemDTO {
  id: string;
  match_id: string;
  reporter_id: string;
  reporter_username: string;
  accused_id: string;
  accused_username: string;
  moderator_id: string | null;
  reason: string;
  status: ComplaintStatus;
  decision: ComplaintDecision | null;
  match_level: DifficultyLevel | null;
  match_outcome: MatchOutcome | null;
  can_claim: boolean;
  created_at: string;
  resolved_at: string | null;
}

export interface ModerationQueueDTO {
  submitted: ModerationComplaintItemDTO[];
  in_review: ModerationComplaintItemDTO[];
}

export interface AdminUserItemDTO {
  id: string;
  username: string;
  role: UserRole;
  status: UserStatus;
  total_points: number;
  created_at: string;
}

export interface AdminUsersResponseDTO {
  page: number;
  page_size: number;
  total_items: number;
  total_pages: number;
  items: AdminUserItemDTO[];
}

export interface SetUserBlockRequest {
  blocked: boolean;
  reason?: string;
}

export interface SetModeratorRequest {
  is_moderator: boolean;
}

export interface AdminMatchItemDTO {
  id: string;
  player1_id: string;
  player1_username: string;
  player2_id: string;
  player2_username: string;
  level: DifficultyLevel;
  status: MatchStatus;
  outcome: MatchOutcome | null;
  winner_id: string | null;
  p1_points: number;
  p2_points: number;
  cancelled_by: string | null;
  cancel_reason: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface AdminMatchesResponseDTO {
  page: number;
  page_size: number;
  total_items: number;
  total_pages: number;
  items: AdminMatchItemDTO[];
}

export interface CancelMatchRequest {
  reason: string;
}

export interface MatchHistoryItemDTO {
  match_id: string;
  level: DifficultyLevel;
  status: MatchStatus;
  is_cancelled: boolean;
  outcome: PlayerOutcome;
  points_delta: number;
  cancel_reason: string | null;
  opponent_id: string;
  opponent_username: string;
  has_complaint: boolean;
  created_at: string;
  finished_at: string | null;
}

export interface MatchHistoryResponseDTO {
  page: number;
  page_size: number;
  total_items: number;
  total_pages: number;
  items: MatchHistoryItemDTO[];
}
