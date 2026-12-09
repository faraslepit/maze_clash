import { useState, type FormEvent } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { ApiError } from '../api/client';
import { AlertIcon, InfoSquareIcon } from '../components/Icons';
import {
  AUTH_VALIDATION_MESSAGES,
  PASSWORD_MAX_LENGTH,
  PASSWORD_MIN_LENGTH,
  USERNAME_REGEX,
} from '../constants/game';
import { getHomePathForRole, useAuth } from '../state/authContext';

type AuthMode = 'login' | 'register';

function validateCredentials(
  username: string,
  password: string,
  passwordConfirm?: string,
): string | null {
  if (!USERNAME_REGEX.test(username)) {
    return AUTH_VALIDATION_MESSAGES.INVALID_USERNAME;
  }
  if (password.length < PASSWORD_MIN_LENGTH || password.length > PASSWORD_MAX_LENGTH) {
    return AUTH_VALIDATION_MESSAGES.INVALID_PASSWORD;
  }
  if (passwordConfirm !== undefined && password !== passwordConfirm) {
    return AUTH_VALIDATION_MESSAGES.PASSWORD_MISMATCH;
  }
  return null;
}

export function AuthView() {
  const { user, isAuthenticated, isInitializing, login, register } = useAuth();
  const navigate = useNavigate();

  const [mode, setMode] = useState<AuthMode>('login');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [passwordConfirm, setPasswordConfirm] = useState('');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [infoMessage, setInfoMessage] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  if (!isInitializing && isAuthenticated && user) {
    return <Navigate to={getHomePathForRole(user.role)} replace />;
  }

  const switchMode = (nextMode: AuthMode) => {
    setMode(nextMode);
    setPassword('');
    setPasswordConfirm('');
    setErrorMessage(null);
    setInfoMessage(null);
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setErrorMessage(null);
    setInfoMessage(null);

    const validationError =
      mode === 'register'
        ? validateCredentials(username, password, passwordConfirm)
        : validateCredentials(username, password);

    if (validationError !== null) {
      // СЦ-01 И1: логин сохраняется, поля пароля очищаются.
      setPassword('');
      setPasswordConfirm('');
      setErrorMessage(validationError);
      return;
    }

    setIsSubmitting(true);
    try {
      if (mode === 'register') {
        await register({
          username,
          password,
          password_confirm: passwordConfirm,
        });
        setMode('login');
        setPassword('');
        setPasswordConfirm('');
        setInfoMessage(AUTH_VALIDATION_MESSAGES.REGISTER_SUCCESS);
      } else {
        const loggedInUser = await login({ username, password });
        navigate(getHomePathForRole(loggedInUser.role), { replace: true });
      }
    } catch (err) {
      setPassword('');
      setPasswordConfirm('');
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage('Ошибка соединения с сервером');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <section className="panel panel--auth" aria-label="Аутентификация">
      <span className="panel__corner panel__corner--tl" aria-hidden="true" />
      <span className="panel__corner panel__corner--tr" aria-hidden="true" />
      <span className="panel__corner panel__corner--bl" aria-hidden="true" />
      <span className="panel__corner panel__corner--br" aria-hidden="true" />

      <div className="tabs" role="tablist" aria-label="Режим аутентификации">
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'login'}
          className={`tab-btn ${mode === 'login' ? 'tab-btn--active' : ''}`}
          onClick={() => switchMode('login')}
        >
          Вход
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'register'}
          className={`tab-btn ${mode === 'register' ? 'tab-btn--active' : ''}`}
          onClick={() => switchMode('register')}
        >
          Регистрация
        </button>
      </div>

      <div className="panel__body">
        <h1 className="view-title">{mode === 'login' ? 'Вход в систему' : 'Регистрация'}</h1>
        <p className="view-subtitle">
          {mode === 'login'
            ? 'Введите логин и пароль учётной записи.'
            : 'Создайте учётную запись игрока для участия в матчах.'}
        </p>

        {errorMessage && (
          <div className="alert alert--error" role="alert">
            <AlertIcon className="alert__icon" />
            <span>{errorMessage}</span>
          </div>
        )}

        {infoMessage && (
          <div className="alert alert--info" role="status">
            <InfoSquareIcon className="alert__icon" />
            <span>{infoMessage}</span>
          </div>
        )}

        <form className="form" onSubmit={handleSubmit} noValidate>
          <div className="field">
            <label htmlFor="auth-username" className="field__label">
              Логин
            </label>
            <input
              id="auth-username"
              name="username"
              type="text"
              autoComplete="username"
              className={`field__input ${errorMessage ? 'field__input--error' : ''}`}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              disabled={isSubmitting}
              required
            />
            {mode === 'register' && (
              <span className="field__hint">
                От 3 до 32 символов: латинские буквы, цифры и знак подчёркивания
              </span>
            )}
          </div>

          <div className="field">
            <label htmlFor="auth-password" className="field__label">
              Пароль
            </label>
            <input
              id="auth-password"
              name="password"
              type="password"
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              className={`field__input ${errorMessage ? 'field__input--error' : ''}`}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={isSubmitting}
              required
            />
            {mode === 'register' && (
              <span className="field__hint">От 8 до 128 символов</span>
            )}
          </div>

          {mode === 'register' && (
            <div className="field">
              <label htmlFor="auth-password-confirm" className="field__label">
                Повтор пароля
              </label>
              <input
                id="auth-password-confirm"
                name="password_confirm"
                type="password"
                autoComplete="new-password"
                className={`field__input ${errorMessage ? 'field__input--error' : ''}`}
                value={passwordConfirm}
                onChange={(e) => setPasswordConfirm(e.target.value)}
                disabled={isSubmitting}
                required
              />
            </div>
          )}

          <button
            type="submit"
            className="btn btn--primary btn--full"
            disabled={isSubmitting}
          >
            {isSubmitting
              ? 'Отправка...'
              : mode === 'login'
                ? 'Войти'
                : 'Зарегистрироваться'}
          </button>
        </form>
      </div>
    </section>
  );
}
