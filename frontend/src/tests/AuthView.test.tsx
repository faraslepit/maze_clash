import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { ApiClient } from '../api/client';
import { AuthProvider } from '../state/authContext';
import { AdminStubView } from '../views/AdminStubView';
import { AuthView } from '../views/AuthView';

function renderAuthApp(client: ApiClient, initialRoute = '/auth') {
  return render(
    <MemoryRouter initialEntries={[initialRoute]}>
      <AuthProvider client={client}>
        <Routes>
          <Route path="/auth" element={<AuthView />} />
          <Route path="/lobby" element={<div>LOBBY_PAGE</div>} />
          <Route path="/admin" element={<AdminStubView />} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe('AuthView', () => {
  it('validates username/password/confirm on registration, preserves username and clears passwords on error', async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn<typeof fetch>();
    const client = new ApiClient({ fetchImpl: fetchMock });

    renderAuthApp(client);

    await user.click(screen.getByRole('tab', { name: 'Регистрация' }));

    const loginInput = screen.getByLabelText('Логин') as HTMLInputElement;
    const passInput = screen.getByLabelText('Пароль') as HTMLInputElement;
    const confirmInput = screen.getByLabelText('Повтор пароля') as HTMLInputElement;

    // Неверный формат логина -> ошибка, логин сохранён, поля пароля очищены
    await user.type(loginInput, 'ab');
    await user.type(passInput, 'Password123');
    await user.type(confirmInput, 'Password123');
    await user.click(screen.getByRole('button', { name: 'Зарегистрироваться' }));

    expect(screen.getByRole('alert')).toHaveTextContent(
      'Логин должен содержать от 3 до 32 символов',
    );
    expect(loginInput.value).toBe('ab');
    expect(passInput.value).toBe('');
    expect(confirmInput.value).toBe('');
    expect(fetchMock).not.toHaveBeenCalled();

    // Несовпадение повтора пароля -> ошибка, логин сохранён, пароли очищены
    await user.clear(loginInput);
    await user.type(loginInput, 'player_one');
    await user.type(passInput, 'Password123');
    await user.type(confirmInput, 'DifferentPass123');
    await user.click(screen.getByRole('button', { name: 'Зарегистрироваться' }));

    expect(screen.getByRole('alert')).toHaveTextContent('Пароль и повтор пароля не совпадают');
    expect(loginInput.value).toBe('player_one');
    expect(passInput.value).toBe('');
    expect(confirmInput.value).toBe('');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('displays server error verbatim and clears password while keeping username', async () => {
    const user = userEvent.setup();
    const secretPass = 'WrongSecret123';
    const logSpy = vi.spyOn(console, 'log').mockImplementation(() => {});
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: 'AUTHENTICATION_ERROR',
            message: 'Неверный логин или пароль',
          },
        }),
        { status: 401, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    const client = new ApiClient({ fetchImpl: fetchMock });

    renderAuthApp(client);

    const loginInput = screen.getByLabelText('Логин') as HTMLInputElement;
    const passInput = screen.getByLabelText('Пароль') as HTMLInputElement;

    await user.type(loginInput, 'player_one');
    await user.type(passInput, secretPass);
    await user.click(screen.getByRole('button', { name: 'Войти' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Неверный логин или пароль');
    expect(loginInput.value).toBe('player_one');
    expect(passInput.value).toBe('');

    const logged = [...logSpy.mock.calls, ...errorSpy.mock.calls].flat().map(String);
    expect(logged.some((s) => s.includes(secretPass))).toBe(false);
  });

  it.each([
    { role: 'PLAYER', targetText: 'LOBBY_PAGE' },
    { role: 'MODERATOR', targetText: 'LOBBY_PAGE' },
    { role: 'ADMIN', targetText: 'Панель администратора' },
  ] as const)('redirects role $role after login', async ({ role, targetText }) => {
    const user = userEvent.setup();
    const token = `jwt-token-${role}`;
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(
        JSON.stringify({
          access_token: token,
          token_type: 'bearer',
          user: {
            id: 'u-1',
            username: 'user_one',
            role,
            status: 'ACTIVE',
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    const client = new ApiClient({ fetchImpl: fetchMock });

    renderAuthApp(client);

    await user.type(screen.getByLabelText('Логин'), 'user_one');
    await user.type(screen.getByLabelText('Пароль'), 'StrongPass123');
    await user.click(screen.getByRole('button', { name: 'Войти' }));

    await waitFor(() => {
      expect(screen.getByText(targetText)).toBeInTheDocument();
    });
    expect(client.getToken()).toBe(token);
  });

  it('restores session on reload via GET /api/auth/me', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(
        JSON.stringify({
          id: 'u-42',
          username: 'restored_player',
          role: 'PLAYER',
          status: 'ACTIVE',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    const client = new ApiClient({ fetchImpl: fetchMock });
    client.setToken('persisted-jwt-token');

    renderAuthApp(client, '/auth');

    await waitFor(() => {
      expect(screen.getByText('LOBBY_PAGE')).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe('/api/auth/me');
  });
});
