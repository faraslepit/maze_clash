import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ApiClient } from '../api/client';
import type { ComplaintDTO, MatchHistoryResponseDTO } from '../types/contracts';
import { HistoryView } from '../views/HistoryView';

function makeJsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('HistoryView', () => {
  it('renders empty state when player has no finished matches (СЦ-14 И1)', async () => {
    const emptyResp: MatchHistoryResponseDTO = {
      page: 1,
      page_size: 20,
      total_items: 0,
      total_pages: 1,
      items: [],
    };
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(makeJsonResponse(emptyResp));
    const client = new ApiClient({ fetchImpl: fetchMock });
    client.setToken('jwt');

    render(<HistoryView client={client} />);

    expect(await screen.findByText('Вы ещё не сыграли ни одной партии')).toBeInTheDocument();
  });

  it('displays outcomes, cancelled badge, opens ComplaintModal (СЦ-14 А1), and paginates', async () => {
    const user = userEvent.setup();

    const page1: MatchHistoryResponseDTO = {
      page: 1,
      page_size: 2,
      total_items: 3,
      total_pages: 2,
      items: [
        {
          match_id: 'm-1',
          level: 'easy',
          status: 'FINISHED',
          is_cancelled: false,
          outcome: 'WIN',
          points_delta: 3,
          cancel_reason: null,
          opponent_id: 'u-2',
          opponent_username: 'rival_alpha',
          has_complaint: false,
          created_at: '2026-12-10T10:00:00Z',
          finished_at: '2026-12-10T10:05:00Z',
        },
        {
          match_id: 'm-2',
          level: 'medium',
          status: 'CANCELLED',
          is_cancelled: true,
          outcome: 'LOSS',
          points_delta: 0,
          cancel_reason: 'Exploit',
          opponent_id: 'u-3',
          opponent_username: 'rival_beta',
          has_complaint: true,
          created_at: '2026-12-10T09:00:00Z',
          finished_at: '2026-12-10T09:05:00Z',
        },
      ],
    };

    const page2: MatchHistoryResponseDTO = {
      page: 2,
      page_size: 2,
      total_items: 3,
      total_pages: 2,
      items: [
        {
          match_id: 'm-3',
          level: 'hard',
          status: 'FINISHED',
          is_cancelled: false,
          outcome: 'DRAW',
          points_delta: 1,
          cancel_reason: null,
          opponent_id: 'u-4',
          opponent_username: 'rival_gamma',
          has_complaint: false,
          created_at: '2026-12-10T08:00:00Z',
          finished_at: '2026-12-10T08:05:00Z',
        },
      ],
    };

    const createdComplaint: ComplaintDTO = {
      id: 'c-1',
      match_id: 'm-1',
      reporter_id: 'u-1',
      accused_id: 'u-2',
      moderator_id: null,
      reason: 'Нарушение правил',
      status: 'SUBMITTED',
      decision: null,
      created_at: '2026-12-10T10:06:00Z',
      resolved_at: null,
    };

    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(makeJsonResponse(page1))
      .mockResolvedValueOnce(makeJsonResponse(createdComplaint, 201))
      .mockResolvedValueOnce(makeJsonResponse(page2));

    const client = new ApiClient({ fetchImpl: fetchMock });
    client.setToken('jwt');

    render(<HistoryView client={client} pageSize={2} />);

    expect(await screen.findByText('rival_alpha')).toBeInTheDocument();
    expect(screen.getByText('Победа')).toBeInTheDocument();
    expect(screen.getByText('+3')).toBeInTheDocument();
    expect(screen.getByText('Результат отменён')).toBeInTheDocument();

    const rows = screen.getAllByRole('row');
    const row1Btn = within(rows[1]).getByRole('button', { name: 'Пожаловаться' });
    const row2Btn = within(rows[2]).getByRole('button', { name: 'Жалоба отправлена' });
    expect(row1Btn).toBeEnabled();
    expect(row2Btn).toBeDisabled();

    // Открытие ComplaintModal и отправка жалобы (СЦ-14 А1)
    await user.click(row1Btn);
    const dialog = screen.getByRole('dialog');
    await user.type(within(dialog).getByLabelText('Причина жалобы'), 'Нарушение правил');
    await user.click(within(dialog).getByRole('button', { name: 'Отправить жалобу' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(within(rows[1]).getByRole('button', { name: 'Жалоба отправлена' })).toBeDisabled();

    // Пагинация на страницу 2
    await user.click(screen.getByRole('button', { name: 'Вперёд' }));
    expect(await screen.findByText('rival_gamma')).toBeInTheDocument();
    expect(screen.getByText('Ничья')).toBeInTheDocument();
    expect(screen.getByText('+1')).toBeInTheDocument();
  });

  it('displays API error and retries on button click', async () => {
    const user = userEvent.setup();
    const okResp: MatchHistoryResponseDTO = {
      page: 1,
      page_size: 20,
      total_items: 0,
      total_pages: 1,
      items: [],
    };
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse({ error: { code: 'INTERNAL_ERROR', message: 'Ошибка сервера' } }, 500),
      )
      .mockResolvedValueOnce(makeJsonResponse(okResp));

    const client = new ApiClient({ fetchImpl: fetchMock });
    render(<HistoryView client={client} />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Ошибка сервера');
    await user.click(screen.getByRole('button', { name: 'Повторить' }));
    expect(await screen.findByText('Вы ещё не сыграли ни одной партии')).toBeInTheDocument();
  });
});
