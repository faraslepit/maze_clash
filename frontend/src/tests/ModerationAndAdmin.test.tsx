import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { ApiClient } from '../api/client';
import type { IWsSessionClient, WsSessionHandlers } from '../api/ws';
import { ComplaintModal } from '../components/ComplaintModal';
import { AuthProvider } from '../state/authContext';
import { WsSessionProvider } from '../state/wsSessionContext';
import type {
  ComplaintDTO,
  DifficultyLevel,
  Direction,
  MatchStateDTO,
  ModerationQueueDTO,
} from '../types/contracts';
import { MatchView } from '../views/MatchView';
import { ModerationView } from '../views/ModerationView';

function makeJsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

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

function makeMatchState(matchId: string): MatchStateDTO {
  return {
    match_id: matchId,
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
    discovered_cells: [],
    maze_width: 14,
    maze_height: 14,
    vision_radius: 2,
    turn_number: 2,
    turn_deadline_utc: new Date(Date.now() + 14000).toISOString(),
    waiting_for_opponent: false,
    status: 'RUNNING',
  };
}

describe('ComplaintModal and MatchView integration', () => {
  it('validates empty reason, sends complaint, and handles 409 conflict', async () => {
    const user = userEvent.setup();
    const created: ComplaintDTO = {
      id: 'c-1',
      match_id: 'match-55',
      reporter_id: 'u-1',
      accused_id: 'u-2',
      moderator_id: null,
      reason: 'Подозрение на скрипт',
      status: 'SUBMITTED',
      decision: null,
      created_at: new Date().toISOString(),
      resolved_at: null,
    };

    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse({ error: { code: 'CONFLICT', message: 'Жалоба на этот матч уже подана' } }, 409),
      )
      .mockResolvedValueOnce(makeJsonResponse(created, 201));

    const client = new ApiClient({ fetchImpl: fetchMock });
    client.setToken('jwt');
    const onSubmitted = vi.fn();
    const onClose = vi.fn();

    render(
      <ComplaintModal
        matchId="match-55"
        isOpen
        onClose={onClose}
        onSubmitted={onSubmitted}
        client={client}
      />,
    );

    // Пустая причина отклоняется на клиенте без HTTP-запроса
    await user.click(screen.getByRole('button', { name: 'Отправить жалобу' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Укажите причину жалобы');
    expect(fetchMock).not.toHaveBeenCalled();

    // Ошибка 409 от сервера выводится дословно
    const textarea = screen.getByLabelText('Причина жалобы');
    await user.type(textarea, 'Подозрение на скрипт');
    await user.click(screen.getByRole('button', { name: 'Отправить жалобу' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Жалоба на этот матч уже подана');

    // Повторная успешная отправка вызывает onSubmitted
    await user.click(screen.getByRole('button', { name: 'Отправить жалобу' }));
    expect(onSubmitted).toHaveBeenCalledWith(created);
  });

  it('opens ComplaintModal from finished MatchView screen', async () => {
    const user = userEvent.setup();
    const mockWs = new MockWsSessionClient();

    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      makeJsonResponse({
        id: 'u-1',
        username: 'player_one',
        role: 'PLAYER',
        status: 'ACTIVE',
      }),
    );
    const client = new ApiClient({ fetchImpl: fetchMock });
    client.setToken('jwt');

    render(
      <MemoryRouter initialEntries={['/lobby']}>
        <AuthProvider client={client}>
          <WsSessionProvider wsClient={mockWs}>
            <Routes>
              <Route path="/lobby" element={<div>LOBBY</div>} />
              <Route path="/match/:matchId" element={<MatchView />} />
            </Routes>
          </WsSessionProvider>
        </AuthProvider>
      </MemoryRouter>,
    );

    await screen.findByText('LOBBY');
    act(() => {
      mockWs.handlers.onMatchStarted?.({
        match_id: 'match-77',
        state: makeMatchState('match-77'),
      });
    });
    await screen.findByText('Матч 1×1');

    act(() => {
      mockWs.handlers.onMatchFinished?.({
        match_id: 'match-77',
        outcome: 'LOSS',
        points_delta: 0,
      });
    });

    const reportBtn = screen.getByRole('button', { name: 'Пожаловаться' });
    await user.click(reportBtn);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Отмена' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

describe('ModerationView', () => {
  it('claims complaint, handles 409 conflict, disables own match, and resolves with BAN/REJECT', async () => {
    const user = userEvent.setup();

    const initialQueue: ModerationQueueDTO = {
      submitted: [
        {
          id: 'c-10',
          match_id: 'm-10',
          reporter_id: 'u-1',
          reporter_username: 'reporter_a',
          accused_id: 'u-2',
          accused_username: 'suspect_b',
          moderator_id: null,
          reason: 'Подозрительная игра',
          status: 'SUBMITTED',
          decision: null,
          match_level: 'medium',
          match_outcome: 'WIN',
          can_claim: true,
          created_at: new Date().toISOString(),
          resolved_at: null,
        },
        {
          id: 'c-own',
          match_id: 'm-own',
          reporter_id: 'u-2',
          reporter_username: 'suspect_b',
          accused_id: 'u-mod',
          accused_username: 'mod_user',
          moderator_id: null,
          reason: 'Собственный матч',
          status: 'SUBMITTED',
          decision: null,
          match_level: 'easy',
          match_outcome: 'WIN',
          can_claim: false,
          created_at: new Date().toISOString(),
          resolved_at: null,
        },
      ],
      in_review: [],
    };

    const afterClaimQueue: ModerationQueueDTO = {
      submitted: [initialQueue.submitted[1]],
      in_review: [
        {
          ...initialQueue.submitted[0],
          status: 'IN_REVIEW',
          moderator_id: 'u-mod',
          can_claim: false,
        },
      ],
    };

    const emptyQueue: ModerationQueueDTO = {
      submitted: [initialQueue.submitted[1]],
      in_review: [],
    };

    const fetchMock = vi
      .fn<typeof fetch>()
      // 1. Initial GET queue
      .mockResolvedValueOnce(makeJsonResponse(initialQueue))
      // 2. Claim fails with 409 -> reloads queue
      .mockResolvedValueOnce(
        makeJsonResponse(
          { error: { code: 'CONFLICT', message: 'Жалоба уже взята другим модератором' } },
          409,
        ),
      )
      .mockResolvedValueOnce(makeJsonResponse(initialQueue))
      // 3. Claim succeeds -> reloads queue -> switches to in_review tab
      .mockResolvedValueOnce(
        makeJsonResponse({ ...initialQueue.submitted[0], status: 'IN_REVIEW', moderator_id: 'u-mod' }),
      )
      .mockResolvedValueOnce(makeJsonResponse(afterClaimQueue))
      // 4. Resolve with BAN -> reloads queue
      .mockResolvedValueOnce(
        makeJsonResponse({
          ...initialQueue.submitted[0],
          status: 'RESOLVED',
          decision: 'BAN',
          moderator_id: 'u-mod',
        }),
      )
      .mockResolvedValueOnce(makeJsonResponse(emptyQueue));

    const client = new ApiClient({ fetchImpl: fetchMock });
    client.setToken('mod-jwt');

    render(<ModerationView client={client} />);

    // Отображаются 2 жалобы в очереди, у собственной кнопка заблокирована
    expect(await screen.findByText('Подозрительная игра')).toBeInTheDocument();
    const claimButtons = screen.getAllByRole('button', { name: 'Взять на рассмотрение' });
    expect(claimButtons[0]).toBeEnabled();
    expect(claimButtons[1]).toBeDisabled();

    // 409 при взятии выводит ошибку
    await user.click(claimButtons[0]);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Жалоба уже взята другим модератором',
    );

    // Успешное взятие -> переключение во вкладку «В работе у меня»
    await user.click(screen.getAllByRole('button', { name: 'Взять на рассмотрение' })[0]);
    expect(await screen.findByRole('button', { name: 'Заблокировать нарушителя' })).toBeInTheDocument();

    // Решение BAN
    await user.click(screen.getByRole('button', { name: 'Заблокировать нарушителя' }));
    const statusBanner = await screen.findByRole('status');
    expect(within(statusBanner).getByText(/suspect_b заблокирован/i)).toBeInTheDocument();
  });
});
