import { describe, expect, it, vi } from 'vitest';
import { ApiClient, ApiError } from '../api/client';
import { QueueWsClient } from '../api/queueWs';
import { WsSessionClient, type WsConnectionStatus } from '../api/ws';

interface FakeSocket {
  readyState: number;
  onopen: ((ev: Event) => void) | null;
  onmessage: ((ev: MessageEvent) => void) | null;
  onerror: ((ev: Event) => void) | null;
  onclose: ((ev: CloseEvent) => void) | null;
  send: ReturnType<typeof vi.fn>;
  close: ReturnType<typeof vi.fn>;
}

function createSocketFactory() {
  const sockets: FakeSocket[] = [];
  const factory = vi.fn((_url: string) => {
    const sock: FakeSocket = {
      readyState: WebSocket.CONNECTING,
      onopen: null,
      onmessage: null,
      onerror: null,
      onclose: null,
      send: vi.fn(),
      close: vi.fn(),
    };
    sockets.push(sock);
    return sock as unknown as WebSocket;
  });
  return { sockets, factory };
}

describe('ApiClient', () => {
  it('attaches Bearer JWT from sessionStorage on authenticated requests', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(
        JSON.stringify({
          id: 'u-1',
          username: 'player_one',
          role: 'PLAYER',
          status: 'ACTIVE',
        }),
        {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        },
      ),
    );

    const client = new ApiClient({ fetchImpl: fetchMock });
    client.setToken('jwt-secret-token-value');

    const profile = await client.me();
    expect(profile.username).toBe('player_one');

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, init] = fetchMock.mock.calls[0];
    const headers = init?.headers as Headers;
    expect(headers.get('Authorization')).toBe('Bearer jwt-secret-token-value');
  });

  it('logs out and clears token on 401 response and throws ApiError with server message', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: 'UNAUTHORIZED',
            message: 'Недействительный токен',
          },
        }),
        {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        },
      ),
    );

    const onUnauthorized = vi.fn();
    const client = new ApiClient({ fetchImpl: fetchMock, onUnauthorized });
    client.setToken('expired-jwt-token');

    await expect(client.me()).rejects.toMatchObject({
      name: 'ApiError',
      status: 401,
      code: 'UNAUTHORIZED',
      message: 'Недействительный токен',
    });

    expect(onUnauthorized).toHaveBeenCalledTimes(1);
    expect(client.getToken()).toBeNull();
  });

  it('never writes tokens or passwords to console', async () => {
    const logSpy = vi.spyOn(console, 'log').mockImplementation(() => {});
    const infoSpy = vi.spyOn(console, 'info').mockImplementation(() => {});
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    const secretPassword = 'VerySecretPassword123';
    const secretToken = 'jwt.secret.token.payload';

    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(
        JSON.stringify({
          access_token: secretToken,
          token_type: 'bearer',
          user: { id: 'u-1', username: 'alice', role: 'PLAYER', status: 'ACTIVE' },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );

    const client = new ApiClient({ fetchImpl: fetchMock });
    await client.login({ username: 'alice', password: secretPassword });

    const allCalls = [
      ...logSpy.mock.calls,
      ...infoSpy.mock.calls,
      ...warnSpy.mock.calls,
      ...errorSpy.mock.calls,
    ].flatMap((args) => args.map((item) => String(item)));

    expect(allCalls.some((msg) => msg.includes(secretPassword))).toBe(false);
    expect(allCalls.some((msg) => msg.includes(secretToken))).toBe(false);
  });

  it('keeps ApiError instance when server returns standard error JSON', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: 'ACCOUNT_BLOCKED',
            message: 'Учётная запись заблокирована',
          },
        }),
        { status: 403, headers: { 'Content-Type': 'application/json' } },
      ),
    );

    const client = new ApiClient({ fetchImpl: fetchMock });
    await expect(client.login({ username: 'bob', password: 'Password123' })).rejects.toBeInstanceOf(
      ApiError,
    );
  });
});

describe('QueueWsClient / WsSessionClient', () => {
  it('responds with pong on ping and flushes queued queue.join on open without logging token', () => {
    const logSpy = vi.spyOn(console, 'log').mockImplementation(() => {});
    const infoSpy = vi.spyOn(console, 'info').mockImplementation(() => {});
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    const { sockets, factory } = createSocketFactory();
    const client = new QueueWsClient(factory);

    const onQueueJoined = vi.fn();
    client.setHandlers({ onQueueJoined });
    client.connect('ws-secret-jwt-token');
    client.joinQueue('medium');

    const sock = sockets[0];
    expect(sock.send).not.toHaveBeenCalled();

    sock.readyState = WebSocket.OPEN;
    sock.onopen?.(new Event('open'));
    expect(sock.send).toHaveBeenCalledWith(
      JSON.stringify({ type: 'queue.join', payload: { level: 'medium' } }),
    );

    sock.onmessage?.(
      new MessageEvent('message', { data: JSON.stringify({ type: 'ping', payload: {} }) }),
    );
    expect(sock.send).toHaveBeenCalledWith(JSON.stringify({ type: 'pong', payload: {} }));

    sock.onmessage?.(
      new MessageEvent('message', {
        data: JSON.stringify({ type: 'queue.joined', payload: { level: 'medium' } }),
      }),
    );
    expect(onQueueJoined).toHaveBeenCalledWith({ level: 'medium' });

    const allCalls = [
      ...logSpy.mock.calls,
      ...infoSpy.mock.calls,
      ...warnSpy.mock.calls,
      ...errorSpy.mock.calls,
    ].flatMap((args) => args.map((item) => String(item)));
    expect(allCalls.some((msg) => msg.includes('ws-secret-jwt-token'))).toBe(false);
  });

  it('reconnects with exponential backoff and stops after max attempts', () => {
    vi.useFakeTimers();
    try {
      const { sockets, factory } = createSocketFactory();
      const statuses: WsConnectionStatus[] = [];
      const client = new WsSessionClient({
        wsFactory: factory,
        initialReconnectDelayMs: 500,
        maxReconnectDelayMs: 5000,
        maxReconnectAttempts: 2,
      });

      client.setHandlers({
        onStatusChange: (status) => statuses.push(status),
      });

      client.connect('token-1');
      expect(factory).toHaveBeenCalledTimes(1);

      // Первый обрыв -> задержка 500 мс
      sockets[0].onclose?.({ code: 1006, reason: '' } as CloseEvent);
      expect(statuses).toContain('reconnecting');
      vi.advanceTimersByTime(499);
      expect(factory).toHaveBeenCalledTimes(1);
      vi.advanceTimersByTime(1);
      expect(factory).toHaveBeenCalledTimes(2);

      // Второй обрыв -> задержка 1000 мс
      sockets[1].onclose?.({ code: 1006, reason: '' } as CloseEvent);
      vi.advanceTimersByTime(999);
      expect(factory).toHaveBeenCalledTimes(2);
      vi.advanceTimersByTime(1);
      expect(factory).toHaveBeenCalledTimes(3);

      // Третий обрыв -> лимит исчерпан, переход в disconnected
      sockets[2].onclose?.({ code: 1006, reason: '' } as CloseEvent);
      expect(statuses[statuses.length - 1]).toBe('disconnected');
      vi.advanceTimersByTime(10000);
      expect(factory).toHaveBeenCalledTimes(3);
    } finally {
      vi.useRealTimers();
    }
  });

  it.each([
    [4000, 'replaced'],
    [1008, 'auth_blocked'],
  ] as const)(
    'does not auto-reconnect when server closes with code %i (%s)',
    (closeCode, expectedStatus) => {
      vi.useFakeTimers();
      try {
        const { sockets, factory } = createSocketFactory();
        const statuses: WsConnectionStatus[] = [];
        const client = new WsSessionClient({ wsFactory: factory });
        client.setHandlers({
          onStatusChange: (status) => statuses.push(status),
        });

        client.connect('token-2');
        sockets[0].readyState = WebSocket.OPEN;
        sockets[0].onopen?.(new Event('open'));
        sockets[0].onclose?.({ code: closeCode, reason: 'closed by policy' } as CloseEvent);

        vi.advanceTimersByTime(30000);
        expect(factory).toHaveBeenCalledTimes(1);
        expect(statuses[statuses.length - 1]).toBe(expectedStatus);
      } finally {
        vi.useRealTimers();
      }
    },
  );
});
