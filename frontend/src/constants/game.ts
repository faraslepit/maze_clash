import type { DifficultyLevel, PlayerOutcome } from '../types/contracts';

/**
 * Игровые константы, синхронизированные с серверной конфигурацией:
 * - размеры и параметры матча: backend/app/modules/game_engine/config.py (MatchConfig, PLAN.md Допущение №2)
 * - названия уровней сложности и исходы матча: аналитика.pdf (разд. 2.8, Д-02, UC-10, СЦ-07)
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

export const WS_RECONNECT_CONFIG = {
  INITIAL_DELAY_MS: 500,
  MAX_DELAY_MS: 5000,
  MAX_ATTEMPTS: 6,
} as const;

/**
 * Цветовые токены Canvas из frontend/DESIGN.md (используются 1:1 с CSS-переменными).
 */
export const DESIGN_COLORS = {
  BG_VOID: '#0B0B0C',
  TEXT_BONE: '#ECEAE4',
  TEXT_ASH: '#A8A49C',
  PLAYER_SELF: '#ECEAE4',
  PLAYER_OPPONENT: '#C94D3F',
  FOG_BG: '#0B0B0C',
  FOG_HATCH: '#1A1A1D',
  MEMORY_BG: '#161619',
  MEMORY_DOT: '#252529',
  MEMORY_WALL: '#6B6860',
  VISIBLE_BG: '#232327',
  VISIBLE_GRID: '#323237',
  VISIBLE_FRAME: '#8A867E',
  VISIBLE_WALL: '#C8C3B8',
} as const;

export interface OutcomeCopy {
  title: string;
  description: string;
}

export const OUTCOME_COPY: Record<PlayerOutcome, OutcomeCopy> = {
  WIN: {
    title: 'Победа',
    description: 'Вы первым достигли выхода из лабиринта.',
  },
  LOSS: {
    title: 'Поражение',
    description: 'Соперник первым достиг выхода из лабиринта.',
  },
  DRAW: {
    title: 'Ничья',
    description: 'Оба игрока достигли выхода в одном ходу.',
  },
  TECH_WIN: {
    title: 'Техническая победа',
    description: 'Соперник не вернулся в течение 30 с.',
  },
  TECH_LOSS: {
    title: 'Техническое поражение',
    description: 'Истекло время переподключения (30 с).',
  },
  ABORTED: {
    title: 'Матч прерван',
    description: 'Партия завершена без победителя.',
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
