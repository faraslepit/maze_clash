import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { ApiClient } from '../api/client';
import type { IWsSessionClient, WsSessionHandlers } from '../api/ws';
import { AuthProvider } from '../state/authContext';
import { WsSessionProvider } from '../state/wsSessionContext';
import type { DifficultyLevel, Direction, MatchStateDTO, PlayerOutcome } from '../types/contracts';
import { MatchView } from '../views/MatchView';

class MockWsSessionClient implements IWsSessionClient {
  handlers: WsSessionHandlers = {};
  connect = vi.fn<(token: string) => void>();
  disconnect = vi.fn<() => void>();
  reconnectNow = vi.fn<() => void>();
  joinQueue = vi.fn<(level: DifficultyLevel) => void>();
  leaveQueue = vi.fn<(level?: DifficultyLevel) => void>();
  sendMove = vi.fn<(matchId: string, direction: Direction) => boolean>(() => true);

  setHandlers(handlers: WsSessionHandlers): void {
    this.handlers = handlers;
  }
}

function makeState(overrides: Partial<MatchStateDTO> = {}): MatchStateDTO {
  return {
    match_id: 'match-42',
    position: { x: 1, y: 1 },
    opponent_pos: null,
    visible_cells: [
      {
        x: 1,
        y: 1,
        wall_up: false,
        wall_down: false,
        wall_left: false,
        wall_right: false,
        is_exit: false,
      },
    ],
    discovered_cells: [
      {
        x: 1,
        y: 1,
        wall_up: false,
        wall_down: false,
        wall_left: false,
        wall_right: false,
        is_exit: false,
      },
    ],
    maze_width: 14,
    maze_height: 14,
    vision_radius: 2,
    turn_number: 1,
    turn_deadline_utc: new Date(Date.now() + 14000).toISOString(),
    waiting_for_opponent: false,
    status: 'RUNNING',
    ...overrides,
  };
}

async function setupMatchHarness(initialRoute = '/lobby') {
  const mockWs = new MockWsSessionClient();
  const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
    new Response(
      JSON.stringify({
        id: 'u-1',
        username: 'player_one',
        role: 'PLAYER',
        status: 'ACTIVE',
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    ),
  );
  const apiClient = new ApiClient({ fetchImpl: fetchMock });
  apiClient.setToken('match-jwt-token');

  render(
    <MemoryRouter initialEntries={[initialRoute]}>
      <AuthProvider client={apiClient}>
        <WsSessionProvider wsClient={mockWs}>
          <Routes>
            <Route path="/lobby" element={<div>LOBBY_SCREEN</div>} />
            <Route path="/match/:matchId" element={<MatchView />} />
          </Routes>
        </WsSessionProvider>
      </AuthProvider>
    </MemoryRouter>,
  );

  await screen.findByText('LOBBY_SCREEN');
  act(() => {
    mockWs.handlers.onStatusChange?.('connected', 0);
  });
  return { mockWs };
}

describe('MatchView and WsSessionProvider', () => {
  it('sends turn.move with match_id and direction, locks duplicate moves, ignores repeat keys and input focus', async () => {
    const user = userEvent.setup();
    const { mockWs } = await setupMatchHarness('/lobby');

    act(() => {
      mockWs.handlers.onMatchStarted?.({
        match_id: 'match-42',
        state: makeState(),
      });
    });

    // Без доп. действий видны vision_radius и таймер хода
    expect(await screen.findByText('Матч 1×1')).toBeInTheDocument();
    expect(screen.getByText('Радиус видимости')).toBeInTheDocument();
    expect(screen.getByTestId('turn-timer')).toHaveTextContent(/\d+ с/);

    // Repeat-событие клавиатуры игнорируется
    fireEvent.keyDown(window, { key: 'ArrowUp', code: 'ArrowUp', repeat: true });
    expect(mockWs.sendMove).not.toHaveBeenCalled();

    // Фокус в поле ввода игнорируется
    const tempInput = document.createElement('input');
    document.body.appendChild(tempInput);
    tempInput.focus();
    fireEvent.keyDown(tempInput, { key: 'w', code: 'KeyW' });
    expect(mockWs.sendMove).not.toHaveBeenCalled();
    document.body.removeChild(tempInput);

    // Нажатие экранной кнопки отправляет turn.move
    const upBtn = screen.getByRole('button', { name: 'Вверх' });
    await user.click(upBtn);

    expect(mockWs.sendMove).toHaveBeenCalledTimes(1);
    expect(mockWs.sendMove).toHaveBeenCalledWith('match-42', 'UP');

    // После turn.accepted кнопки заблокированы и виден статус ожидания соперника
    act(() => {
      mockWs.handlers.onTurnAccepted?.({ match_id: 'match-42' });
    });

    expect(upBtn).toBeDisabled();
    expect(screen.getAllByText(/Ожидание хода соперника/i).length).toBeGreaterThan(0);

    // Повторный ход с клавиатуры в этом такте не отправляется
    fireEvent.keyDown(window, { key: 'ArrowRight', code: 'ArrowRight' });
    expect(mockWs.sendMove).toHaveBeenCalledTimes(1);

    // После turn.state кнопки снова активны, можно ходить с клавиатуры WASD
    act(() => {
      mockWs.handlers.onTurnState?.({
        match_id: 'match-42',
        state: makeState({ turn_number: 2, position: { x: 1, y: 0 } }),
      });
    });

    expect(screen.getByRole('button', { name: 'Вправо' })).toBeEnabled();
    fireEvent.keyDown(window, { key: 'd', code: 'KeyD' });
    expect(mockWs.sendMove).toHaveBeenCalledTimes(2);
    expect(mockWs.sendMove).toHaveBeenLastCalledWith('match-42', 'RIGHT');
  });

  it('handles pause (player.disconnected), reconnect (player.reconnected) from lobby, and verbatim WS error', async () => {
    const { mockWs } = await setupMatchHarness('/lobby');

    // Игрок после F5 в лобби получает player.reconnected -> редирект на /match/:id и восстановление памяти
    act(() => {
      mockWs.handlers.onPlayerReconnected?.({
        match_id: 'match-77',
        state: makeState({
          match_id: 'match-77',
          turn_number: 5,
          discovered_cells: [
            {
              x: 0,
              y: 0,
              wall_up: true,
              wall_down: false,
              wall_left: true,
              wall_right: false,
              is_exit: false,
            },
            {
              x: 4,
              y: 4,
              wall_up: false,
              wall_down: true,
              wall_left: false,
              wall_right: true,
              is_exit: true,
            },
          ],
        }),
      });
    });

    expect(await screen.findByText('(4, 4)')).toBeInTheDocument();

    // Пауза при обрыве соперника + отсчёт 30 с
    act(() => {
      mockWs.handlers.onPlayerDisconnected?.({
        match_id: 'match-77',
        reconnect_deadline_utc: new Date(Date.now() + 28000).toISOString(),
      });
    });

    expect(screen.getByText('Соперник отключился. Матч на паузе.')).toBeInTheDocument();
    expect(screen.getByText(/Ожидание переподключения: \d+ с/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Вверх' })).toBeDisabled();

    // Ошибка WS выводится дословно
    act(() => {
      mockWs.handlers.onError?.({
        code: 'MATCH_PAUSED',
        message: 'Матч на паузе',
      });
    });
    expect(screen.getByRole('alert')).toHaveTextContent('Матч на паузе');
  });

  it.each<[PlayerOutcome, string, number]>([
    ['WIN', 'Победа', 3],
    ['LOSS', 'Поражение', 0],
    ['DRAW', 'Ничья', 1],
    ['TECH_WIN', 'Техническая победа', 3],
    ['TECH_LOSS', 'Техническое поражение', 0],
    ['ABORTED', 'Матч прерван', 0],
  ])('renders match.finished screen for %s and navigates back to lobby', async (outcome, title, delta) => {
    const user = userEvent.setup();
    const { mockWs } = await setupMatchHarness('/lobby');

    act(() => {
      mockWs.handlers.onMatchStarted?.({
        match_id: 'match-99',
        state: makeState({ match_id: 'match-99' }),
      });
    });

    await screen.findByText('Матч 1×1');

    act(() => {
      mockWs.handlers.onMatchFinished?.({
        match_id: 'match-99',
        outcome,
        points_delta: delta,
      });
    });

    expect(screen.getByRole('region', { name: 'Итог матча' })).toHaveTextContent(title);
    expect(screen.getByRole('region', { name: 'Итог матча' })).toHaveTextContent(
      delta > 0 ? `+${delta}` : `${delta}`,
    );

    await user.click(screen.getByRole('button', { name: 'В лобби' }));
    expect(await screen.findByText('LOBBY_SCREEN')).toBeInTheDocument();
  });
});
