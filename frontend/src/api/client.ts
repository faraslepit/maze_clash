import type {
  AdminMatchesResponseDTO,
  AdminMatchItemDTO,
  AdminUserItemDTO,
  AdminUsersResponseDTO,
  ApiErrorDetail,
  ApiErrorPayload,
  AuthResultDTO,
  CancelMatchRequest,
  ComplaintDTO,
  LeaderboardResponseDTO,
  LoginRequest,
  MatchHistoryResponseDTO,
  MatchStatus,
  ModerationQueueDTO,
  RegisterRequest,
  ResolveComplaintRequest,
  SetModeratorRequest,
  SetUserBlockRequest,
  SubmitComplaintRequest,
  UserDTO,
} from '../types/contracts';

const TOKEN_STORAGE_KEY = 'mc_access_token';

let inMemoryToken: string | null = null;

function readSessionStorageToken(): string | null {
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      return window.sessionStorage.getItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Fallback to in-memory token if sessionStorage is restricted.
  }
  return inMemoryToken;
}

function writeSessionStorageToken(token: string | null): void {
  inMemoryToken = token;
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      if (token === null) {
        window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
      } else {
        window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
      }
    }
  } catch {
    // Ignore storage errors and keep in-memory token.
  }
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details?: ApiErrorDetail[];

  constructor(status: number, code: string, message: string, details?: ApiErrorDetail[]) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export interface ApiClientOptions {
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  onUnauthorized?: () => void;
}

export interface RequestOptions extends RequestInit {
  skipAuth?: boolean;
}

function isApiErrorPayload(value: unknown): value is ApiErrorPayload {
  if (typeof value !== 'object' || value === null) {
    return false;
  }
  const maybeError = (value as { error?: unknown }).error;
  if (typeof maybeError !== 'object' || maybeError === null) {
    return false;
  }
  const body = maybeError as { code?: unknown; message?: unknown };
  return typeof body.code === 'string' && typeof body.message === 'string';
}

export class ApiClient {
  private readonly baseUrl: string;
  private readonly fetchImpl: typeof fetch;
  private onUnauthorized?: () => void;

  constructor(options: ApiClientOptions = {}) {
    this.baseUrl = options.baseUrl ?? '';
    this.fetchImpl = options.fetchImpl ?? ((input, init) => window.fetch(input, init));
    this.onUnauthorized = options.onUnauthorized;
  }

  setUnauthorizedHandler(handler: (() => void) | undefined): void {
    this.onUnauthorized = handler;
  }

  getToken(): string | null {
    return readSessionStorageToken();
  }

  setToken(token: string | null): void {
    writeSessionStorageToken(token);
  }

  clearToken(): void {
    writeSessionStorageToken(null);
  }

  async request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const { skipAuth = false, headers: customHeaders, ...init } = options;
    const headers = new Headers(customHeaders);

    if (init.body !== undefined && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }

    if (!skipAuth) {
      const token = this.getToken();
      if (token) {
        headers.set('Authorization', `Bearer ${token}`);
      }
    }

    let response: Response;
    try {
      response = await this.fetchImpl(`${this.baseUrl}${path}`, {
        ...init,
        headers,
      });
    } catch {
      throw new ApiError(0, 'NETWORK_ERROR', 'Ошибка соединения с сервером');
    }

    let parsedBody: unknown = null;
    const contentType = response.headers.get('content-type') ?? '';
    if (contentType.includes('application/json')) {
      try {
        parsedBody = await response.json();
      } catch {
        parsedBody = null;
      }
    }

    if (!response.ok) {
      if (response.status === 401 && !skipAuth) {
        this.clearToken();
        this.onUnauthorized?.();
      }

      if (isApiErrorPayload(parsedBody)) {
        throw new ApiError(
          response.status,
          parsedBody.error.code,
          parsedBody.error.message,
          parsedBody.error.details,
        );
      }

      throw new ApiError(
        response.status,
        'HTTP_ERROR',
        `Ошибка запроса (${response.status})`,
      );
    }

    return parsedBody as T;
  }

  register(payload: RegisterRequest): Promise<UserDTO> {
    return this.request<UserDTO>('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify(payload),
      skipAuth: true,
    });
  }

  login(payload: LoginRequest): Promise<AuthResultDTO> {
    return this.request<AuthResultDTO>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify(payload),
      skipAuth: true,
    });
  }

  me(): Promise<UserDTO> {
    return this.request<UserDTO>('/api/auth/me', {
      method: 'GET',
    });
  }

  getLeaderboard(page = 1, pageSize = 20): Promise<LeaderboardResponseDTO> {
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
    });
    return this.request<LeaderboardResponseDTO>(`/api/leaderboard?${params.toString()}`, {
      method: 'GET',
    });
  }

  submitComplaint(payload: SubmitComplaintRequest): Promise<ComplaintDTO> {
    return this.request<ComplaintDTO>('/api/complaints', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  getModerationComplaints(): Promise<ModerationQueueDTO> {
    return this.request<ModerationQueueDTO>('/api/moderation/complaints', {
      method: 'GET',
    });
  }

  claimComplaint(complaintId: string): Promise<ComplaintDTO> {
    return this.request<ComplaintDTO>(`/api/moderation/complaints/${complaintId}/claim`, {
      method: 'POST',
    });
  }

  resolveComplaint(
    complaintId: string,
    payload: ResolveComplaintRequest,
  ): Promise<ComplaintDTO> {
    return this.request<ComplaintDTO>(`/api/moderation/complaints/${complaintId}/resolve`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  getAdminUsers(q?: string, page = 1, pageSize = 50): Promise<AdminUsersResponseDTO> {
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
    });
    if (q && q.trim()) {
      params.set('q', q.trim());
    }
    return this.request<AdminUsersResponseDTO>(`/api/admin/users?${params.toString()}`, {
      method: 'GET',
    });
  }

  setUserBlock(userId: string, payload: SetUserBlockRequest): Promise<AdminUserItemDTO> {
    return this.request<AdminUserItemDTO>(`/api/admin/users/${userId}/status`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  }

  setModeratorRole(userId: string, payload: SetModeratorRequest): Promise<AdminUserItemDTO> {
    return this.request<AdminUserItemDTO>(`/api/admin/users/${userId}/role`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  }

  getAdminMatches(
    status?: MatchStatus | '',
    page = 1,
    pageSize = 50,
  ): Promise<AdminMatchesResponseDTO> {
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
    });
    if (status) {
      params.set('status', status);
    }
    return this.request<AdminMatchesResponseDTO>(`/api/admin/matches?${params.toString()}`, {
      method: 'GET',
    });
  }

  cancelMatchResult(matchId: string, payload: CancelMatchRequest): Promise<AdminMatchItemDTO> {
    return this.request<AdminMatchItemDTO>(`/api/admin/matches/${matchId}/cancel`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  getMatchHistory(page = 1, pageSize = 20): Promise<MatchHistoryResponseDTO> {
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
    });
    return this.request<MatchHistoryResponseDTO>(`/api/matches/history?${params.toString()}`, {
      method: 'GET',
    });
  }
}

export const apiClient = new ApiClient();
