import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ApiClient } from '../api/client';
import type { LeaderboardResponseDTO } from '../types/contracts';
import { LeaderboardView } from '../views/LeaderboardView';

function makeJsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('LeaderboardView', () => {
  it('displays leaderboard table, highlights current user row, and supports pagination', async () => {
    const user = userEvent.setup();

    const page1: LeaderboardResponseDTO = {
      page: 1,
      page_size: 2,
      total_items: 3,
      total_pages: 2,
      items: [
        { rank: 1, user_id: 'u-1', username: 'alpha', total_points: 15 },
        { rank: 2, user_id: 'u-self', username: 'hero_player', total_points: 9 },
      ],
      current_user: {
        user_id: 'u-self',
        username: 'hero_player',
        total_points: 9,
        rank: 2,
      },
    };

    const page2: LeaderboardResponseDTO = {
      page: 2,
      page_size: 2,
      total_items: 3,
      total_pages: 2,
      items: [{ rank: 3, user_id: 'u-3', username: 'charlie', total_points: 3 }],
      current_user: {
        user_id: 'u-self',
        username: 'hero_player',
        total_points: 9,
        rank: 2,
      },
    };

    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(makeJsonResponse(page1))
      .mockResolvedValueOnce(makeJsonResponse(page2))
      .mockResolvedValueOnce(makeJsonResponse(page1));

    const client = new ApiClient({ fetchImpl: fetchMock });
    client.setToken('jwt-token');

    render(<LeaderboardView client={client} pageSize={2} />);

    // Личный блок игрока
    const selfCard = await screen.findByTestId('current-user-rank');
    expect(within(selfCard).getByText('#2')).toBeInTheDocument();
    expect(within(selfCard).getByText('9')).toBeInTheDocument();

    // Выделение строки текущего игрока на странице 1
    const rows = screen.getAllByRole('row');
    expect(rows[2]).toHaveClass('leaderboard-row--self');
    expect(within(rows[2]).getByText('Вы')).toBeInTheDocument();

    const prevBtn = screen.getByRole('button', { name: 'Назад' });
    const nextBtn = screen.getByRole('button', { name: 'Вперёд' });
    expect(prevBtn).toBeDisabled();
    expect(nextBtn).toBeEnabled();

    // Переход на страницу 2 (текущий игрок остаётся видимым в личном блоке)
    await user.click(nextBtn);
    expect(await screen.findByText('charlie')).toBeInTheDocument();
    expect(screen.getByText('Страница 2 из 2')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Вперёд' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Назад' })).toBeEnabled();
    expect(within(screen.getByTestId('current-user-rank')).getByText('#2')).toBeInTheDocument();

    // Возврат на страницу 1
    await user.click(screen.getByRole('button', { name: 'Назад' }));
    expect(await screen.findByText('alpha')).toBeInTheDocument();
  });

  it('shows newcomer with 0 points even when ranked on another page', async () => {
    const page1: LeaderboardResponseDTO = {
      page: 1,
      page_size: 20,
      total_items: 25,
      total_pages: 2,
      items: [{ rank: 1, user_id: 'u-1', username: 'leader', total_points: 30 }],
      current_user: {
        user_id: 'u-new',
        username: 'newbie_0',
        total_points: 0,
        rank: 25,
      },
    };

    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(makeJsonResponse(page1));
    const client = new ApiClient({ fetchImpl: fetchMock });
    client.setToken('jwt-token');

    render(<LeaderboardView client={client} />);

    const selfCard = await screen.findByTestId('current-user-rank');
    expect(within(selfCard).getByText('newbie_0')).toBeInTheDocument();
    expect(within(selfCard).getByText('#25')).toBeInTheDocument();
    expect(within(selfCard).getByText('0')).toBeInTheDocument();
  });

  it('displays server error message and retries on button click', async () => {
    const user = userEvent.setup();
    const okPage: LeaderboardResponseDTO = {
      page: 1,
      page_size: 20,
      total_items: 1,
      total_pages: 1,
      items: [{ rank: 1, user_id: 'u-1', username: 'player_one', total_points: 3 }],
      current_user: { user_id: 'u-1', username: 'player_one', total_points: 3, rank: 1 },
    };

    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse({ error: { code: 'FORBIDDEN', message: 'Недостаточно прав' } }, 403),
      )
      .mockResolvedValueOnce(makeJsonResponse(okPage));

    const client = new ApiClient({ fetchImpl: fetchMock });
    render(<LeaderboardView client={client} />);

    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText('Недостаточно прав')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Повторить' }));
    const table = await screen.findByRole('table');
    expect(within(table).getByText('player_one')).toBeInTheDocument();
  });
});
