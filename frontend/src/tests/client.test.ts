import { describe, expect, it, vi } from 'vitest';
import { ApiClient, ApiError } from '../api/client';
import { QueueWsClient } from '../api/queueWs';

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

describe('QueueWsClient', () => {
  it('responds with pong on ping and flushes queued queue.join on open without logging token', () => {
    const logSpy = vi.spyOn(console, 'log').mockImplementation(() => {});
    const infoSpy = vi.spyOn(console, 'info').mockImplementation(() => {});
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    const sent: string[] = [];
    let fakeSocket: {
      readyState: number;
      onopen: ((ev: Event) => void) | null;
      onmessage: ((ev: MessageEvent) => void) | null;
      onerror: ((ev: Event) => void) | null;
      onclose: ((ev: CloseEvent) => void) | null;
      send: (data: string) => void;
      close: (code?: number, reason?: string) => void;
    } | null = null;

    const client = new QueueWsClient((_url) => {
      fakeSocket = {
        readyState: WebSocket.CONNECTING,
        onopen: null,
        onmessage: null,
        onerror: null,
        onclose: null,
        send: (data) => sent.push(data),
        close: vi.fn(),
      };
      return fakeSocket as unknown as WebSocket;
    });

    const onQueueJoined = vi.fn();
    client.setHandlers({ onQueueJoined });
    client.connect('ws-secret-jwt-token');
    client.joinQueue('medium');

    expect(sent).toHaveLength(0);
    fakeSocket!.readyState = WebSocket.OPEN;
    fakeSocket!.onopen?.(new Event('open'));
    expect(sent).toEqual([JSON.stringify({ type: 'queue.join', payload: { level: 'medium' } })]);

    fakeSocket!.onmessage?.(
      new MessageEvent('message', { data: JSON.stringify({ type: 'ping', payload: {} }) }),
    );
    expect(sent).toContain(JSON.stringify({ type: 'pong', payload: {} }));

    fakeSocket!.onmessage?.(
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
});
