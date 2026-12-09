import type { DifficultyLevel } from '../types/contracts';

/**
 * Игровые константы, синхронизированные с серверной конфигурацией:
 * - размеры и параметры матча: backend/app/modules/game_engine/config.py (MatchConfig, PLAN.md Допущение №2)
 * - названия уровней сложности: аналитика.pdf (разд. 2.8, Д-02)
 * - правила валидации и тексты ошибок: backend/app/modules/auth/service.py, аналитика.pdf (UC-01, UC-02, СЦ-01, СЦ-02)
 */
export const GAME_CONFIG = {
  TURN_TIMEOUT_SEC: 15,
  RECONNECT_TIMEOUT_SEC: 30,
  VISION_RADIUS: 2,
  MAZE_SIZES: {
    easy: { width: 14, height: 14 },
    medium: { width: 19, height: 19 },
    hard: { width: 24, height: 24 },
  },
} as const;

export interface DifficultyOption {
  level: DifficultyLevel;
  label: string;
  width: number;
  height: number;
}

export const DIFFICULTY_OPTIONS: readonly DifficultyOption[] = [
  {
    level: 'easy',
    label: 'Лёгкий',
    width: GAME_CONFIG.MAZE_SIZES.easy.width,
    height: GAME_CONFIG.MAZE_SIZES.easy.height,
  },
  {
    level: 'medium',
    label: 'Средний',
    width: GAME_CONFIG.MAZE_SIZES.medium.width,
    height: GAME_CONFIG.MAZE_SIZES.medium.height,
  },
  {
    level: 'hard',
    label: 'Сложный',
    width: GAME_CONFIG.MAZE_SIZES.hard.width,
    height: GAME_CONFIG.MAZE_SIZES.hard.height,
  },
] as const;

export const USERNAME_REGEX = /^[a-zA-Z0-9_]{3,32}$/;
export const PASSWORD_MIN_LENGTH = 8;
export const PASSWORD_MAX_LENGTH = 128;

export const AUTH_VALIDATION_MESSAGES = {
  INVALID_USERNAME:
    'Логин должен содержать от 3 до 32 символов: латинские буквы, цифры и знак подчёркивания',
  INVALID_PASSWORD: 'Пароль должен содержать от 8 до 128 символов',
  PASSWORD_MISMATCH: 'Пароль и повтор пароля не совпадают',
  REGISTER_SUCCESS: 'Учётная запись создана. Войдите в систему.',
} as const;
