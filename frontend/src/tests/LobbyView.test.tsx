import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { ApiClient } from '../api/client';
import type { IQueueWsClient, QueueWsHandlers } from '../api/queueWs';
import { AuthProvider } from '../state/authContext';
import { LobbyView } from '../views/LobbyView';

function MatchRouteStub() {
  const { matchId } = useParams<{ matchId: string }>();
  return <div>MATCH_PAGE:{matchId}</div>;
}

class MockQueueWsClient implements IQueueWsClient {
  handlers: QueueWsHandlers = {};
  connect = vi.fn<(token: string) => void>();
  disconnect = vi.fn<() => void>();
  joinQueue = vi.fn<(level: 'easy' | 'medium' | 'hard') => void>();
  leaveQueue = vi.fn<(level?: 'easy' | 'medium' | 'hard') => void>();

  setHandlers(handlers: QueueWsHandlers): void {
    this.handlers = handlers;
  }
}

function renderLobby(mockWs: MockQueueWsClient) {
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
  const client = new ApiClient({ fetchImpl: fetchMock });
  client.setToken('lobby-jwt-token');

  return render(
    <MemoryRouter initialEntries={['/lobby']}>
      <AuthProvider client={client}>
        <Routes>
          <Route path="/lobby" element={<LobbyView queueClient={mockWs} />} />
          <Route path="/match/:matchId" element={<MatchRouteStub />} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe('LobbyView', () => {
  it('sends queue.join in exactly 2 clicks ("Старт" -> level), displays waiting status and supports queue.leave', async () => {
    const user = userEvent.setup();
    const mockWs = new MockQueueWsClient();

    renderLobby(mockWs);

    // Клик 1: кнопка «Старт»
    const startBtn = await screen.findByRole('button', { name: 'Старт' });
    await user.click(startBtn);

    // Клик 2: выбор уровня сложности сразу отправляет queue.join
    const mediumBtn = screen.getByRole('button', { name: /Средний/i });
    await user.click(mediumBtn);

    expect(mockWs.joinQueue).toHaveBeenCalledTimes(1);
    expect(mockWs.joinQueue).toHaveBeenCalledWith('medium');

    // Ответ сервера queue.joined -> статус ожидания и кнопка «Отменить поиск»
    act(() => {
      mockWs.handlers.onQueueJoined?.({ level: 'medium' });
    });

    expect(screen.getByText('Ожидание соперника')).toBeInTheDocument();
    const cancelBtn = screen.getByRole('button', { name: 'Отменить поиск' });
    await user.click(cancelBtn);

    expect(mockWs.leaveQueue).toHaveBeenCalledTimes(1);
    expect(mockWs.leaveQueue).toHaveBeenCalledWith('medium');

    act(() => {
      mockWs.handlers.onQueueLeft?.({ reason: 'cancelled' });
    });

    expect(screen.getByRole('button', { name: 'Старт' })).toBeInTheDocument();
  });

  it('renders WS error message verbatim and returns lobby to idle state', async () => {
    const user = userEvent.setup();
    const mockWs = new MockQueueWsClient();

    renderLobby(mockWs);

    await user.click(await screen.findByRole('button', { name: 'Старт' }));
    await user.click(screen.getByRole('button', { name: /Лёгкий/i }));

    act(() => {
      mockWs.handlers.onError?.({
        code: 'ALREADY_IN_QUEUE',
        message: 'Игрок уже находится в очереди поиска',
      });
    });

    expect(screen.getByRole('alert')).toHaveTextContent(
      'Игрок уже находится в очереди поиска',
    );
    expect(screen.getByRole('button', { name: 'Старт' })).toBeInTheDocument();
  });

  it('navigates to match stub route when match.started arrives', async () => {
    const user = userEvent.setup();
    const mockWs = new MockQueueWsClient();

    renderLobby(mockWs);

    await user.click(await screen.findByRole('button', { name: 'Старт' }));
    await user.click(screen.getByRole('button', { name: /Сложный/i }));

    act(() => {
      mockWs.handlers.onMatchStarted?.({
        match_id: 'match-123',
        state: {
          match_id: 'match-123',
          position: { x: 0, y: 0 },
          opponent_pos: null,
          visible_cells: [],
          discovered_cells: [],
          maze_width: 24,
          maze_height: 24,
          vision_radius: 2,
          turn_number: 1,
          turn_deadline_utc: '2026-12-09T00:00:00Z',
          waiting_for_opponent: false,
          status: 'RUNNING',
        },
      });
    });

    expect(await screen.findByText('MATCH_PAGE:match-123')).toBeInTheDocument();
  });
});
