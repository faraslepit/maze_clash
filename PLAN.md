# План реализации курсового проекта «Maze Clash» (v1)

> **Статус:** план составлен без написания кода. Решения по открытым вопросам и расхождениям между документами помечены тегом **`[ДОПУЩЕНИЕ]`** и вынесены в раздел 5 для подтверждения перед началом Итерации 1.
>
> **Источники правды (правила приоритета):**
> - Поведение и сценарии: `analytics.pdf` (`UC-01`–`UC-20`, `СЦ-01`–`СЦ-14`, диаграммы ДВИ, СД-1–3, АД-1–4, ДС-1–3).
> - Числовые пороги и НФТ: `design.docx` (разд. 6: `ФТ-1`–`ФТ-12`, разд. 7: НФТ).
> - Архитектура, стек, контракты API/WS, схема БД и порядок итераций: `architecture.pdf` (разд. 3.1–3.4).
> - Объём v1: `ФТ-1`–`ФТ-11` (`ФТ-11` реализуется последним функциональным шагом). `ФТ-12` (реплей партии) в v1 не реализуется.

---

## 1. Трассировка требований: ФТ → UC → модуль/класс → шаг плана

### 1.1. Трассировка по функциональным требованиям (`ФТ-1`–`ФТ-12`)

| ФТ (`design.docx` разд. 6) | Варианты использования (`analytics.pdf` 2.2) | Сценарии и диаграммы (`analytics.pdf`) | Модули и классы (`architecture.pdf` 3.1–3.4) | Шаги реализации и проверки |
| --- | --- | --- | --- | --- |
| **ФТ-1.** Регистрация и аутентификация (обязательная) | `UC-01`, `UC-02` | `ДВИ`, `ДВИ-1`, `ДС-3`; `СЦ-01`, `СЦ-02` | `API & Auth Middleware` (`RBACGuard`, роутер auth); `Auth & User Module` (`AuthService`, `User`, `IUserRepository`); `Persistence Layer` (`SQLAlchemyUserRepository`); SPA `AuthView` | Шаги `1.3`, `1.4`, `2.1`, `2.2`, `2.3`, `2.4`, `4.4` |
| **ФТ-2.** Подбор соперника / matchmaking (обязательная) | `UC-03`, `UC-04` | `ДВИ`, `ДВИ-2`, `СД-1`, `АД-1`; `СЦ-03` | `Matchmaking Module` (`MatchmakingService`, `IQueueAdapter`); `Redis Cache & Queue Adapter`; `WebSocketConnectionManager`; SPA `LobbyView` | Шаги `1.4`, `4.1`, `4.2`, `4.4` |
| **ФТ-3.** Синхронный матч 1×1 (обязательная) | `UC-04`, `UC-05`, `UC-06`, `UC-09` | `ДВИ`, `ДВИ-2`, `СД-1`, `СД-2`, `АД-2`, `АД-3`, `ДС-1`; `СЦ-03`, `СЦ-04`, `СЦ-06` | `Game Engine Module` (`GameSessionManager`, `MatchSession`, `MazeGenerator`, `MazeGrid`, `TurnResolver`, `MatchConfig`, `MatchTimerManager`); `WebSocketConnectionManager`; `IMatchRepository` (старт); SPA `MatchView` | Шаги `1.3`, `1.4`, `3.1`, `3.2`, `3.2а`, `3.4`, `3.5`, `4.2`, `4.3`, `4.5` |
| **ФТ-4.** Таймер хода и обработка «пропуска» (обязательная) | `UC-07` | `ДВИ`, `ДВИ-2`, `СД-2`, `АД-2`, `ДС-1`; `СЦ-04`, `СЦ-05` | `Game Engine Module` (`MatchTimerManager`, `TurnResolver`, `MatchSession`, `MatchConfig`); SPA `MatchView` (синхронизация `turn_deadline_utc`) | Шаги `3.1`, `3.4`, `3.5`, `4.3`, `4.5` |
| **ФТ-5.** Туман войны (обязательная) | `UC-08` | `ДВИ`, `ДВИ-2`, `СД-1`, `СД-2`, `АД-2`; `СЦ-03`, `СЦ-04`, `СЦ-06` | `Game Engine Module` (`FogOfWarService`, `PlayerMatchState`, `MatchStateDTO`); SPA `CanvasMazeRenderer` | Шаги `3.1`, `3.3`, `3.5`, `4.3`, `4.5` |
| **ФТ-6.** Определение победителя и начисление очков (обязательная) | `UC-10` | `ДВИ`, `ДВИ-2`, `СД-2`, `АД-4`, `ДС-1`; `СЦ-07` | `TurnResolver`, `GameSessionManager` (`IMatchLifecycleHandler`); `Rating & History Module` (`RatingService`, `Match`, `IMatchRepository`, `IUserRepository`); SPA `MatchView` | Шаги `1.3`, `1.4`, `3.4`, `3.5`, `4.5`, `5.1` |
| **ФТ-7.** Единый лидерборд (обязательная) | `UC-11` | `ДВИ`, `ДВИ-1`; `СЦ-08` | `Rating & History Module` (`RatingService`, `IUserRepository`, `ILeaderboardCache`); `Redis Cache & Queue Adapter`; роутер leaderboard; SPA `LeaderboardView` | Шаги `1.4`, `5.2` |
| **ФТ-8.** Жалоба на соперника (обязательная) | `UC-12` | `ДВИ`, `ДВИ-1`, `СД-3`, `ДС-2`; `СЦ-09` | `Moderation & Admin Module` (`ComplaintService`, `Complaint`, `IComplaintRepository`, `IMatchRepository`); роутер complaints; SPA `ComplaintModal` (из `MatchView` и `HistoryView`) | Шаги `1.3`, `1.4`, `5.3`, `5.5` |
| **ФТ-9.** Модерация жалоб (обязательная) | `UC-13`, `UC-14` | `ДВИ`, `ДВИ-3`, `СД-3`, `ДС-2`, `ДС-3`; `СЦ-10` | `Moderation & Admin Module` (`ComplaintService`, `IComplaintRepository`, `IUserRepository`, `IMatchRepository`); роутер moderation; SPA `ModerationView` | Шаги `1.3`, `1.4`, `5.3` |
| **ФТ-10.** Панель администратора (обязательная) | `UC-15`, `UC-16`, `UC-17`, `UC-18`, `UC-19` | `ДВИ`, `ДВИ-3`, `ДС-1`, `ДС-3`; `СЦ-11`, `СЦ-12`, `СЦ-13` | `Moderation & Admin Module` (`AdminService`, `AuditLog`, `IAuditRepository`, `IUserRepository`, `IMatchRepository`, `IComplaintRepository`); роутер admin; SPA `AdminView` | Шаги `1.3`, `1.4`, `2.3`, `5.4` |
| **ФТ-11.** История сыгранных партий (желательная, **последней в v1**) | `UC-20` | `ДВИ`, `ДВИ-1`; `СЦ-14` | `Rating & History Module` (`RatingService`, `IMatchRepository`); роутер matches; SPA `HistoryView` | Шаги `1.3`, `1.4`, `5.5` |
| **ФТ-12.** Реплей партии (дополнительная) | — | — | Вне рамок v1 (не реализуется) | Исключено |

### 1.2. Проверка покрытия всех `UC-01`–`UC-20` и сквозных инфраструктурных модулей

| UC | Название | ФТ | Главные классы / компоненты | Шаг(и) |
| --- | --- | --- | --- | --- |
| `UC-01` | Зарегистрироваться | ФТ-1 | `AuthService.register`, `SQLAlchemyUserRepository`, `POST /api/auth/register`, `AuthView` | `2.1`, `2.2`, `2.4`, `4.4` |
| `UC-02` | Войти | ФТ-1 | `AuthService.login`, `RBACGuard`, `POST /api/auth/login`, `AuthView` | `2.1`, `2.2`, `2.4`, `4.4` |
| `UC-03` | Начать поиск матча (и отмена / обрыв в очереди) | ФТ-2 | `MatchmakingService.join_queue` / `leave_queue`, `RedisCacheAndQueueAdapter`, `WebSocketConnectionManager`, `LobbyView` | `4.1`, `4.2`, `4.4` |
| `UC-04` | Сформировать пару и запустить матч | ФТ-2, ФТ-3 | `MatchmakingService._try_pair`, `GameSessionManager.create_match`, `MazeGenerator`, `FogOfWarService`, `IMatchRepository.create_match` `[ДОПУЩЕНИЕ]` | `3.2`, `3.3`, `3.5`, `4.1`, `4.3` |
| `UC-05` | Сделать ход | ФТ-3 | `WebSocketConnectionManager` (`turn.move`/`turn.accepted`), `GameSessionManager.submit_move`, `MatchSession.accept_move`, `MatchView` | `3.1`, `3.5`, `4.2`, `4.3`, `4.5` |
| `UC-06` | Разрешить ход | ФТ-3 | `MatchSession.resolve_turn`, `TurnResolver.apply_moves`, `FogOfWarService`, `WebSocketConnectionManager` (`turn.state`) | `3.4`, `3.5`, `4.3` |
| `UC-07` | Засчитать пропуск хода | ФТ-4 | `MatchTimerManager.start_turn_timer`, `MatchSession.resolve_turn`, `TurnResolver` (`max_consecutive_skips` `[ДОПУЩЕНИЕ]`) | `3.4`, `3.5`, `4.3` |
| `UC-08` | Сформировать видимую зону | ФТ-5 | `FogOfWarService`, `PlayerMatchState.discovered_cells`, `MatchStateDTO`, `CanvasMazeRenderer` | `3.3`, `3.5`, `4.3`, `4.5` |
| `UC-09` | Обработать разрыв соединения | ФТ-3 | `WebSocketConnectionManager` (heartbeat 2 с), `GameSessionManager.handle_disconnect` / `handle_reconnect`, `MatchTimerManager` (пауза и 30 с таймеры), `MatchView` | `3.5`, `4.2`, `4.3`, `4.5` |
| `UC-10` | Завершить матч и начислить очки | ФТ-6 | `TurnResolver._check_outcomes`, `GameSessionManager`, `RatingService.finalize_match`, `SQLAlchemyMatchRepository.save_with_points` | `3.4`, `3.5`, `5.1` |
| `UC-11` | Просмотреть лидерборд | ФТ-7 | `RatingService.get_leaderboard`, `SQLAlchemyUserRepository.list_leaderboard`, `RedisCacheAndQueueAdapter`, `GET /api/leaderboard`, `LeaderboardView` | `5.2` |
| `UC-12` | Подать жалобу | ФТ-8 | `ComplaintService.submit`, `SQLAlchemyComplaintRepository.create`, `POST /api/complaints`, `ComplaintModal` | `5.3`, `5.5` |
| `UC-13` | Взять жалобу на рассмотрение | ФТ-9 | `ComplaintService.take_for_review`, `SQLAlchemyComplaintRepository.claim_atomic`, `GET /api/moderation/complaints`, `POST .../claim`, `ModerationView` | `5.3` |
| `UC-14` | Вынести решение по жалобе | ФТ-9 | `ComplaintService.decide`, `SQLAlchemyComplaintRepository.resolve`, `POST .../resolve`, `ModerationView` | `5.3` |
| `UC-15` | Просмотреть пользователей | ФТ-10 | `AdminService.list_users`, `SQLAlchemyUserRepository.list_users`, `GET /api/admin/users`, `AdminView` | `5.4` |
| `UC-16` | Заблокировать или разблокировать учётную запись | ФТ-10 | `AdminService.set_block`, `SQLAlchemyAuditRepository.append`, `PATCH /api/admin/users/{id}/status`, `AdminView` | `5.4` |
| `UC-17` | Просмотреть матчи | ФТ-10 | `AdminService.list_matches`, `SQLAlchemyMatchRepository.list_matches`, `GET /api/admin/matches`, `AdminView` | `5.4` |
| `UC-18` | Отменить результат матча | ФТ-10 | `AdminService.cancel_match`, `SQLAlchemyMatchRepository.cancel_and_revert_points`, `SQLAlchemyAuditRepository`, `POST /api/admin/matches/{id}/cancel`, `AdminView` | `5.4` |
| `UC-19` | Управлять модераторами | ФТ-10 | `AdminService.set_moderator`, `SQLAlchemyComplaintRepository.release_by_moderator`, `PATCH /api/admin/users/{id}/role`, `AdminView` | `5.4` |
| `UC-20` | Просмотреть историю партий | ФТ-11 | `RatingService.get_history`, `SQLAlchemyMatchRepository.get_user_history`, `GET /api/matches/history`, `HistoryView` | `5.5` |

Сквозные инфраструктурные модули (`architecture.pdf` табл. 10):
- Обратный прокси (`Nginx`): Шаги `1.2`, `4.4`, `4.5`.
- `RBACGuard / AuthMiddleware`: Шаги `2.4`, `4.2`, `5.2`–`5.5`.
- `WebSocketConnectionManager (Heartbeat)`: Шаги `4.2`, `4.3`.
- `Observability Component (Prometheus + structlog)`: Шаги `1.1`, `1.2`, `3.5`, `5.6`.
- `Alembic Migrations & CI/CD (Docker, GitHub Actions)`: Шаги `1.2`, `1.4`, `1.5`, `5.6`.

---

## 2. Дерево проекта

```text
maze-clash/
├── analytics.pdf                     # Исходная аналитика (уже в корне)
├── architecture.pdf                  # Исходная архитектура (уже в корне)
├── design.docx                       # Исходный дизайн-документ (уже в корне)
├── PLAN.md                           # Настоящий план реализации
├── docs/
│   └── TRACE.md                      # Копия таблицы 9 из architecture.pdf
├── .env.example                      # Шаблон переменных окружения (без прод-секретов)
├── docker-compose.yml                # Nginx, Backend (1 Uvicorn worker), PostgreSQL 16, Redis 7, Prometheus
├── .github/
│   └── workflows/
│       └── ci.yml                    # GitHub Actions: lint, unit/integration/load tests, frontend build
├── infra/
│   ├── nginx/
│   │   └── nginx.conf                # TLS/HTTP, SPA static, /api/* и WS /ws (таймауты, Upgrade)
│   └── prometheus/
│       └── prometheus.yml            # Scrape backend:8000/metrics
├── backend/
│   ├── Dockerfile                    # Python 3.12-slim + Uvicorn (1 worker)
│   ├── pyproject.toml                # Зависимости (FastAPI, SQLAlchemy 2, asyncpg, alembic, redis, argon2-cffi, pyjwt, structlog, prometheus-client, pytest, httpx)
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/
│   │       └── 0001_initial_schema.py # Таблицы users, matches, complaints, audit_logs, индексы и CHECK-ограничения
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                   # Сборка FastAPI, lifespan (DB/Redis, GameSessionManager, graceful shutdown), /metrics
│   │   ├── seed_admin.py             # Идемпотентный seed первого администратора [ДОПУЩЕНИЕ]
│   │   ├── core/
│   │   │   ├── config.py             # Settings (env: DB, Redis, JWT, MatchConfig, Admin seed)
│   │   │   ├── logging.py            # Настройка structlog (фильтрация password/token)
│   │   │   ├── metrics.py            # Метрики Prometheus (turn_resolution_seconds, active_matches_total, ws_connections_total)
│   │   │   └── security.py           # Argon2id (hash/verify через asyncio.to_thread) и JWT (HS256 create/decode)
│   │   ├── domain/                   # Чистый слой предметной области (без SQLAlchemy/FastAPI)
│   │   │   ├── enums.py              # UserRole, UserStatus, MatchStatus, MatchOutcome, DifficultyLevel, Direction, ComplaintStatus, ComplaintDecision
│   │   │   ├── entities.py           # User, Match, Complaint, AuditLog
│   │   │   ├── repositories.py       # IUserRepository, IMatchRepository, IComplaintRepository, IAuditRepository
│   │   │   └── exceptions.py         # Доменные ошибки (ConflictError, ValidationError, ForbiddenError, NotFoundError, ...)
│   │   ├── modules/                  # Слой бизнес-модулей (зависит только от domain/ и внутренних портов)
│   │   │   ├── auth/
│   │   │   │   ├── dto.py
│   │   │   │   └── service.py        # AuthService (register, login)
│   │   │   ├── game_engine/
│   │   │   │   ├── config.py         # MatchConfig (turn=15s, reconnect=30s, vision_radius, max_consecutive_skips, sizes, loop_factor)
│   │   │   │   ├── dto.py            # Position, CellDTO, MatchStateDTO, MoveCommandDTO, TurnResult
│   │   │   │   ├── ports.py          # IMatchNotifier, IMatchLifecycleHandler
│   │   │   │   ├── maze.py           # MazeGrid (клетки W×H + BitMatrix стен), MazeGenerator (ensure_connectivity, ensure_multiple_routes)
│   │   │   │   ├── fog_of_war.py     # PlayerMatchState, FogOfWarService
│   │   │   │   ├── turn_resolver.py  # TurnResolver (одновременный расчёт, стена/граница, ничья/победа)
│   │   │   │   ├── timers.py         # MatchTimerManager (time.monotonic, pause/resume остатка, 30s reconnect)
│   │   │   │   ├── session.py        # MatchSession (asyncio.Lock, accept_move, resolve_turn, рассылка вне Lock, замер turn_resolution_seconds)
│   │   │   │   └── manager.py        # GameSessionManager (active_matches, user_to_match, shutdown)
│   │   │   ├── matchmaking/
│   │   │   │   ├── dto.py
│   │   │   │   ├── ports.py          # IQueueAdapter
│   │   │   │   └── service.py        # MatchmakingService (join_queue, leave_queue, _try_pair)
│   │   │   ├── rating/
│   │   │   │   ├── dto.py
│   │   │   │   ├── ports.py          # ILeaderboardCache
│   │   │   │   └── service.py        # RatingService (finalize_match, get_leaderboard, get_history)
│   │   │   └── moderation/
│   │   │       ├── dto.py
│   │   │       ├── complaint_service.py # ComplaintService (submit, take_for_review, decide)
│   │   │       └── admin_service.py     # AdminService (list_users, set_block, set_moderator, list_matches, cancel_match)
│   │   ├── infrastructure/           # Слой доступа к данным и адаптеры Redis
│   │   │   ├── db/
│   │   │   │   ├── session.py        # AsyncEngine, async_sessionmaker
│   │   │   │   ├── models.py         # SQLAlchemy ORM таблицы
│   │   │   │   └── repositories.py   # SQLAlchemyUserRepository, SQLAlchemyMatchRepository, SQLAlchemyComplaintRepository, SQLAlchemyAuditRepository
│   │   │   └── redis/
│   │   │       ├── client.py         # redis.asyncio pool
│   │   │       └── adapters.py       # RedisCacheAndQueueAdapter (Lua-очереди, кэш лидерборда)
│   │   └── gateway/                  # Шлюзовый слой (FastAPI REST + WebSocket + RBAC)
│   │       ├── dependencies.py       # get_current_user, require_roles (RBACGuard), DI-провайдеры сервисов
│   │       ├── ws_manager.py         # WebSocketConnectionManager (реестр сокетов, heartbeat 2 с, маршрутизация)
│   │       └── routers/
│   │           ├── health.py         # GET /api/health
│   │           ├── auth.py           # POST /api/auth/register, POST /api/auth/login, GET /api/auth/me [ДОПУЩЕНИЕ]
│   │           ├── ws.py             # WS /ws?token=<JWT>
│   │           ├── leaderboard.py    # GET /api/leaderboard?page=1
│   │           ├── complaints.py     # POST /api/complaints
│   │           ├── moderation.py     # GET /api/moderation/complaints, POST .../claim, POST .../resolve
│   │           ├── admin.py          # GET/PATCH /api/admin/users..., GET/POST /api/admin/matches...
│   │           └── matches.py        # GET /api/matches/history (ФТ-11 — шаг 5.5)
│   └── tests/
│       ├── conftest.py               # Фикстуры тестовой БД, Redis, TestClient / httpx.AsyncClient
│       ├── unit/
│       │   ├── test_observability.py
│       │   ├── test_domain_and_enums.py
│       │   ├── test_auth_service.py
│       │   ├── test_game_dtos.py
│       │   ├── test_maze_generator.py
│       │   ├── test_fog_of_war.py
│       │   ├── test_turn_resolver.py
│       │   ├── test_match_timers_and_session.py
│       │   ├── test_rating_and_moderation_unit.py
│       │   └── test_admin_unit.py
│       ├── integration/
│       │   ├── test_migrations_and_redis.py
│       │   ├── test_auth_api.py
│       │   ├── test_matchmaking_concurrency.py
│       │   ├── test_ws_gateway.py
│       │   ├── test_ws_match_lifecycle.py
│       │   ├── test_fog_security_ws.py
│       │   ├── test_rating_leaderboard_api.py
│       │   ├── test_moderation_api.py
│       │   ├── test_admin_api.py
│       │   └── test_history_api.py
│       └── load/
│           └── test_100_concurrent_matches.py
├── tools/
│   └── maze_stats.py                 # Статистика генератора: средний кратчайший путь, доля 2+ маршрутов, время генерации
└── frontend/
    ├── Dockerfile                    # Сборка Vite -> статика для Nginx (или multi-stage с Nginx)
    ├── package.json                  # React 18, TypeScript, Vite, Vitest, Testing Library
    ├── tsconfig.json
    ├── vite.config.ts
    ├── index.html
    └── src/
        ├── main.tsx
        ├── App.tsx                   # Роутинг по ролям и экранам
        ├── types/
        │   └── contracts.ts          # Типы DTO и WS-событий
        ├── api/
        │   ├── client.ts             # Auth & API Client (fetch + JWT + error handling)
        │   └── ws.ts                 # WS Session Client (reconnect, queue/move, sync turn_deadline_utc)
        ├── state/
        │   └── authContext.tsx
        ├── canvas/
        │   ├── MazeRenderer.ts       # Отрисовка памяти карты, видимой зоны, стен, выхода, игроков
        │   └── CanvasMaze.tsx        # React-обёртка над HTML5 Canvas
        ├── components/
        │   ├── Navbar.tsx
        │   ├── ProtectedRoute.tsx
        │   └── ComplaintModal.tsx    # Подача жалобы (из MatchView и HistoryView)
        ├── views/
        │   ├── AuthView.tsx          # Регистрация и вход
        │   ├── LobbyView.tsx         # Кнопка «Старт» + выбор уровня (<= 2 действий)
        │   ├── MatchView.tsx         # Игровой экран, таймеры, туман войны, итог матча
        │   ├── LeaderboardView.tsx   # Постраничный лидерборд с местом игрока
        │   ├── ModerationView.tsx    # Очередь жалоб, взятие, бан/отклонение
        │   ├── AdminView.tsx         # Пользователи, блокировка, модераторы, матчи, отмена результата
        │   └── HistoryView.tsx       # История партий (ФТ-11 — шаг 5.5)
        └── tests/
            ├── AuthView.test.tsx
            ├── LobbyView.test.tsx
            ├── CanvasMaze.test.tsx
            ├── MatchView.test.tsx
            ├── LeaderboardView.test.tsx
            ├── ModerationAndAdmin.test.tsx
            └── HistoryView.test.tsx
```

---

## 3. План по итерациям и шагам (согласно `architecture.pdf` 3.3.5)

> Зависимости направлены строго сверху вниз (`Gateway → Modules → Domain`, а реализации интерфейсов подключаются через DI/порты в `Infrastructure` и `main.py`). Ни один шаг не зависит от более позднего.

### Итерация 1. Инфраструктурный каркас (`architecture.pdf` 3.3.5 (1), табл. 1, табл. 2, табл. 10)

- [x] **Шаг 1.1. Каркас backend-проекта, конфигурация и наблюдаемость (`structlog` + `/metrics`)**
  - **Цель:** Развернуть структуру Python 3.12 / FastAPI приложения, типизированные настройки (`Settings`), структурированное логирование без утечки паролей/токенов и базовый endpoint `/metrics` и `/api/health`.
  - **Файлы:** `backend/pyproject.toml`, `backend/app/__init__.py`, `backend/app/core/config.py`, `backend/app/core/logging.py`, `backend/app/core/metrics.py`, `backend/app/gateway/routers/health.py`, `backend/app/main.py`, `backend/tests/unit/test_observability.py`, `.env.example`.
  - **ФТ / UC / СЦ / Архитектура:** Сквозное требование безопасности логов (`UC-01`: «не записывается в журналы»), НФТ «Ограничения реализации» (мониторинг), `architecture.pdf` 3.1.3 (`Observability Component`), табл. 10.
  - **Тесты:** Unit-тест в `backend/tests/unit/test_observability.py`: проверка маскирования полей `password`/`password_confirm`/`token` в `structlog`, проверка ответа `200 OK` на `GET /api/health` и `GET /metrics` (Prometheus text format).
  - **Команда проверки:** `cd backend && pytest tests/unit/test_observability.py -q`
  - **Критерий готовности:** Приложение стартует через `uvicorn app.main:app --workers 1`, `/api/health` возвращает `200`, `/metrics` отдаёт метрики Prometheus, логи пишутся в JSON без секретов.

- [x] **Шаг 1.2. Контейнеризация Docker Compose, Nginx Gateway и Prometheus**
  - **Цель:** Настроить локальное окружение из контейнеров (`postgres`, `redis`, `backend`, `nginx`, `prometheus`) с 1 worker-процессом Uvicorn (`architecture.pdf` табл. 8) и проксированием `/api/*`, `/ws` и SPA-статики через Nginx.
  - **Файлы:** `docker-compose.yml`, `backend/Dockerfile`, `infra/nginx/nginx.conf`, `infra/prometheus/prometheus.yml`, `frontend/Dockerfile` (временная заглушка `index.html` до шага 4.4, чтобы Nginx сразу стартовал).
  - **ФТ / UC / СЦ / Архитектура:** НФТ «Ограничения реализации» и «Совместимость», `architecture.pdf` 3.1.2 (табл. 1, рис. 2), табл. 8 (1 worker Uvicorn), табл. 10 (`Обратный прокси (Nginx)`).
  - **Тесты:** Smoke-проверка сборки контейнеров, healthcheck `postgres` и `redis`, проксирование `GET /api/health` через Nginx и успешный scrape таргета `backend:8000/metrics` в Prometheus.
  - **Команда проверки:** `docker compose config && docker compose up -d --build && curl -fsS http://localhost/api/health`
  - **Критерий готовности:** Все 5 контейнеров в статусе `healthy`/`running`, Nginx маршрутизирует `/api/*`, Prometheus видит target `UP`.

- [x] **Шаг 1.3. Слой предметной области (`Domain Layer`: сущности, перечисления, абстрактные репозитории)**
  - **Цель:** Определить ядро домена строго без зависимостей от SQLAlchemy, FastAPI и Redis (`architecture.pdf` 3.2.1, рис. 5).
  - **Файлы:** `backend/app/domain/enums.py`, `backend/app/domain/entities.py`, `backend/app/domain/repositories.py`, `backend/app/domain/exceptions.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ДС-1`, `ДС-2`, `ДС-3`, `architecture.pdf` 3.2.1 (рис. 5: `User`, `Match`, `Complaint`, `AuditLog`, `DomainEnums`, `IUserRepository`, `IMatchRepository`, `IComplaintRepository`, `IAuditRepository`), табл. 2 (`p1_points`, `p2_points`, `finished_at` + `created_at`).
  - **Тесты:** Unit-тесты в `backend/tests/unit/test_domain_and_enums.py`: проверка доменных методов (`User.can_login()`, `User.can_play()`, `Match.finish()`, `Match.cancel_result()`, `Complaint.assign()`, `Complaint.resolve()`, `Complaint.return_to_queue()`), переходов состояний `ДС-1`–`ДС-3` и отсутствия импортов `sqlalchemy`/`fastapi`/`redis` в `app/domain`.
  - **Команда проверки:** `cd backend && pytest tests/unit/test_domain_and_enums.py -q`
  - **Критерий готовности:** Все доменные инварианты (запрет отмены активного матча, запрет пересмотра решённой жалобы и т.д.) проверены unit-тестами; `app/domain` не импортирует инфраструктурные библиотеки.

- [x] **Шаг 1.4. Схема PostgreSQL 16, миграции Alembic и базовый клиент Redis 7**
  - **Цель:** Описать ORM-модели, создать первую миграцию Alembic со всеми ограничениями целостности (`architecture.pdf` табл. 2) и подключить пул `redis.asyncio`.
  - **Файлы:** `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/versions/0001_initial_schema.py`, `backend/app/infrastructure/db/session.py`, `backend/app/infrastructure/db/models.py`, `backend/app/infrastructure/redis/client.py`, `backend/tests/conftest.py`, `backend/tests/integration/test_migrations_and_redis.py`.
  - **ФТ / UC / СЦ / Архитектура:** `architecture.pdf` 3.2.2 (табл. 2: уникальный функциональный индекс `LOWER(username)`, `CHECK (total_points >= 0)`, `CHECK (player1_id <> player2_id)`, индекс `(status, finished_at DESC)`, `UNIQUE (match_id, reporter_id)`), табл. 10 (`Alembic Migrations`), `UC-01`, `UC-12`.
  - **Тесты:** Интеграционные тесты `test_migrations_and_redis.py`: прогон `alembic upgrade head` и `downgrade`/`upgrade`, проверка на уровне PostgreSQL срабатывания `UNIQUE LOWER(username)`, `CHECK (total_points >= 0)`, `CHECK (player1_id <> player2_id)`, `UNIQUE (match_id, reporter_id)`, а также `PING` в Redis 7.
  - **Команда проверки:** `cd backend && alembic upgrade head && pytest tests/integration/test_migrations_and_redis.py -q`
  - **Критерий готовности:** Миграции применяются на чистую БД без ошибок; ограничения целостности СУБД реально блокируют некорректные записи; соединение с Redis работает.

- [x] **Шаг 1.5. Базовый конвейер CI в GitHub Actions**
  - **Цель:** Настроить автоматическую проверку линтинга, миграций и тестов в GitHub Actions с сервисными контейнерами PostgreSQL 16 и Redis 7 (последующие шаги будут автоматически подхватываться этим CI).
  - **Файлы:** `.github/workflows/ci.yml`.
  - **ФТ / UC / СЦ / Архитектура:** `design.docx` разд. 7 (НФТ «Ограничения реализации»: автоматическая сборка и прогон автотестов), `architecture.pdf` 3.3.5 (1), табл. 10.
  - **Тесты:** Валидация YAML-конфигурации CI; прогон шага backend unit + integration на локальном стенде/в CI.
  - **Команда проверки:** `cd backend && pytest tests/unit tests/integration/test_migrations_and_redis.py -q`
  - **Критерий готовности:** Workflow `.github/workflows/ci.yml` описан без хардкодных секретов и воспроизводит команды шагов 1.1–1.4.

---

### Итерация 2. Auth & User Module и RBAC-middleware (`ФТ-1`, `architecture.pdf` 3.3.5 (2)) — ЗАВЕРШЕНА (`2.1`–`2.4`)

- [x] **Шаг 2.1. Репозиторий пользователей `SQLAlchemyUserRepository` и крипто-утилиты (`Argon2id` + `JWT`)**
  - **Цель:** Реализовать чтение/создание пользователей в PostgreSQL с регистронезависимым поиском по логину и безопасное хеширование паролей (`Argon2id`, вызов хеширования и проверки строго через `asyncio.to_thread` во избежание блокировки event loop во время матчей `[ДОПУЩЕНИЕ №15]`) с выпуском/валидацией `JWT` (`HS256`, `exp = 24 ч` `[ДОПУЩЕНИЕ]`).
  - **Файлы:** `backend/app/core/security.py`, `backend/app/infrastructure/db/repositories.py` (`SQLAlchemyUserRepository` — `get_by_id`, `get_by_login_ci`, `create`).
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-1`, `UC-01`, `UC-02`, `Д-17` (аналитика: логин без учёта регистра), `architecture.pdf` 3.1.3, 3.2.1 (`IUserRepository`).
  - **Тесты:** Unit-тест криптографии (`Argon2id` verify/невалидный хэш, просроченный/подделанный `JWT`); интеграционный тест вставки/поиска по разному регистру логина (`PlayerOne` vs `playerone`) в `SQLAlchemyUserRepository`.
  - **Команда проверки:** `cd backend && pytest tests/unit/test_auth_service.py -q`
  - **Критерий готовности:** Хеширование и проверка паролей работают через `Argon2id`, `get_by_login_ci` находит пользователя вне зависимости от регистра.

- [x] **Шаг 2.2. Сервис аутентификации `AuthService` (`UC-01`, `UC-02`)**
  - **Цель:** Реализовать бизнес-правила регистрации и входа: валидация логина (`3..32`, `[a-zA-Z0-9_]`), пароля (`8..128`) и совпадения повтора, принудительная роль `PLAYER` и статус `ACTIVE`, проверка статуса `BLOCKED` строго *после* проверки пары логин/пароль (чтобы не раскрывать факт блокировки постороннему по `UC-02`).
  - **Файлы:** `backend/app/modules/auth/dto.py`, `backend/app/modules/auth/service.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-1`, `UC-01`, `UC-02`, `СЦ-01`, `СЦ-02`, `ДС-3`, `architecture.pdf` 3.2.1 (`AuthService`).
  - **Тесты:** Unit-тесты `backend/tests/unit/test_auth_service.py` (с mock `IUserRepository`): `СЦ-01` основной поток, И1 (неверный формат логина/пароля, несовпадение повтора), И2 (дубль без учёта регистра), `СЦ-02` И1 (неверный пароль у заблокированного возвращает ровно то же сообщение «неверный логин или пароль»), И2 (верный пароль у заблокированного отклоняется).
  - **Команда проверки:** `cd backend && pytest tests/unit/test_auth_service.py -q`
  - **Критерий готовности:** Все ветки `СЦ-01` и `СЦ-02` покрыты unit-тестами; при регистрации невозможно передать роль `MODERATOR`/`ADMIN`.

- [x] **Шаг 2.3. Скрипт начального создания администратора (`seed_admin`) `[ДОПУЩЕНИЕ]`**
  - **Цель:** Обеспечить воспроизводимое создание первого администратора при развёртывании системы (так как регистрация создаёт только `PLAYER`).
  - **Файлы:** `backend/app/seed_admin.py`, обновление `docker-compose.yml` / entrypoint.
  - **ФТ / UC / СЦ / Архитектура:** `analytics.pdf` `Д-14` («Администраторы создаются при развёртывании системы»), `ФТ-10`, `[ДОПУЩЕНИЕ №6]`.
  - **Тесты:** Интеграционный тест идемпотентности `seed_admin` (`backend/tests/integration/test_seed_admin.py`): первый запуск создаёт `ADMIN` с хешем Argon2id, повторный запуск не падает и не дублирует запись.
  - **Команда проверки:** `cd backend && python -m app.seed_admin && pytest tests/integration/test_seed_admin.py -q`
  - **Критерий готовности:** После старта БД в системе гарантированно есть ровно один начальный `ADMIN`, данные читаются из env.

- [x] **Шаг 2.4. `API & Auth Middleware` (`RBACGuard`) и REST-маршруты `/api/auth/*`**
  - **Цель:** Реализовать FastAPI-зависимости `get_current_user` (с проверкой подписи JWT и чтением актуальных `status == ACTIVE` и `role` напрямую из PostgreSQL по PK `users.id` без Redis-кэша статуса `[ДОПУЩЕНИЕ №3]`) и `require_roles(...)`, а также эндпоинты `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me` `[ДОПУЩЕНИЕ №12]`.
  - **Файлы:** `backend/app/gateway/dependencies.py`, `backend/app/gateway/routers/auth.py`, `backend/app/main.py`, `backend/tests/integration/test_auth_api.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-1`, `UC-01`, `UC-02`, `СЦ-01`, `СЦ-02`, НФТ «Безопасность» (доступ только авторизованным, разграничение по ролям), `architecture.pdf` табл. 3, табл. 10 (`RBACGuard`).
  - **Тесты:** Интеграционные тесты (`pytest + httpx`) в `test_auth_api.py`: регистрация, дубль логина (`409`), невалидный формат (`422`), вход активного пользователя (`200` + JWT + роль), неверный пароль (`401` без уточнения поля), заблокированный пользователь с неверным паролем (`401`) и с верным паролем (`403`), доступ с уже выданным JWT после блокировки в БД (`403`), проверка `RBACGuard` на тестовом маршруте фикстуры с `require_roles(UserRole.ADMIN)` (доступ игрока отклонён `403`, гостя без токена на `/api/auth/me` — `401`).
  - **Команда проверки:** `cd backend && pytest tests/integration/test_auth_api.py -q`
  - **Критерий готовности:** Все сценарии `СЦ-01`, `СЦ-02` и отзыв доступа у уже выданного токена при блокировке подтверждены интеграционными тестами.

---

### Итерация 3. Game Engine Module (`ФТ-3`, `ФТ-4`, `ФТ-5`, определение исхода `ФТ-6`, `architecture.pdf` 3.3.5 (3)) — ЗАВЕРШЕНА (`3.1`–`3.5`)

> Игровой движок строится полностью в памяти (`In-Memory`), без единого SQL-запроса при разрешении хода. Зависимости от будущего `WebSocketConnectionManager` (Итерация 4) и `RatingService` (Итерация 5) инвертированы через порты `IMatchNotifier` и `IMatchLifecycleHandler` в `app/modules/game_engine/ports.py`.

- [x] **Шаг 3.1. Конфигурация `MatchConfig`, DTO движка и порты `IMatchNotifier` / `IMatchLifecycleHandler`**
  - **Цель:** Зафиксировать параметры матча строго в `MatchConfig`: `turn_timeout_sec=15`, `reconnect_timeout_sec=30`, `sizes_by_level` в **клетках** (`easy=14×14`, `medium=19×19`, `hard=24×24`, уточнено в шаге `3.2а` с начальных `12×12` / `16×16` / `20×20` `[ДОПУЩЕНИЕ №2]`), `vision_radius=2` (`[ДОПУЩЕНИЕ №2]`), `loop_factor=0.10` (`[ДОПУЩЕНИЕ №14]`), `max_consecutive_skips=10` (`[ДОПУЩЕНИЕ №2]`), строгие DTO (`MoveCommandDTO`, `MatchStateDTO` с `vision_radius` и опциональным `discovered_cells` `[ДОПУЩЕНИЕ №4]`) и интерфейсы уведомлений/жизненного цикла.
  - **Файлы:** `backend/app/modules/game_engine/config.py`, `backend/app/modules/game_engine/dto.py`, `backend/app/modules/game_engine/ports.py`, `backend/tests/unit/test_game_dtos.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-3`, `ФТ-4`, `ФТ-5`, `UC-05`, `UC-08`, `architecture.pdf` 3.1.4 (рис. 4: `MatchConfig`), 3.2.1 (рис. 5: `MoveCommandDTO`, `MatchStateDTO`), табл. 8 (защита от утечки и бесконечного удержания).
  - **Тесты:** Unit-тест сериализации `MatchStateDTO` в `backend/tests/unit/test_game_dtos.py`: явная проверка, что схема DTO не содержит полей `seed`, `walls`, `maze` или скрытых данных, а `MoveCommandDTO` отклоняет невалидные направления.
  - **Команда проверки:** `cd backend && pytest tests/unit/test_game_dtos.py -q`
  - **Критерий готовности:** Контракты DTO и порты движка определены и не зависят от FastAPI/SQLAlchemy.

- [x] **Шаг 3.2. `MazeGenerator` и `MazeGrid` (процедурная генерация, связность и 2+ независимых маршрута `[ДОПУЩЕНИЕ №14]`)**
  - **Цель:** Реализовать `MazeGrid` как сетку проходимых **клеток** `W×H` (размеры только из `MatchConfig`: `14×14`, `19×19`, `24×24`, уточнено в шаге `3.2а`; стены хранятся на рёбрах в `BitMatrix`, а не в блоках `(2n+1)` `[ДОПУЩЕНИЕ №2]`) и детерминированный по `seed` `MazeGenerator`: (1) построение связного остовного лабиринта; (2) добавление проходов по `loop_factor` (`0.10` от числа клеток); (3) `ensure_multiple_routes()` — проверка наличия >= 2 рёберно-непересекающихся маршрутов от общего `start_pos` к удалённому `exit_pos` (последовательное удаление по одному ребру кратчайшего пути и BFS-проверка достижимости; при обнаружении моста — добавление обходного прохода вдоль пути в пределах лимита попыток и с детерминированным запасным вариантом). Целевой средний кратчайший путь: ~30 / 45 / 60 ходов для `easy`/`medium`/`hard`.
  - **Файлы:** `backend/app/modules/game_engine/maze.py`, `backend/tests/unit/test_maze_generator.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-3`, `UC-04`, `Д-02`, `Д-08`, `[ДОПУЩЕНИЕ №2]`, `[ДОПУЩЕНИЕ №14]`, `architecture.pdf` 3.1.4 (рис. 4: `MazeGenerator`, `MazeGrid`), табл. 8.
  - **Тесты:** Unit-тесты `test_maze_generator.py`: детерминированность (одинаковый `seed` → идентичный `MazeGrid`), размеры `14×14` / `19×19` / `24×24` из `MatchConfig`, проверка `ensure_connectivity` и `ensure_multiple_routes` (>= 2 рёберно-непересекающихся маршрута, 100% успешность) минимум на **200 разных `seed`** для каждого уровня сложности (`easy`, `medium`, `hard`), проверка удалённости `exit_pos` от `start_pos` и непроходимости за границы/через стены.
  - **Команда проверки:** `cd backend && pytest tests/unit/test_maze_generator.py -q`
  - **Критерий готовности:** Для всех 200+ seed на каждом уровне 100% лабиринтов связны, имеют >= 2 независимых маршрутов, детерминированы по `seed` и укладываются в лимит времени генерации.

- [x] **Шаг 3.2а. Скрипт замера характеристик лабиринта `tools/maze_stats.py` (`[ДОПУЩЕНИЕ №2]`, `[ДОПУЩЕНИЕ №14]`)**
  - **Цель:** Реализовать CLI-утилиту `tools/maze_stats.py`, прогоняющую генерацию по >= 200 `seed` для `easy`, `medium`, `hard` и выводящую средний кратчайший путь (сверка с целью ~30 / 45 / 60 ходов), долю лабиринтов с >= 2 независимыми маршрутами (100%) и время генерации (с проверкой быстродействия по `[ДОПУЩЕНИЕ №15]`). При необходимости скорректировать `loop_factor` / правило выбора `exit_pos` в `MatchConfig` без изменения ядра.
  - **Файлы:** `tools/maze_stats.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-3`, `UC-04`, `[ДОПУЩЕНИЕ №2]`, `[ДОПУЩЕНИЕ №14]`, `[ДОПУЩЕНИЕ №15]`.
  - **Тесты:** Запуск скрипта на 200+ seed по каждому уровню с проверкой доли 2+ маршрутов == 100% и среднего кратчайшего пути.
  - **Команда проверки:** `PYTHONPATH=backend python3 tools/maze_stats.py --seeds 200`
  - **Критерий готовности:** Отчёт выведен для всех 3 уровней, 100% лабиринтов имеют >= 2 независимых маршрутов, средние длины путей соответствуют ориентирам 30 / 45 / 60.

- [x] **Шаг 3.3. `FogOfWarService` и `PlayerMatchState` (туман войны и память карты `O(R²)`)**
  - **Цель:** Реализовать расчёт видимых клеток в радиусе `vision_radius` (стены обзор не закрывают, `Д-07`), независимое накопление `discovered_cells` для каждого игрока и формирование индивидуального `MatchStateDTO` (координаты соперника передаются только при попадании в радиус видимости, полная карта и `seed` отсутствуют).
  - **Файлы:** `backend/app/modules/game_engine/fog_of_war.py`, `backend/tests/unit/test_fog_of_war.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-5`, `UC-08`, `Д-07`, `СЦ-03`, `СЦ-04`, `СЦ-06`, НФТ «Безопасность», `architecture.pdf` 3.1.4 (рис. 4), табл. 7, табл. 8 (`O(R^2)`).
  - **Тесты:** Unit-тесты `test_fog_of_war.py`: видимость только в пределах `vision_radius`, `opponent_pos is None` когда соперник за пределами радиуса и не `None` когда внутри, изолированность `discovered_cells` между `p1` и `p2`, возврат `discovered_cells` только самому игроку при реконнекте, отсутствие `seed` и невидимых клеток в сериализованном JSON `MatchStateDTO`.
  - **Команда проверки:** `cd backend && pytest tests/unit/test_fog_of_war.py -q`
  - **Критерий готовности:** Ни один тест не находит утечки координат соперника, `seed` или клеток вне зоны видимости/памяти.

- [x] **Шаг 3.4. `TurnResolver` (одновременное разрешение ходов, пропуски и определение исхода)**
  - **Цель:** Реализовать чистую функцию одновременного применения ходов обоих игроков: движение, упор в стену/границу оставляет на месте и считается состоявшимся (`Д-03`), игроки не блокируют друг друга (`Д-04`), пропуск сохраняет позицию (`UC-07`), определение исходов `WIN` / `DRAW` (`Д-06`) и автозавершение `ABORTED` при достижении `max_consecutive_skips` подряд обоими игроками (`[ДОПУЩЕНИЕ №2]`).
  - **Файлы:** `backend/app/modules/game_engine/turn_resolver.py`, `backend/tests/unit/test_turn_resolver.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-3`, `ФТ-4`, `ФТ-6`, `UC-06`, `UC-07`, `UC-10`, `АД-2`, `АД-4`, `СЦ-04`, `СЦ-05`, `СЦ-07`, `architecture.pdf` 3.1.4 (рис. 4: `TurnResolver`).
  - **Тесты:** Unit-тесты `test_turn_resolver.py`: одновременный ход в одну клетку (не блокируют друг друга), ход в стену/границу (позиция прежняя), инвариантность к порядку игроков в `Dict`, достижение выхода одним (`WIN`), обоими на одном ходу (`DRAW`), пропуск одного/обоих (`UC-07`), срабатывание `max_consecutive_skips` → `ABORTED` и сброс счётчика при реальном ходе хотя бы одного игрока.
  - **Команда проверки:** `cd backend && pytest tests/unit/test_turn_resolver.py -q`
  - **Критерий готовности:** Вся логика разрешения такта чиста, детерминирована, не содержит I/O и покрывает все ветви `АД-2` и `АД-4`.

- [x] **Шаг 3.5. `MatchTimerManager`, `MatchSession` и `GameSessionManager` (таймеры 15 с / 30 с, пауза/реконнект, измерение `turn_resolution_seconds` < 200 мс)**
  - **Цель:** Реализовать потокобезопасное (`asyncio.Lock`) управление сессией матча, отсчёт таймеров по `time.monotonic()` (`15 с` на ход вне зависимости от уровня, остановка и продолжение с остатка при паузе, независимые `30 с` таймеры переподключения для каждого игрока), реестр `active_matches` / `user_to_match`, graceful shutdown с завершением незавершённых матчей как `ABORTED`. В `MatchSession` замерять `time.monotonic()` от приёма второго хода (или срабатывания таймера хода) до завершения рассылки `turn.state` обоим игрокам и записывать значение в Prometheus-гистограмму `turn_resolution_seconds` (`[ДОПУЩЕНИЕ №15]`). Рассылку `turn.state` выполнять **вне `asyncio.Lock` матча** через `asyncio.gather` с тайм-аутом на каждый сокет; финализацию матча в БД (`finalize_match`) вызывать **после** отправки `turn.state` (вне замера `turn_resolution_seconds`).
  - **Файлы:** `backend/app/modules/game_engine/timers.py`, `backend/app/modules/game_engine/session.py`, `backend/app/modules/game_engine/manager.py`, `backend/tests/unit/test_match_timers_and_session.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-3`, `ФТ-4`, `ФТ-5`, `ФТ-6`, `UC-04`–`UC-10`, `АД-3`, `ДС-1`, `СЦ-04`–`СЦ-07`, НФТ `200 мс`, `15 с`, `30 с`, `[ДОПУЩЕНИЕ №9]`, `[ДОПУЩЕНИЕ №15]`, `architecture.pdf` 3.1.4 (рис. 4), табл. 8.
  - **Тесты:** Unit-тесты `test_match_timers_and_session.py` (с ускоренными конфигурациями таймеров и фейковым нотификатором/lifecycle-обработчиком + замером на реальном `15 с` конфиге для проверки `turn_deadline_utc`):
    - приём обоих ходов резолвит такт немедленно без ожидания 15 с (`Д-05`);
    - повторный ход в одном такте и ход во время `PAUSED` отклоняются (`СЦ-04` И2, И5);
    - **порядок событий на победном ходу (`[ДОПУЩЕНИЕ №9]`):** нотификатор получает строго сначала `turn.state`, затем `match.finished`, и `finalize_match` вызывается уже после отправки `turn.state`;
    - истечение таймера хода засчитывает пропуск и запускает следующий такт (`СЦ-05`, таймер 15 с для `easy`/`medium`/`hard`);
    - обрыв одного игрока переводит в `PAUSED`, останавливает таймер хода с сохранением остатка и при возврате `< 30 с` продолжает с остатка (`СЦ-06`);
    - истечение `30 с` при одном активном → `TECH_WIN`; при отсутствии обоих (`СЦ-06` А1, И2) → `ABORTED`;
    - бенчмарк и проверка Prometheus-гистограммы `turn_resolution_seconds`: 1000 разрешений хода выполняются `< 10 мс` на тик (при 0 SQL/Redis в тике), а рассылка не удерживает `asyncio.Lock`;
    - graceful shutdown переводит активные матчи в `ABORTED`.
  - **Команда проверки:** `cd backend && pytest tests/unit/test_match_timers_and_session.py -q`
  - **Критерий готовности:** Игровой движок полностью автономно проходит все сценарии `СЦ-04`–`СЦ-07` в памяти и укладывается в `< 200 мс`.

---

### Итерация 4. Matchmaking Module, WebSocketConnectionManager и клиентский SPA (`ФТ-2`–`ФТ-5`, `architecture.pdf` 3.3.5 (4)) — ЗАВЕРШЕНА (`4.1`–`4.5`)

- [x] **Шаг 4.1. `RedisCacheAndQueueAdapter` и `MatchmakingService` (атомарные очереди по уровням сложности)**
  - **Цель:** Реализовать очереди матчмейкинга по уровням `easy`/`medium`/`hard` в Redis с атомарным подбором пары (Lua-скрипт для проверки/извлечения ожидающего без состояния гонки и учётом индекса «игрок в очереди»), запретом двойного входа в очередь/активный матч (`Д-10`), запретом для `BLOCKED`/`ADMIN`, отменой поиска `leave_queue` и удалением при разрыве соединения.
  - **Файлы:** `backend/app/modules/matchmaking/dto.py`, `backend/app/modules/matchmaking/ports.py`, `backend/app/modules/matchmaking/service.py`, `backend/app/infrastructure/redis/adapters.py` (часть очередей), `backend/tests/integration/test_matchmaking_concurrency.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-2`, `UC-03`, `UC-04`, `СД-1`, `АД-1`, `СЦ-03` (основной поток, А1, А2, И1–И4), `architecture.pdf` 3.1.3, 3.2.1 (`MatchmakingService`), табл. 8 (Race Condition при подборе).
  - **Тесты:** Интеграционные тесты с реальным Redis в `test_matchmaking_concurrency.py`: постановка в очередь, немедленное сопоставление на одном уровне (`easy` не матчится с `hard`), отмена поиска `leave_queue`, отказ при повторной постановке или при нахождении в активном матче, отказ для `BLOCKED`/`ADMIN` и невалидного уровня, конкурентный тест (`asyncio.gather` из 20 одновременных игроков на одном уровне → ровно 10 непересекающихся пар, 0 дубликатов).
  - **Команда проверки:** `cd backend && pytest tests/integration/test_matchmaking_concurrency.py -q`
  - **Критерий готовности:** Атомарный подбор пары исключает race condition при конкурентных запросах; отмена поиска и изоляция очередей работают корректно.

- [x] **Шаг 4.2. `WebSocketConnectionManager` и endpoint `/ws?token=<JWT>` (heartbeat <= 5 с, события табл. 4)**
  - **Цель:** Реализовать полнодуплексный WS-шлюз `/ws?token=<JWT>`: аутентификация JWT и проверка статуса пользователя в PostgreSQL при подключении (`[ДОПУЩЕНИЕ №3]`: реконнект в уже активный матч разрешён даже при блокировке, новый `queue.join` для заблокированного запрещён), реестр активных соединений (защита от нескольких вкладок/переподключение), фоновый `ping/pong` с интервалом `2 с` для гарантированного обнаружения разрыва соединения `<= 5 с`, реализация `IMatchNotifier` с рассылкой через `asyncio.gather` и тайм-аутом на сокет (`[ДОПУЩЕНИЕ №15]`) и привязка событий `queue.join`, `queue.leave`, `turn.move` → `queue.joined`, `queue.left`, `match.started`, `turn.accepted`, `turn.state`, `player.disconnected`, `player.reconnected`, `match.finished`, `error` (`[ДОПУЩЕНИЕ №4]`).
  - **Файлы:** `backend/app/gateway/ws_manager.py`, `backend/app/gateway/routers/ws.py`, `backend/app/gateway/dependencies.py`, `backend/app/main.py`, `backend/tests/integration/test_ws_gateway.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-2`, `ФТ-3`, `ФТ-4`, `ФТ-5`, `UC-03`–`UC-09`, НФТ `5 с` (обнаружение разрыва), `architecture.pdf` 3.1.3, 3.2.3 (табл. 4), табл. 10 (`WebSocketConnectionManager (Heartbeat)`).
  - **Тесты:** Интеграционные тесты WS-шлюза в `test_ws_gateway.py`: отказ при невалидном/просроченном токене, успешный `ping/pong` heartbeat и фиксация разрыва соединения при молчании клиента за `<= 5 с`, корректная маршрутизация `queue.join` / `queue.leave` и `turn.move`, удаление из Redis-очереди при обрыве WS в ожидании (`СЦ-03` И3).
  - **Команда проверки:** `cd backend && pytest tests/integration/test_ws_gateway.py -q`
  - **Критерий готовности:** WS-канал поднимается через FastAPI и Nginx, heartbeat детектирует обрыв быстрее 5 с, при обрыве в очереди игрок удаляется из Redis-очереди (`СЦ-03` И3).

- [x] **Шаг 4.3. Персистентность старта/статуса матча (`СД-1`) и сквозные WS-интеграционные тесты (вкл. безопасность тумана войны)**
  - **Цель:** Подключить создание записи матча в PostgreSQL при старте (`SQLAlchemyMatchRepository.create_match`, `update_status`, `status='RUNNING'` `[ДОПУЩЕНИЕ №5]` — вне тика разрешения хода!) и покрыть полный жизненный цикл WS-матча интеграционными тестами.
  - **Файлы:** `backend/app/infrastructure/db/repositories.py` (методы `create_match`, `update_status` в `SQLAlchemyMatchRepository`), `backend/app/modules/game_engine/ports.py` / `manager.py` (вызов `on_match_started` / `on_match_status_changed`), `backend/tests/integration/test_ws_match_lifecycle.py`, `backend/tests/integration/test_fog_security_ws.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-2`–`ФТ-5`, `UC-03`–`UC-09`, `СД-1`, `СД-2`, `АД-1`–`АД-3`, `СЦ-03`–`СЦ-06`, НФТ `200 мс`, `5 с`, `15 с`, `30 с`, НФТ «Безопасность».
  - **Тесты:**
    - `test_ws_match_lifecycle.py`: два клиента логинятся → `queue.join` → `match.started` (в БД создана строка `RUNNING`) → серия ходов `turn.move` → `turn.accepted` → `turn.state` (< 200 мс от 2-го хода) → **порядок событий на победном ходу строго `turn.state`, затем `match.finished` (`[ДОПУЩЕНИЕ №9]`)** → пропуск по таймеру → обрыв одного WS (соперник получает `player.disconnected` через `<= 5 с`, матч в `PAUSED`) → реконнект (вернувшийся получает `player.reconnected` со своими `discovered_cells`, соперник — с обновлённым `turn_deadline_utc`) → таймаут реконнекта -> `match.finished`.
    - `test_fog_security_ws.py`: инспекция всех WS-сообщений с клиента — подтверждение отсутствия `seed`, полной матрицы лабиринта, координат соперника за пределами `vision_radius`, а также проверка 0 SQL-запросов во время выполнения `resolve_turn()` (подсчёт SQLAlchemy query events в ходе тика = 0!).
  - **Команда проверки:** `cd backend && pytest tests/integration/test_ws_match_lifecycle.py tests/integration/test_fog_security_ws.py -q`
  - **Критерий готовности:** Полная партия по WS проходит от входа до завершения; ни один WS-пакет не содержит `seed` или скрытую часть карты; число SQL-запросов при разрешении хода строго равно 0.

- [x] **Шаг 4.4. Каркас React 18 + TypeScript SPA, `Auth & API Client`, `AuthView` и `LobbyView` (`<= 2 действий до поиска`)**
  - **Цель:** Создать SPA на React 18 + TypeScript: HTTP-клиент (`fetch` + подстановка JWT + обработка ошибок), роутинг по ролям (`PLAYER`/`MODERATOR` → лобби со «Старт», `ADMIN` → заглушка `/admin` до шага 5.4), `AuthView` (очистка полей пароля при ошибке формата с сохранением логина по `СЦ-01` И1) и `LobbyView` (кнопка «Старт» + выбор уровня сложности `easy`/`medium`/`hard`, не более 2 действий до запуска поиска, экран ожидания с кнопкой «Отменить поиск»).
  - **Файлы:** `frontend/package.json`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/index.html`, `frontend/Dockerfile`, `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/types/contracts.ts`, `frontend/src/api/client.ts`, `frontend/src/state/authContext.tsx`, `frontend/src/components/Navbar.tsx`, `frontend/src/components/ProtectedRoute.tsx`, `frontend/src/views/AuthView.tsx`, `frontend/src/views/LobbyView.tsx`, `frontend/src/tests/AuthView.test.tsx`, `frontend/src/tests/LobbyView.test.tsx`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-1`, `ФТ-2`, `UC-01`–`UC-03`, `СЦ-01`–`СЦ-03`, НФТ «Удобство использования» (<= 2 действий до поиска) и «Совместимость» (от `1280×720`), `architecture.pdf` 3.1.2 (SPA: `Auth & API Client`, `UI Views`).
  - **Тесты:** Vitest + Testing Library: `AuthView.test.tsx` (валидация повтора пароля, сохранение логина и очистка паролей при ошибке, редирект по роли), `LobbyView.test.tsx` (клик «Старт» → клик уровня сложности сразу отправляет `queue.join` ровно за 2 клика; отображение статуса «ожидание соперника» и отмена `queue.leave`).
  - **Команда проверки:** `cd frontend && npm ci && npm run typecheck && npm test -- --run`
  - **Критерий готовности:** SPA собирается в статический бандл без ошибок TypeScript; поиск матча запускается ровно в 2 действия; тесты `AuthView` и `LobbyView` зелёные.

- [x] **Шаг 4.5. `WS Session Client`, `CanvasMazeRenderer` и экран матча `MatchView`**
  - **Цель:** Реализовать WS-клиент с переподключением и синхронизацией таймера по `turn_deadline_utc`, 2D-рендерер на HTML5 Canvas (память ранее открытых клеток, выделение текущей видимой зоны в радиусе `vision_radius`, стены, старт/выход, маркер игрока и маркер соперника при видимости) и экран `MatchView` (стрелки/WASD + кнопки, индикатор «ожидание хода соперника», отображение `vision_radius` без доп. действий, баннер паузы и отсчёт `30 с` по `reconnect_deadline_utc`, экран итога матча).
  - **Файлы:** `frontend/src/api/ws.ts`, `frontend/src/canvas/MazeRenderer.ts`, `frontend/src/canvas/CanvasMaze.tsx`, `frontend/src/views/MatchView.tsx`, `frontend/src/tests/CanvasMaze.test.tsx`, `frontend/src/tests/MatchView.test.tsx`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-3`–`ФТ-6`, `UC-04`–`UC-10`, `СЦ-03`–`СЦ-07`, НФТ «Удобство использования» (индикация `vision_radius` и ожидания соперника без доп. действий), «Совместимость» (`>= 1280×720`), `architecture.pdf` 3.1.2 (`WS Session Client`, `Canvas Maze Renderer`, `MatchView`).
  - **Тесты:** `CanvasMaze.test.tsx` (вызовы Canvas API для открытых/туманных клеток, стен и маркера соперника), `MatchView.test.tsx` (отправка `turn.move`, блокировка повторного хода в такте при статусе «ожидание соперника», отображение `vision_radius`, баннер паузы 30 с при `player.disconnected`, восстановление памяти при `player.reconnected`, экран итога при `match.finished`).
  - **Команда проверки:** `cd frontend && npm run typecheck && npm test -- --run && npm run build`
  - **Критерий готовности:** Полный визуальный игровой цикл работает через Nginx в браузерах на разрешении от `1280×720`, включая реконнект и восстановление тумана войны.

---

### Итерация 5. Rating & History, Moderation & Admin, нагрузочное тестирование в CI (`ФТ-6`–`ФТ-11`, `architecture.pdf` 3.3.5 (5))

> **Порядок требований:** сначала `ФТ-6` (финализация очков), `ФТ-7` (лидерборд), `ФТ-8` + `ФТ-9` (жалобы и модерация), `ФТ-10` (панель администратора), затем **`ФТ-11` (история партий) — последним функциональным шагом**, и финально нагрузочное тестирование 100+ матчей и прогон CI.

- [x] **Шаг 5.1. Транзакционная финализация матча и начисление очков (`ФТ-6`, `UC-10`, `СЦ-07`)**
  - **Цель:** Реализовать `SQLAlchemyMatchRepository.save_with_points` (единая ACID-транзакция: обновление строки `matches` в `FINISHED`, запись `outcome`, `winner_id`, `p1_points`, `p2_points`, `finished_at` + атомарное прибавление очков к `users.total_points`, защита от двойного начисления через проверку предыдущего статуса) и `RatingService.finalize_match` (+3/0 победа, +1/+1 ничья, +3/0 техпобеда, 0/0 прерван; `АД-4`; опциональный порт `ILeaderboardCache` с no-op по умолчанию до подключения Redis-кэша в шаге 5.2), подключив его как `IMatchLifecycleHandler` к `GameSessionManager`.
  - **Файлы:** `backend/app/modules/rating/dto.py`, `backend/app/modules/rating/ports.py`, `backend/app/modules/rating/service.py`, `backend/app/infrastructure/db/repositories.py` (`save_with_points` в `SQLAlchemyMatchRepository`, `add_points` в `SQLAlchemyUserRepository`), `backend/app/main.py`, `backend/tests/unit/test_rating_and_moderation_unit.py`, `backend/tests/integration/test_rating_leaderboard_api.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-6`, `UC-10`, `АД-4`, `ДС-1`, `СЦ-07` (вкл. И1 откат при сбое), `architecture.pdf` 3.2.1–3.2.2 (`RatingService`, `IMatchRepository`).
  - **Тесты:** Unit-тест правил начисления (+3/0, +1/+1, +3/0, 0/0); интеграционный тест с PostgreSQL: проверка атомарности (при имитации ошибки обновления очков транзакция откатывается и `matches` не переводится в `FINISHED`), идемпотентности (повторный вызов не начисляет очки дважды) и интеграции с окончанием WS-матча.
  - **Команда проверки:** `cd backend && pytest tests/unit/test_rating_and_moderation_unit.py -k rating && pytest tests/integration/test_rating_leaderboard_api.py -k finalize -q`
  - **Критерий готовности:** Итоги всех четырёх исходов сохраняются в PostgreSQL ровно один раз в одной транзакции.

- [x] **Шаг 5.2. Единый лидерборд с кэшированием и инвалидацией в Redis (`ФТ-7`, `UC-11`, `СЦ-08`)**
  - **Цель:** Реализовать `SQLAlchemyUserRepository.list_leaderboard` (сортировка `total_points DESC, username ASC`, только `status='ACTIVE'` и `role IN ('PLAYER', 'MODERATOR')` `[ДОПУЩЕНИЕ №7]`, вычисление точного места текущего игрока в едином рейтинге даже если он не на текущей странице), версионированное кэширование в `RedisCacheAndQueueAdapter` (`INCR leaderboard:version` `[ДОПУЩЕНИЕ №8]`), `GET /api/leaderboard?page=1` (`PLAYER`, `MODERATOR`) и экран `LeaderboardView` (с выделением строки текущего игрока и показом его места, `0` очков для новичков по `СЦ-08` А1).
  - **Файлы:** `backend/app/infrastructure/db/repositories.py`, `backend/app/infrastructure/redis/adapters.py`, `backend/app/modules/rating/service.py`, `backend/app/gateway/routers/leaderboard.py`, `frontend/src/views/LeaderboardView.tsx`, `frontend/src/App.tsx`, `frontend/src/tests/LeaderboardView.test.tsx`, `backend/tests/integration/test_rating_leaderboard_api.py`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-7`, `UC-11`, `СЦ-08`, `Д-09` (аналитика), `architecture.pdf` 3.1.3, 3.2.1, табл. 3.
  - **Тесты:** Интеграционные тесты `test_rating_leaderboard_api.py`: пагинация, порядок при равенстве очков по логину, исключение `BLOCKED` и `ADMIN` `[ДОПУЩЕНИЕ №7]`, запрет доступа `ADMIN` к `/api/leaderboard` (`403` по табл. 3), кэш-хит Redis и мгновенная инвалидация версии кэша после `finalize_match`; frontend-тест `LeaderboardView.test.tsx`.
  - **Команда проверки:** `cd backend && pytest tests/integration/test_rating_leaderboard_api.py -q && cd ../frontend && npm test -- --run src/tests/LeaderboardView.test.tsx`
  - **Критерий готовности:** Лидерборд показывает корректные места и обновляется сразу после окончания матча.

- [x] **Шаг 5.3. Подача жалоб и модерация (`ФТ-8`, `ФТ-9`, `UC-12`–`UC-14`, `СЦ-09`, `СЦ-10`)**
  - **Цель:** Реализовать `SQLAlchemyComplaintRepository` (`create`, атомарное `claim_atomic` через `UPDATE complaints SET status='IN_REVIEW', moderator_id=:mid WHERE id=:id AND status='SUBMITTED' RETURNING *`, `resolve`, `list_submitted`, `release_by_moderator`), `ComplaintService` (проверка участника завершённого матча, 1 жалоба на матч от игрока, обязательность причины, запрет модератору рассматривать свой матч `Д-14`/`Д-16`, при решении `BAN` — статус обвиняемого `BLOCKED`, инвалидация кэша лидерборда без прерывания активного матча `Д-15`/`Д-17`, сохранение решения если обвиняемый уже заблокирован по `СЦ-10` И4), роуты `/api/complaints` и `/api/moderation/complaints*`, модалку `ComplaintModal` (на экране итога матча) и экран `ModerationView`.
  - **Файлы:** `backend/app/modules/moderation/dto.py`, `backend/app/modules/moderation/complaint_service.py`, `backend/app/infrastructure/db/repositories.py` (`SQLAlchemyComplaintRepository`), `backend/app/gateway/routers/complaints.py`, `backend/app/gateway/routers/moderation.py`, `frontend/src/components/ComplaintModal.tsx`, `frontend/src/views/MatchView.tsx` (кнопка «Пожаловаться»), `frontend/src/views/ModerationView.tsx`, `backend/tests/integration/test_moderation_api.py`, `frontend/src/tests/ModerationAndAdmin.test.tsx`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-8`, `ФТ-9`, `UC-12`, `UC-13`, `UC-14`, `СД-3`, `ДС-2`, `ДС-3`, `СЦ-09`, `СЦ-10`, `architecture.pdf` табл. 2, табл. 3, табл. 8 (Race Condition при взятии жалобы).
  - **Тесты:** Интеграционные тесты `test_moderation_api.py`: подача жалобы участником завершённого матча, отказ на незавершённый/чужой матч, отказ при пустой причине, `409` при повторной жалобе от того же игрока; конкурентное взятие жалобы двумя модераторами (`asyncio.gather` → один получает `200`, второй `409`), отказ модератору-участнику матча (`403`), решение `REJECT` (статус пользователя не меняется), решение `BAN` (пользователь `BLOCKED`, кэш лидерборда сброшен, повторный пересмотр решённой жалобы запрещён `409`, уже заблокированный обвиняемый по `СЦ-10` И4 не падает); frontend-тесты `ModerationAndAdmin.test.tsx`.
  - **Команда проверки:** `cd backend && pytest tests/integration/test_moderation_api.py -q`
  - **Критерий готовности:** Атомарное взятие жалобы исключает двойное назначение; модератор не может взять жалобу по своей партии; бан вступает в силу для новых входов/поиска/лидерборда без срыва активного матча.

- [x] **Шаг 5.4. Панель администратора и аудит (`ФТ-10`, `UC-15`–`UC-19`, `СЦ-11`–`СЦ-13`)**
  - **Цель:** Реализовать `SQLAlchemyAuditRepository` (строго append-only), `AdminService` (`list_users` с поиском `q` без паролей/хешей, `set_block` с запретом самоблокировки и повторного перевода в то же состояние, `set_moderator` с разрешением только для активного `PLAYER` и возвратом `IN_REVIEW` жалоб снятого модератора в `SUBMITTED` по `UC-19`, `list_matches` с фильтром `status` **без позиций и ходов** по `UC-17`, `cancel_match` только для `FINISHED` с обязательной причиной, вычетом `p1_points`/`p2_points` из `users.total_points`, записью в `audit_logs` и инвалидацией кэша лидерборда), роуты `/api/admin/*` (только `ADMIN`) и полноценный экран `AdminView`.
  - **Файлы:** `backend/app/modules/moderation/admin_service.py`, `backend/app/infrastructure/db/repositories.py` (`SQLAlchemyAuditRepository`, `list_users`, `list_matches`, `cancel_and_revert_points`), `backend/app/gateway/routers/admin.py`, `frontend/src/views/AdminView.tsx`, `frontend/src/App.tsx`, `backend/tests/unit/test_admin_unit.py`, `backend/tests/integration/test_admin_api.py`, `frontend/src/tests/ModerationAndAdmin.test.tsx`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-10`, `UC-15`–`UC-19`, `ДС-1`–`ДС-3`, `СЦ-11`–`СЦ-13`, `architecture.pdf` 3.2.1–3.2.3, табл. 2, табл. 3.
  - **Тесты:** Интеграционные тесты `test_admin_api.py`: RBAC (игрок и модератор получают `403` на `/api/admin/*`), просмотр пользователей без `password_hash`, самоблокировка админа отклоняется (`400`/`403`), блокировка в том же статусе отклоняется (`409`), снятие модератора возвращает его `IN_REVIEW` жалобы в `SUBMITTED`, `GET /api/admin/matches?status=RUNNING` не возвращает `seed`, позиции и ходы, отмена `RUNNING` матча отклоняется (`409`), отмена без причины (`422`), отмена `FINISHED` матча вычитает `p1_points`/`p2_points`, пишет `AuditLog`, сбрасывает кэш лидерборда, повторная отмена `CANCELLED` матча отклоняется (`409`).
  - **Команда проверки:** `cd backend && pytest tests/unit/test_admin_unit.py tests/integration/test_admin_api.py -q && cd ../frontend && npm test -- --run src/tests/ModerationAndAdmin.test.tsx`
  - **Критерий готовности:** Все 5 административных UC работают, необратимые действия пишутся в `audit_logs`, админ не может вмешаться в активный матч.

- [x] **Шаг 5.5. История сыгранных партий (`ФТ-11`, `UC-20`, `СЦ-14` — делается последней в функционале v1)**
  - **Цель:** Реализовать желательное требование `ФТ-11` на базе полностью готовых модулей финализации (`5.1`), жалоб (`5.3`) и отмены результата (`5.4`): метод `SQLAlchemyMatchRepository.get_user_history` (только собственные завершённые/отменённые матчи `status IN ('FINISHED', 'CANCELLED')`, сортировка `finished_at DESC`), `RatingService.get_history`, роут `GET /api/matches/history` (`PLAYER`, `MODERATOR`) и экран `HistoryView` (таблица партий: дата, соперник, уровень, исход, начисленные очки, бейдж «Результат отменён» по `UC-18`/`UC-20`, кнопка «Пожаловаться» через `ComplaintModal` по `СЦ-14` А1 и сообщение при пустой истории по `СЦ-14` И1).
  - **Файлы:** `backend/app/infrastructure/db/repositories.py` (`get_user_history`), `backend/app/modules/rating/service.py` (`get_history`), `backend/app/gateway/routers/matches.py`, `frontend/src/views/HistoryView.tsx`, `frontend/src/App.tsx`, `backend/tests/integration/test_history_api.py`, `frontend/src/tests/HistoryView.test.tsx`.
  - **ФТ / UC / СЦ / Архитектура:** `ФТ-11`, `UC-20`, `СЦ-14`, `UC-12` (`СЦ-14` А1), `UC-18` (отметка отмены), `architecture.pdf` табл. 3, табл. 9.
  - **Тесты:** Интеграционные тесты `test_history_api.py`: возврат только своих `FINISHED`/`CANCELLED` матчей в порядке убывания `finished_at`, исключение чужих и активных (`RUNNING`/`PAUSED`) матчей, наличие пометки об отмене результата, пустой список для нового игрока; frontend-тест `HistoryView.test.tsx` (пустое состояние, отметка отмены, открытие `ComplaintModal`).
  - **Команда проверки:** `cd backend && pytest tests/integration/test_history_api.py -q && cd ../frontend && npm test -- --run src/tests/HistoryView.test.tsx`
  - **Критерий готовности:** Все требования `ФТ-1`–`ФТ-11` (`UC-01`–`UC-20`) реализованы и проверены.

- [x] **Шаг 5.6. Нагрузочное тестирование (`>= 100` матчей, `p95` и `max` `turn_resolution_seconds <= 0.2 с`) и финализация CI/CD**
  - **Цель:** Подтвердить НФТ масштабируемости и производительности автоматизированным нагрузочным тестом на `100` одновременных матчей (`200+` активных WS-клиентов в одном Uvicorn worker) с измерением `turn_resolution_seconds` (`p50`, `p95`, `max`), проверить соответствие всех НФТ и расширить `.github/workflows/ci.yml` полным прогоном (backend unit + integration + load + frontend typecheck/tests/build + docker compose smoke).
  - **Файлы:** `backend/tests/load/test_100_concurrent_matches.py`, `.github/workflows/ci.yml`.
  - **ФТ / UC / СЦ / Архитектура:** НФТ «Производительность» (`<= 200 мс`), «Масштабируемость» (`>= 100` одновременных матчей), «Ограничения реализации» (CI + мониторинг), `[ДОПУЩЕНИЕ №15]`, `architecture.pdf` 3.3.4 (табл. 8), 3.3.5 (5).
  - **Тесты:** Нагрузочный тест `test_100_concurrent_matches.py`: одновременный запуск `100` WS-матчей (`200` сокетов), выполнение серии одновременных ходов в каждом матче, проверка `p95 <= 0.2 с` и `max <= 0.2 с` по гистограмме `turn_resolution_seconds` (с выводом `p50`, `p95`, `max` в отчёт), проверка отсутствия потерь пакетов и 0 SQL/Redis на тике.
  - **Команда проверки:** `cd backend && pytest tests/unit tests/integration tests/load -q && cd ../frontend && npm run typecheck && npm test -- --run && npm run build`
  - **Критерий готовности:** Нагрузочный тест на 100+ одновременных матчей стабильно укладывается в `<= 200 мс` на тик; весь стек тестов backend + frontend и сборка Docker Compose проходят полностью; таблица в `docs/TRACE.md` готова к заполнению именами тестов.

---

## 4. Покрытие нефункциональных требований (`design.docx` разд. 7)

| Категория / НФТ (`design.docx` разд. 7) | Целевой критерий | Как обеспечивается в архитектуре | Шаги плана, которые проверяют НФТ |
| --- | --- | --- | --- |
| **Производительность (время разрешения хода)** | `<= 200 мс` от получения обоих ходов (или таймера) до завершения рассылки `turn.state` обоим клиентам (без сетевой задержки клиента) | Полностью in-memory расчёт (`TurnResolver`, `FogOfWarService` за `O(R²)`), рассылка вне `asyncio.Lock` через `asyncio.gather` с тайм-аутом, замер в `turn_resolution_seconds`, `Argon2id` в `asyncio.to_thread`, 0 SQL/Redis в тике | **Шаг 3.5** (замер `turn_resolution_seconds` + unit-бенчмарк), **Шаг 4.3** (WS-интеграционный тест + проверка 0 SQL), **Шаг 5.6** (100 матчей: `p50`, `p95 <= 0.2 с`, `max <= 0.2 с`) |
| **Производительность (таймер хода)** | Фиксирован `15 с`, не зависит от уровня сложности | `MatchConfig.turn_timeout_sec = 15`, отсчёт по `time.monotonic()` в `MatchTimerManager` | **Шаг 3.5** (unit-тест `MatchTimerManager` по всем уровням), **Шаг 4.3** (WS-тест истечения таймера и пропуска), **Шаг 4.5** (индикация по `turn_deadline_utc`) |
| **Надёжность (обнаружение разрыва связи)** | Уведомление соперника и пауза матча не позднее `5 с` | Heartbeat `ping/pong` в `WebSocketConnectionManager` с интервалом `2 с` и таймаутом `<= 3 с` | **Шаг 4.2** (конфигурация и тест heartbeat), **Шаг 4.3** (интеграционный тест разрыва WS с замером времени до `player.disconnected <= 5 с`) |
| **Надёжность (тайм-аут переподключения)** | `30 с` на каждого отключившегося игрока; пауза таймера хода, далее техпобеда или прерывание | Независимые `30 с` задачи в `MatchTimerManager`, сохранение `turn_remaining` при паузе и `discovered_cells` в `PlayerMatchState` | **Шаг 3.5** (unit-тесты реконнекта 1 и 2 игроков, `TECH_WIN` / `ABORTED`), **Шаг 4.3** (WS-тест реконнекта и восстановления карты) |
| **Масштабируемость** | `>= 100` одновременных матчей без деградации порога `<= 200 мс` | `asyncio` event loop в 1 worker Uvicorn (`200+` WS), `O(R²)` туман войны, отсутствие SQL-нагрузки в игровом цикле | **Шаг 5.6** (`test_100_concurrent_matches.py`: `100+` параллельных WS-матчей в CI с контролем `<= 200 мс`) |
| **Удобство использования (запуск поиска)** | Не более `2 действий` пользователя до поиска матча | `LobbyView`: (1) нажатие «Старт» → (2) клик по уровню сложности сразу шлёт `queue.join` | **Шаг 4.4** (`LobbyView.test.tsx`: проверка числа кликов `<= 2`) |
| **Удобство использования (индикация в матче)** | Текущий `vision_radius` и статус ожидания соперника видны на экране без доп. действий | Поля `vision_radius` и `waiting_for_opponent` / `turn.accepted` выводятся на `MatchView` автоматически | **Шаг 4.5** (`MatchView.test.tsx`) |
| **Безопасность** | Авторизация, RBAC (4 роли), серверный источник истины о карте (без передачи `seed` и скрытых клеток клиенту) | `AuthMiddleware`/`RBACGuard` (чтение пользователя по PK из PostgreSQL на каждый REST-запрос), строгие `MatchStateDTO` через `FogOfWarService` | **Шаг 2.4** (RBAC и отзыв заблокированного токена), **Шаг 3.2–3.3** (unit на отсутствие `seed`), **Шаг 4.3** (`test_fog_security_ws.py`), **Шаг 5.3–5.4** (RBAC модерации и админки) |
| **Совместимость** | Браузерный SPA без установки; последние 2 мажорные версии Chrome, Firefox, Edge при `>= 1280×720` | React 18 + TypeScript + стандартный HTML5 Canvas, адаптивная вёрстка от `1280×720` | **Шаг 4.4–4.5** (сборка SPA, проверка Canvas и вёрстки от `1280×720`) |
| **Ограничения реализации** | Контейнеры, автосборка и автотесты в CI, базовый мониторинг | `docker-compose.yml`, `.github/workflows/ci.yml`, Prometheus `/metrics` + `structlog` | **Шаг 1.1–1.2**, **Шаг 1.5**, **Шаг 5.6** |

---

## 5. Допущения (`[ДОПУЩЕНИЕ]`), выявленные расхождения и риски

### 5.1. Предложенные решения по пробелам и расхождениям для подтверждения

#### Известные пробелы из постановки (№ 1–8):

1. **`[ДОПУЩЕНИЕ №1]` Хранение активного матча (`СД-2` vs `architecture.pdf` 3.1.4 и табл. 7):**
   - **Решение по умолчанию:** Активный матч (матрица стен, позиции, `discovered_cells`, `pending_moves`, таймеры) хранится **исключительно в памяти** процесса backend (`GameSessionManager` / `MatchSession`, 1 worker Uvicorn). На шаге «сохранить позиции и открытые клетки» (`СД-2`) обновляется in-memory `PlayerMatchState`, без запросов к PostgreSQL или Redis.
   - **Основание:** НФТ `<= 200 мс` при `>= 100` матчах, ограничение задачи и прямой приоритет `architecture.pdf` для устройства кода и БД.

2. **`[ДОПУЩЕНИЕ №2]` Размеры лабиринта, `vision_radius` и `max_consecutive_skips` (`Д-02`, `Д-07`, `Д-11`) [ПОДТВЕРЖДЕНО С УТОЧНЕНИЯМИ]:**
   - Размеры и `vision_radius` задаются **только через `MatchConfig`** (и env).
   - **Модель сетки (`MazeGrid`):** размеры задаются в **клетках** (`W × H` проходимых клеток, где стены хранятся на рёбрах в `BitMatrix`), а не в блоках `(2n+1)`. Начальные ориентиры `12 × 12` / `16 × 16` / `20 × 20` уточнены замером скрипта `tools/maze_stats.py` в шаге `3.2а` и подтверждены как: `easy = 14 × 14`, `medium = 19 × 19`, `hard = 24 × 24`.
   - **Целевой ориентир по длине пути:** средний кратчайший путь `start_pos → exit_pos` ~`30` / `45` / `60` ходов (подтверждается и при необходимости балансируется через `tools/maze_stats.py` в шаге `3.2а`, чтобы партия длилась 3–10 минут).
   - `vision_radius = 2` (квадрат Чебышёва `max(|dx|, |dy|) <= 2`, окно `5 × 5` вокруг игрока; стены обзор не закрывают по `Д-07` аналитики; расчёт строго `O(R²)` без лучей и теней по табл. 8).
   - `max_consecutive_skips = 10` (если **оба** игрока подряд пропустили 10 ходов, т.е. 150 с полного бездействия, матч завершается с исходом `ABORTED` и `0 / 0` очков).

3. **`[ДОПУЩЕНИЕ №3]` Срок жизни JWT и проверка блокировки уже выданного токена [ПОДТВЕРЖДЕНО С УТОЧНЕНИЯМИ]:**
   - Access JWT (`HS256`), срок жизни `exp = 24 часа` (`1440 мин`, без refresh-токена в v1).
   - **Без Redis-кэша статуса:** на каждый защищённый REST-запрос `AuthMiddleware` (`get_current_user`) читает пользователя из PostgreSQL по PK (`users.id`) и проверяет актуальные `status == ACTIVE` и `role`. Заблокированный пользователь получает `403`.
   - На `/ws?token=<JWT>` статус проверяется в PostgreSQL при подключении: реконнект в **уже активный** матч (`user_id in GameSessionManager.user_to_match`) разрешён даже при блокировке (`Д-15`/`Д-17`), но любой новый `queue.join` для заблокированного запрещён (`USER_BLOCKED`).

4. **`[ДОПУЩЕНИЕ №4]` Недостающие события WS-контракта (табл. 4) и поля `MatchStateDTO`:**
   - **Решение по умолчанию:** К 8 событиям табл. 4 без изменения их имён добавляются события `Server -> Client`:
     - `queue.joined`: `{level}` — подтверждение постановки в очередь (`СЦ-03` А1);
     - `queue.left`: `{reason}` — подтверждение отмены поиска (`СЦ-03` А2);
     - `error`: `{code, message}` — унифицированная ошибка по WS (`ALREADY_IN_QUEUE`, `ALREADY_IN_MATCH`, `INVALID_LEVEL`, `USER_BLOCKED`, `MATCH_PAUSED`, `TURN_ALREADY_SUBMITTED`, `TURN_EXPIRED`, `NOT_IN_MATCH`, `INVALID_DIRECTION`, `FORBIDDEN_ROLE`).
   - Расширение `MatchStateDTO` (рис. 5: `match_id`, `position`, `opponent_pos`, `visible_cells`, `turn_deadline_utc`, `status`): добавить `maze_width`, `maze_height`, `vision_radius` (требуется НФТ отображения радиуса без доп. действий), `turn_number`, `waiting_for_opponent`, `discovered_cells: list[CellDTO] | None` (заполняется при `match.started` и `player.reconnected` для восстановления «памяти» карты по `UC-08`/`UC-09`).
   - Событие `player.reconnected` рассылается **обоим** игрокам матча (`АД-3`, `СЦ-06` шаг 7): вернувшемуся — с его `discovered_cells`, сопернику — с обновлённым `turn_deadline_utc` после возобновления таймера.

5. **`[ДОПУЩЕНИЕ №5]` Момент создания строки `matches` в БД (`СД-1` vs финал в `architecture.pdf`):**
   - **Решение по умолчанию:** Строка в `matches` создаётся в PostgreSQL **при старте матча** (`СД-1`) со статусом `RUNNING`, `p1_points=0`, `p2_points=0` (и обновляется на `PAUSED`/`RUNNING` при смене статуса вне тика хода), а в `RatingService.finalize_match` (`UC-10`) транзакционно обновляется на `FINISHED` вместе с очками `users.total_points`.
   - **Почему:** Позволяет честно реализовать `GET /api/admin/matches?status=RUNNING|PAUSED` (`UC-17`, табл. 2 и 3), соответствует `СД-1`, упрощает перевод зависших матчей в `ABORTED` при рестарте сервера и не нарушает правило «0 SQL при разрешении хода». *(Альтернатива: `INSERT` только в `finalize_match`, а для `UC-17` подмешивать активные матчи из `GameSessionManager` — вынесено на подтверждение).*

6. **`[ДОПУЩЕНИЕ №6]` Создание первого администратора:**
   - **Решение по умолчанию:** Идемпотентный seed-скрипт `python -m app.seed_admin`, запускаемый при старте контейнера backend после `alembic upgrade head`. Читает `ADMIN_USERNAME` и `ADMIN_PASSWORD` из переменных окружения, хеширует пароль через `Argon2id` и создаёт запись с `role='ADMIN'`, если администратор ещё не создан.

7. **`[ДОПУЩЕНИЕ №7]` Участие администратора в лидерборде (`UC-11`, `Д-14`):**
   - **Решение по умолчанию:** Администратор **не попадает** в лидерборд (выборка фильтруется `WHERE status = 'ACTIVE' AND role IN ('PLAYER', 'MODERATOR')`). Обоснование: по `Д-14` администратор не имеет игровых функций (и доступ к `GET /api/leaderboard` в табл. 3 есть только у `PLAYER` и `MODERATOR`), тогда как модератор наследует права игрока.

8. **`[ДОПУЩЕНИЕ №8]` Инвалидация Redis-кэша лидерборда:**
   - **Решение по умолчанию:** Для кэширования страниц лидерборда (`TTL = 60 с`) применяется **версионированный ключ** `leaderboard:v{version}:page:{page}` со счётчиком `leaderboard:version` в Redis. Операция `INCR leaderboard:version` выполняется за `O(1)` после коммита транзакции в: (а) `RatingService.finalize_match` (`UC-10`), (б) `AdminService.cancel_match` (`UC-18`), (в) бане по жалобе (`UC-14`) и (г) блокировке/разблокировке в `AdminService.set_block` (`UC-16`, т.к. заблокированные исключаются из лидерборда по `UC-11`).

#### Дополнительные расхождения между документами, найденные при проверке текста и диаграмм:

9. **`[ДОПУЩЕНИЕ №9]` Выигрышный ход: расхождение диаграммы `АД-2` с `СД-2` и `СЦ-04` (`analytics.pdf` с. 14, 17, 23):**
   - **Конфликт:** На диаграмме `АД-2` при достижении выхода управление уходит сразу в `АД-4` (`match.finished`), минуя рассылку состояния хода. В `СД-2` и `СЦ-04` (шаги 6–7 + А3) сначала рассылается обновлённое состояние (`turn.state`), а затем итог (`match.finished`). В табл. 4 `architecture.pdf` сообщение `match.finished` не содержит `MatchStateDTO`.
   - **Решение по умолчанию (требует подтверждения):** На победном ходу сначала рассылаем `turn.state` с финальной позицией на выходе и видимой зоной (как в `СД-2` / `СЦ-04`), затем сразу `match.finished`.

10. **`[ДОПУЩЕНИЕ №10]` Мелкие неполноты UML-диаграммы классов (`architecture.pdf` рис. 5 vs табл. 2 и `analytics.pdf`):**
    - На рис. 5 в `AdminService` не изображена ссылка `-comp_repo`, хотя `IComplaintRepository` на той же диаграмме содержит метод `release_by_moderator(mod_id)` (требуется для `UC-19`); в `ComplaintService` не показана ссылка на `IMatchRepository` (требуется для проверки участников матча по `UC-12`, `UC-13`); в таблице 2 у `matches` есть `p1_points, p2_points, finished_at`, а на рис. 5 указан `created_at`; в `DomainEnums` не перечислены значения `ComplaintDecision`.
    - **Решение по умолчанию:** Внедряем `IComplaintRepository` и порт сброса кэша в `AdminService`, `IMatchRepository` в `ComplaintService`; `Match` хранит `created_at`, `finished_at`, `p1_points`, `p2_points`; `ComplaintDecision = {BAN, REJECT}`.

11. **`[ДОПУЩЕНИЕ №11]` Prometheus + Grafana на C4-диаграммах vs 3.3.5 и фиксированный стек:**
    - На диаграммах C4 (рис. 1–3) внешняя система подписана «Prometheus + Grafana», в п. 3.3.5 указан только `Prometheus`, и в зафиксированном стеке Grafana отсутствует.
    - **Решение по умолчанию:** Поднимаем контейнер `Prometheus` в `docker-compose.yml` (шаг 1.2) для опроса `/metrics`, Grafana не добавляем.

12. **`[ДОПУЩЕНИЕ №12]` Восстановление сессии при обновлении страницы (`F5`) в SPA:**
    - В табл. 3 `POST /api/auth/login` выдаёт JWT, но нет эндпоинта получения профиля после перезагрузки вкладки.
    - **Решение по умолчанию:** `POST /api/auth/login` возвращает `{access_token, token_type, user: {id, username, role, status}}`, а для восстановления после F5 добавляем `GET /api/auth/me` (в рамках `Auth & User Module`).

13. **`[ДОПУЩЕНИЕ №13]` Расположение исходных документов в репозитории [ПОДТВЕРЖДЕНО]:**
    - Файлы `design.docx`, `analytics.pdf`, `architecture.pdf` находятся в корне проекта, а не в `/docs`. Они сохранены на месте без перемещения; файл трассировки создан в `/docs/TRACE.md`.

14. **`[ДОПУЩЕНИЕ №14]` Несколько независимых маршрутов в лабиринте (уточнение к `Д-08` из `analytics.pdf` и `ensure_connectivity` из `architecture.pdf`) [ОБЯЗАТЕЛЬНОЕ ТРЕБОВАНИЕ]:**
    - В лабиринте один выход (`exit_pos`) и **не менее двух рёберно-непересекающихся маршрутов** от общего `start_pos` к нему (маршруты могут проходить через одни и те же клетки, но не делят ни одного прохода между клетками).
    - Алгоритм `MazeGenerator`: сначала строится связный остовный лабиринт, затем добавляются дополнительные проходы (`loop_factor = 0.10` от числа клеток в `MatchConfig`), далее `ensure_multiple_routes()` поочерёдно убирает по одному ребру кратчайшего пути и проверяет достижимость выхода через BFS; при обнаружении моста добавляет обходные проходы вдоль пути в пределах лимита попыток (с детерминированным запасным вариантом).
    - Результат полностью детерминирован по `seed`; `exit_pos` размещается далеко от `start_pos` (противоположный угол / не ближе заданной доли диагонали).
    - Тестирование: >= 200 разных `seed` на каждый уровень (100% связность и 2+ маршрута, детерминизм) + скрипт `tools/maze_stats.py` (шаги `3.2`, `3.2а`).

15. **`[ДОПУЩЕНИЕ №15]` Измерение и гарантия НФТ `<= 200 мс` [ОБЯЗАТЕЛЬНОЕ ТРЕБОВАНИЕ]:**
    - В `MatchSession` замеряется `time.monotonic()` от приёма второго хода (или срабатывания таймера хода) до завершения рассылки `turn.state` обоим игрокам и пишется в Prometheus-гистограмму `turn_resolution_seconds`.
    - Рассылка выполняется **вне `asyncio.Lock` матча** через `asyncio.gather` с тайм-аутом на каждый сокет.
    - Внутри тика нет обращений к PostgreSQL и Redis; запись финала в БД (`finalize_match`) идёт **после** отправки `turn.state` и не входит в замер `turn_resolution_seconds`.
    - Хеширование/проверка `Argon2id` вызываются через `asyncio.to_thread`, чтобы не блокировать event loop. Генерация лабиринта ограничена по числу попыток.
    - Нагрузочный тест (`Шаг 5.6`): `100` одновременных матчей; `p95` и `max` метрики `turn_resolution_seconds` строго `<= 0.2 с`, в отчёт выводятся `p50`, `p95`, `max`.

16. **`[ДОПУЩЕНИЕ №16]` Локальное хранение файлов с требованиями курсовой:**
    - Файлы с требованиями курсовой хранятся локально в `_course_requirements/` и не публикуются в git.

17. **`[ДОПУЩЕНИЕ №17]` Выравнивание времени проверки при входе и доменные ошибки аутентификации (`СЦ-02`):**
    - При несуществующем логине `AuthService.login` выполняет одну проверку `verify_password` против лениво сгенерированного фиктивного хеша Argon2id (с текущими параметрами, без хардкода в коде), чтобы не раскрывать существование учётной записи по времени ответа.
    - Неверный пароль (включая у `BLOCKED`) и несуществующий логин возвращают единый `AuthenticationError("Неверный логин или пароль")`; `AccountBlockedError` (для последующего `403`) выбрасывается строго после успешной проверки пароля.

18. **`[ДОПУЩЕНИЕ №18]` Изоляция секретов в DTO и логах `AuthService`:**
    - Поля `password`, `password_confirm` (`RegisterDTO`, `LoginDTO`) и `access_token` (`AuthResultDTO`) скрыты из `repr`/`str` через `Field(repr=False)`, лишние поля запроса (включая `role`/`status`) игнорируются (`extra="ignore"`), а `AuthService` логирует только `user_id` и результат.

19. **`[ДОПУЩЕНИЕ №19]` Поведение `seed_admin` при наличии другого `ADMIN` и строгие env-переменные:**
    - `ADMIN_USERNAME` и `ADMIN_PASSWORD` не имеют значений по умолчанию в коде и обязательны при запуске `python -m app.seed_admin`.
    - Если в БД уже есть другой `ADMIN` с другим логином, `seed_admin` создаёт ещё одного `ADMIN` только при явном незанятом `ADMIN_USERNAME`, не удаляя и не изменяя существующих администраторов. Если указанный `ADMIN_USERNAME` уже занят пользователем с ролью `!= ADMIN`, скрипт завершается ошибкой и не повышает роль.

20. **`[ДОПУЩЕНИЕ №20]` Формат ответа `POST /api/auth/register` и единый формат ошибок REST:**
    - `POST /api/auth/register` возвращает `201 Created` с `UserDTO` (`{id, username, role, status}`) без выдачи JWT, так как по `UC-01` после регистрации пользователь переходит ко входу (`UC-02`).
    - Все ошибки REST API (включая `422` Pydantic) приводятся к единому формату `{"error": {"code": ..., "message": ...}}` без поля `input`, стек-трейсов и деталей БД.

21. **`[ДОПУЩЕНИЕ №21]` Формат `CellDTO` и пометка выхода в тумане войны (Шаг 3.1):**
    - `CellDTO` содержит координаты `x, y`, четыре булевых признака стен (`wall_up`, `wall_down`, `wall_left`, `wall_right` — без поля `walls`) и флаг `is_exit: bool = False`.
    - Отдельное поле `exit_position` в `MatchStateDTO` отсутствует: игрок узнаёт о выходе только когда клетка с `is_exit=True` попадает в его `visible_cells` или `discovered_cells`.

22. **`[ДОПУЩЕНИЕ №22]` Переопределение размеров лабиринта в `Settings` и строгие контракты `MatchStateDTO` / `MoveCommandDTO` / `TurnResult` (Шаг 3.1):**
    - `Settings` поддерживает `match_easy_size=14`, `match_medium_size=19`, `match_hard_size=24` и `float`-таймауты (`match_turn_timeout_sec=15.0`, `match_reconnect_timeout_sec=30.0`) для ускоренных тестовых конфигураций; `MatchConfig.from_settings()` формирует `sizes_by_level` без хардкода в других модулях.
    - `MoveCommandDTO` в движке принимает только `direction: Direction` (`extra="forbid"`; пропуск отдельной командой не передаётся и фиксируется только по истечении таймера); WS-шлюз на шаге 4.2 принимает `{match_id, direction}` по табл. 4 и проверяет совпадение `match_id` с активным матчем игрока (иначе `error` с кодом `NOT_IN_MATCH`).
    - `MatchStateDTO` использует имена полей `position` и `opponent_pos` по рис. 5 `architecture.pdf`; `turn_deadline_utc` требует timezone-aware `datetime` и нормализуется к `UTC`; `TurnResult` является внутренним неизменяемым объектом движка и наружу не передаётся.

23. **`[ДОПУЩЕНИЕ №23]` Персональный исход `PlayerOutcome` и выравнивание `IMatchNotifier` по табл. 4 (Шаг 3.1):**
    - В `game_engine` введён `PlayerOutcome` (`WIN`, `LOSS`, `DRAW`, `TECH_WIN`, `TECH_LOSS`, `ABORTED`) и чистая функция `to_player_outcome(outcome, player_id, winner_id)` для преобразования доменного `MatchOutcome` в исход с точки зрения конкретного получателя.
    - `IMatchNotifier.send_match_finished(user_id, match_id, outcome, points_delta)` передаёт каждому игроку его персональные `outcome: PlayerOutcome` и `points_delta: int` без `winner_id` (согласно табл. 4; `winner_id` остаётся только в `IMatchLifecycleHandler.on_match_finished`).
    - `send_turn_accepted(user_id, match_id)` и `send_player_disconnected(user_id, match_id, reconnect_deadline_utc)` приведены к полям табл. 4 (детали зафиксированы в `docs/WS_CONTRACT.md`).

24. **`[ДОПУЩЕНИЕ №24]` Координатная сетка `MazeGrid`, выбор `start_pos`/`exit_pos` и доля диагонали (Шаг 3.2):**
    - Система координат сетки `W × H`: `x ∈ [0, W-1]` слева направо (`LEFT` = `x-1`, `RIGHT` = `x+1`), `y ∈ [0, H-1]` сверху вниз (`UP` = `y-1`, `DOWN` = `y+1`); внешние границы непроходимы.
    - Минимальный допустимый размер сетки в `MazeGenerator` и `MazeGrid` — `2 × 2` (в сетках `1 × N` и `N × 1` каждый проход является мостом, поэтому два рёберно-непересекающихся маршрута невозможны).
    - `start_pos` выбирается детерминированно по `rng` из четырёх углов сетки; остовный лабиринт строится итеративным рандомизированным DFS (без рекурсии), затем открывается `round(loop_factor * W * H)` случайных закрытых внутренних стен.
    - Порог удалённости выхода задан константой модуля `MIN_EXIT_MANHATTAN_RATIO = 0.75`: `exit_pos` выбирается детерминированно по `rng` среди клеток с максимальным расстоянием по BFS среди всех клеток с манхэттенским расстоянием `>= ceil(0.75 * ((W - 1) + (H - 1)))` от `start_pos` (уточнено в шаге 3.2а вместо топ-3 для уменьшения разброса без изменения допущений №2 и №14).

25. **`[ДОПУЩЕНИЕ №25]` Точная проверка 2+ маршрутов, лимит попыток ремонта и запасной вариант в `ensure_multiple_routes()` (Шаг 3.2):**
    - Наличие двух рёберно-непересекающихся маршрутов `start_pos → exit_pos` проверяется точно через максимальный поток единичной ёмкости на неориентированных рёбрах (два прохода BFS Эдмондса-Карпа с начальной пропускной способностью `1` в обе стороны и остаточной `2` в обратном направлении).
    - Если поток `< 2`, из второго BFS извлекается разрез `(R, V \ R)` с единственным мостом и открывается ближайшая к мосту закрытая стена между `R` и `V \ R` (что строго увеличивает пропускную способность разреза и замыкает локальный цикл вокруг моста).
    - Лимит попыток ремонта равен `W * H * MAX_ROUTE_REPAIR_ATTEMPTS_MULTIPLIER` (`W * H` попыток для стандартных уровней: `144` / `256` / `400`). При исчерпании лимита (или на несвязном входе) применяется детерминированный запасной вариант: прокладываются два гарантированно рёберно-непересекающихся ортогональных маршрута (два различных L-образных пути по разным сторонам прямоугольника `[start_pos, exit_pos]`, либо прямой путь и параллельный обход при совпадении `x` или `y`).

26. **`[ДОПУЩЕНИЕ №26]` Наблюдаемость запасного варианта `MazeGenerator.last_used_fallback` и подтверждённые размеры `14×14 / 19×19 / 24×24` (Шаг 3.2а):**
    - Для учёта срабатываний детерминированного запасного варианта в `tools/maze_stats.py` без изменения сигнатуры `MazeGenerator.generate(...) -> MazeGrid` на экземпляре `MazeGenerator` выставляется флаг `last_used_fallback: bool`.
    - По итогам замеров `tools/maze_stats.py` (200 `seed`, `loop_factor = 0.10`) размеры по умолчанию в `MatchConfig`, `Settings` и `.env.example` обновлены и подтверждены пользователем: `easy = 14×14` (средний путь `30.93`), `medium = 19×19` (`45.05`), `hard = 24×24` (`58.31`), что укладывается в целевые ориентиры `~30 / 45 / 60` (`27–33 / 40–50 / 54–66`) при `100%` 2+ маршрутов и `0%` запасного варианта.

27. **`[ДОПУЩЕНИЕ №27]` Параметризация метаданных `MatchMeta` и разделение `reveal()` / `build_state()` в `FogOfWarService` (Шаг 3.3):**
    - Для передачи `match_id`, `turn_number`, `turn_deadline_utc`, `status` и `waiting_for_opponent` без связывания `FogOfWarService` с `MatchSession` введён неизменяемый объект `MatchMeta`.
    - `reveal(player_state, maze)` и `build_state(..., include_discovered=False)` выполняются за `O(R²)` (с детерминированным порядком клеток по `(y, x)`); `discovered_cells` формируется только при `include_discovered=True` (`match.started` и `player.reconnected` по `[ДОПУЩЕНИЕ №4]`).

28. **`[ДОПУЩЕНИЕ №28]` Точные правила `TurnResolver`, счётчики пропусков и приоритет исходов (Шаг 3.4):**
    - `TurnResolver.apply_moves(maze, p1_state, p2_state, moves, skip_counters, *, turn_number=1, config=None) -> TurnResult` не мутирует входные `PlayerMatchState` и словари; `skip_counters` принимается как неизменяемый `SkipCounters` или `Mapping[UUID, int]` (отсутствующие ключи в `moves` трактуются как пропуск, в `skip_counters` — как `0`).
    - Каждый пропуск увеличивает счётчик пропусков подряд игрока (`p1_consecutive_skips` / `p2_consecutive_skips`) на `1`; любой реальный ход (`Direction`, включая упор в стену или границу по `Д-03`) сбрасывает счётчик этого игрока в `0`.
    - `both_consecutive_skips = min(p1_consecutive_skips, p2_consecutive_skips)` — число тактов подряд, когда оба игрока пропускали ход одновременно. Исход `ABORTED` (`winner_id=None`, `0/0` очков) наступает при `p1_consecutive_skips >= max_consecutive_skips and p2_consecutive_skips >= max_consecutive_skips`; реальный ход хотя бы одного игрока сбрасывает `both_consecutive_skips` в `0` и предотвращает `ABORTED`.
    - Приоритет исходов: достижение выхода (`DRAW` при одновременном достижении по `Д-06`, иначе `WIN` первому достигшему) проверяется строго раньше `ABORTED`; при совпадении условий в одном такте победа/ничья имеет приоритет над `ABORTED`.

29. **`[ДОПУЩЕНИЕ №29]` Возврат `Mapping[UUID, int]` из `IMatchLifecycleHandler.on_match_finished` (Шаг 3.5):**
    - Порт `IMatchLifecycleHandler.on_match_finished(match_id, outcome, winner_id)` обновлён с `None` на `Mapping[UUID, int]`, чтобы внешний обработчик (`RatingService`) возвращал начисленные дельты очков по `user_id` для передачи в клиентское событие `match.finished`, не внося логику подсчёта рейтинга в `game_engine`.

30. **`[ДОПУЩЕНИЕ №30]` Таймеры, коды ошибок движка, сбой финализации и правило 30 с переподключения (Шаг 3.5):**
    - Измерение `turn_resolution_seconds` выполняется через внедряемый колбэк `turn_duration_observer: Callable[[float], None]` (по умолчанию лениво обращается к `TURN_RESOLUTION_SECONDS.observe` из `app/core/metrics.py`, чтобы `game_engine` не импортировал `fastapi`).
    - Ошибки `MatchSession` / `GameSessionManager` оформлены как `GameEngineError(DomainError)` с кодами из `[ДОПУЩЕНИЕ №4]` (`MATCH_PAUSED`, `TURN_ALREADY_SUBMITTED`, `TURN_EXPIRED`, `NOT_IN_MATCH`, `ALREADY_IN_MATCH`, `INVALID_DIRECTION`); ход в завершённый матч возвращает `NOT_IN_MATCH` (по `СЦ-04` И3), повторные внутренние события после `FINISHED` игнорируются идемпотентно.
    - При исключении в `IMatchLifecycleHandler.on_match_finished` (ситуация `СЦ-07` И1 на уровне движка) ошибка логируется без секретов, а `match.finished` всё равно доставляется обоим игрокам с `points_delta=0` (best-effort через `asyncio.gather` с тайм-аутом сокета); сбой или тайм-аут отправки одному игроку не прерывает матч и не блокирует второго.
    - При истечении 30-секундного таймера переподключения `on_reconnect_timeout(user_id)`: если второй игрок подключён — матч завершается как `TECH_WIN` оставшемуся (`СЦ-06` И1); если оба игрока отключены — `ABORTED` с `0/0` (`СЦ-06` А1, И2).

31. **`[ДОПУЩЕНИЕ №31]` Структура ключей Redis, Lua-скрипты и TTL индекса очереди (Шаг 4.1):**
    - Очереди по уровням хранятся в Redis List (`{redis_key_prefix}:mm:queue:{level}`, `RPUSH`/`LPOP` для строгого FIFO), а индекс принадлежности игрока очереди — в строковом ключе `{redis_key_prefix}:mm:player:{user_id}` со значением уровня и TTL `redis_queue_index_ttl_sec = 3600` с (1 час по умолчанию в `Settings`).
    - **Обоснование TTL = 3600 с:** по `Д-10` жёсткого таймаута ожидания в очереди нет; 1 час с большим запасом перекрывает обычное ожидание соперника в живом WS-сеансе (секунды/минуты, а при обрыве связи heartbeat удаляет игрока через `remove`), но гарантирует автоматическую очистку «зомби»-индексов при аварийном падении процесса; Lua-скрипт подбора дополнительно отфильтровывает из списка кандидатов с истёкшим индексом.
    - Постановка в очередь, проверка повторного входа/самоматча, извлечение ожидающего и обновление индекса выполняются одним атомарным Lua-скриптом (`EVALSHA` через `register_script`), а отмена/удаление (`leave`/`remove`) и возврат ожидавшего при сбое старта (`restore_to_front`) — отдельными атомарными Lua-скриптами.
    - Интеграционные тесты изолированы через отдельную Redis-БД из настроек (`redis_test_db = 1`, отличная от рабочей БД `0`) и уникальный `key_prefix` на каждый тест с удалением только ключей своего префикса (без `FLUSHALL`).

32. **`[ДОПУЩЕНИЕ №32]` Порты `IActiveMatchChecker` / `IMatchStarter`, DTO событий и сбой старта матча в `MatchmakingService` (Шаг 4.1):**
    - Проверка активного матча и старт матча инвертированы через порты `IActiveMatchChecker.is_in_match(user_id) -> bool` (совпадает с `GameSessionManager.is_in_match` из шага 3.5) и `IMatchStarter.start_match(player1_id, player2_id, level)` без импорта `game_engine` или `redis` в `modules/matchmaking`.
    - **Сбой `IMatchStarter.start_match`:** ожидавший первым игрок `p1` (если он не попал в активный матч) атомарно возвращается в начало очереди через `IQueueAdapter.restore_to_front(p1, level)`, а инициатору `p2` возвращается доменная ошибка `MatchmakingError(code="MATCH_START_FAILED", ...)`; так ни один из игроков не теряется молча и в одной очереди не остаются двое неспаренных игроков.
    - `MatchmakingService` не выполняет рассылку по WS: `join_queue` возвращает `JoinQueueResultDTO` (событие `queue.joined` при постановке, либо статус `paired` при старте матча), а `leave_queue` возвращает `LeaveQueueResultDTO` с `queue.left` при фактическом удалении и идемпотентно `removed=False` при повторном вызове.

33. **`[ДОПУЩЕНИЕ №33]` WS-протокол: `ping`/`pong`, коды `INVALID_MESSAGE`, `MATCH_START_FAILED`, `RATE_LIMITED`, аутентификация и защита логов (Шаг 4.2):**
    - В дополнение к событиям табл. 4 и допущения №4 добавлены служебные сообщения heartbeat `ping` (`Server -> Client`, `{}`) и `pong` (`Client -> Server`, `{}`), зафиксированные в `docs/WS_CONTRACT.md`. Любое валидное входящее сообщение также обновляет время последней активности сокета.
    - Ограничение размера входящего WS-сообщения задано в `Settings.ws_max_message_bytes = 1024` (1 КБ), лимит частоты — `ws_rate_limit_max_messages = 20` сообщений за `ws_rate_limit_window_sec = 1.0` с. Невалидный JSON, бинарные фреймы, превышение размера, неизвестный `type` и невалидная схема payload возвращают `error` с кодом `INVALID_MESSAGE` без закрытия соединения; при превышении лимита частоты отправляется `RATE_LIMITED` и соединение закрывается с кодом `1008`.
    - При отклонении подключения `/ws?token=...` (отсутствующий/невалидный/просроченный JWT, несуществующий пользователь, `BLOCKED` без активного матча) сервер принимает handshake и немедленно закрывает сокет с кодом `1008` (без регистрации в `WebSocketConnectionManager` и без изменения `ws_connections_total`), чтобы клиент и тесты получали точный код закрытия.
    - Строка `?token=...` не попадает в логи: `RedactTokenFilter` в `app/core/logging.py` отбрасывает access-записи `uvicorn.access` для `/ws` и маскирует `token=` в любых прочих логах, а в `infra/nginx/nginx.conf` для `location /ws` включён `access_log off`.

34. **`[ДОПУЩЕНИЕ №34]` Реестр сокетов, heartbeat `2 с / 2 с` и проверка подключения перед стартом матча (Шаг 4.2):**
    - `WebSocketConnectionManager` хранит одно активное соединение на `user_id` с уникальным `connection_id`: при открытии новой вкладки старый сокет закрывается с кодом `4000` (`"replaced"`), а `unregister` сверяет `connection_id`, поэтому закрытие заменённого сокета не вызывает `handle_disconnect` и не сбрасывает очередь/матч.
    - Настройки heartbeat вынесены в `Settings`: `ws_heartbeat_interval_sec = 2.0`, `ws_heartbeat_timeout_sec = 2.0`, `ws_send_timeout_sec = 2.0` (худший случай обнаружения «немого» обрыва `<= 4.0 с <= 5 с`). При переподключении игрока, у которого матч в `RUNNING` (например, замена вкладки или прямое создание матча через менеджер), отправляется `player.reconnected` со снимком состояния без сброса таймера хода, а при `PAUSED` вызывается `GameSessionManager.handle_reconnect`.
    - `MatchStarterAdapter` перед вызовом `GameSessionManager.create_match` проверяет `ws_manager.is_connected` для обоих игроков пары; при отключении одного из них выбрасывается `PairPlayersUnavailableError` (в `MatchmakingService`): отключившийся игрок не возвращается в очередь (без «зомби»), а подключённый инициатор продолжает поиск/остаётся в очереди. На шаге 4.2 `IMatchLifecycleHandler` представлен временной заглушкой `NoopMatchLifecycleHandler` (0/0 очков, персистентность в БД — шаг 4.3, начисление очков — шаг 5.1).

35. **`[ДОПУЩЕНИЕ №35]` Персистентность старта/статуса матча и очистка зависших матчей при старте (Шаг 4.3):**
    - В `SQLAlchemyMatchRepository` реализованы `create_match` (записывает `id`, `player1_id`, `player2_id`, `level`, `status='RUNNING'`, `seed`, `p1_points=0`, `p2_points=0` по табл. 2 `architecture.pdf` и `СД-1`, причём `seed` остаётся строго серверным и никогда не передаётся в WS/API), `update_status` (`RUNNING <-> PAUSED` только для ещё активных записей) и `abort_unfinished_matches`.
    - `DatabaseMatchLifecycleHandler` открывает отдельную короткую сессию БД в `on_match_started` и `on_match_status_changed` (строго вне `asyncio.Lock` и вне тика `resolve_turn`), а ошибки БД логируются без секретов и не срывают активный матч в памяти.
    - При старте приложения (`lifespan`) вызывается `abort_unfinished_matches()`: все строки `matches` в статусах `RUNNING`/`PAUSED` от предыдущего процесса переводятся в `status='FINISHED'`, `outcome='ABORTED'`, `winner_id=NULL`, `p1_points=0`, `p2_points=0`, `finished_at=now()`.
    - Метод `DatabaseMatchLifecycleHandler.on_match_finished` остаётся временной заглушкой `0/0` до шага 5.1: в шаге 5.1 она будет заменена на `RatingService.finalize_match`, который должен обновлять уже созданную при старте строку `matches` (переход из `RUNNING`/`PAUSED` в `FINISHED` с `outcome`, `winner_id`, `p1_points`, `p2_points`, `finished_at` и начислением очков в одной ACID-транзакции).

36. **`[ДОПУЩЕНИЕ №36]` Хранение JWT в `sessionStorage` и обработка `401` в `ApiClient` (Шаг 4.4):**
    - Для сохранения сессии при обновлении страницы (`F5` через `GET /api/auth/me` по `[ДОПУЩЕНИЕ №12]`) и одновременной изоляции в пределах вкладки браузера `access_token` хранится в `sessionStorage` (с резервным хранением в памяти JS при недоступности `sessionStorage`). Токен и пароль не выводятся в `console` и логи.
    - При получении `401` на защищённый запрос `ApiClient` очищает токен и инициирует выход в `authContext`; для публичных `POST /api/auth/login` и `POST /api/auth/register` (`skipAuth: true`) ошибка `401` пробрасывается как `ApiError` с дословным сообщением сервера.

37. **`[ДОПУЩЕНИЕ №37]` Разрез WS-клиента между шагами 4.4 и 4.5 (`queueWs.ts` vs `ws.ts`) и фиксация дизайн-системы (Шаг 4.4):**
    - В шаге 4.4 реализован тонкий типизированный клиент очереди `QueueWsClient` (`frontend/src/api/queueWs.ts`), поддерживающий `/ws?token=<JWT>`, обязательный `ping`/`pong` heartbeat по `docs/WS_CONTRACT.md`, буферизацию отправки до открытия сокета и события `queue.join`, `queue.leave`, `queue.joined`, `queue.left`, `error`, `match.started` (переход на заглушку `MatchStubView`). В шаге 4.5 `WS Session Client` (`frontend/src/api/ws.ts`) расширит эту схему игровыми командами и событиями (`turn.move`, `turn.accepted`, `turn.state`, `player.disconnected`, `player.reconnected`, `match.finished`, реконнект и синхронизация таймера по `turn_deadline_utc`) и подключит `MatchView` + `CanvasMazeRenderer`.
    - Дизайн-система («старая киноплёнка, уголь и сырой камень», палитра CSS-переменных, локальные шрифты `IBM Plex Sans` и `PT Mono`, PNG-тайл зерна с `--grain-opacity`/`--scratch-opacity`, правила Canvas) зафиксирована в `frontend/DESIGN.md`; игровые константы (`15 с`, `30 с`, `vision_radius = 2`, размеры `14/19/24`) и правила валидации вынесены в `frontend/src/constants/game.ts`.

38. **`[ДОПУЩЕНИЕ №38]` Единый `WsSessionProvider`, разрез `ws.ts`/`queueWs.ts` и ограничения авто-реконнекта (Шаг 4.5):**
    - Одно WebSocket-соединение `/ws?token=<JWT>` на всё авторизованное приложение (для `PLAYER` и `MODERATOR`) создаётся и удерживается в `WsSessionProvider` (`frontend/src/state/wsSessionContext.tsx`): лобби и матч разделяют один сокет, состояние `MatchStateDTO` из `match.started` не теряется при переходе `/lobby` → `/match/:id`, а событие `player.reconnected` (после F5 или повторного открытия вкладки) автоматически восстанавливает память карты и переводит игрока в `/match/:id`.
    - Полноценный `WsSessionClient` реализован в `frontend/src/api/ws.ts`; `frontend/src/api/queueWs.ts` оставлен как тонкий типизированный реэкспорт `IQueueWsClient`/`QueueWsClient` поверх `WsSessionClient` для обратной совместимости с тестами шага 4.4.
    - Автоматический реконнект использует экспоненциальную задержку `500 мс` → `5000 мс` с ограничением `6` попыток (`WS_RECONNECT_CONFIG`); при закрытии сервером кодами `4000` (заменён другой вкладкой) и `1008` (отказ авторизации/политики) переподключения не запускаются, а отображается статус и кнопка «Подключиться снова».

39. **`[ДОПУЩЕНИЕ №39]` Клиентская индикация таймеров и сдвиг часов клиента (Шаг 4.5):**
    - Отсчёт таймера хода по `turn_deadline_utc` (`0..15 с`) и таймера переподключения по `reconnect_deadline_utc` (`0..30 с`) вычисляется на клиенте относительно `Date.now()` и обновляется по интервалу `250 мс` (на паузе таймер хода замирает). Возможный сдвиг часов браузера относительно серверного UTC не влияет на исход и правила матча, так как серверный `MatchTimerManager` (`time.monotonic()`) остаётся единственным источником истины.

40. **`[ДОПУЩЕНИЕ №40]` Мок Canvas API в тестах `jsdom`, канонический хеш стен и подмножества шрифтов (Шаг 4.5):**
    - В Vitest (`jsdom`) отсутствует нативный `CanvasRenderingContext2D`; без установки нативных пакетов (`node-canvas`) в `setup.ts` и `CanvasMaze.test.tsx` используется детерминированный mock-контекст и mock `offscreenCanvas`.
    - Смещение промежуточных вершин «живых» стен (`<= 1.5 px`) вычисляется по каноническому ребру сетки `(orientation, ex, ey)` (`canonicalEdge`), чтобы смежные клетки рисовали общую стену одинаково без расхождения; локальные `@fontsource`-импорты ограничены подмножествами `cyrillic` и `latin` (`8` начертаний вместо `22`).

41. **`[ДОПУЩЕНИЕ №41]` Блокирующая идемпотентность `save_with_points`, порядок блокировок и колбэк коммита в `RatingService` (Шаг 5.1):**
    - Для гарантии ACID-атомарности и защиты от двойного начисления при конкурентных вызовах `SQLAlchemyMatchRepository.save_with_points` выполняет `SELECT ... FOR UPDATE` (с `populate_existing=True`), проверяет статус (`RUNNING`/`PAUSED` → `FINISHED`, при `FINISHED`/`CANCELLED` возвращает текущую запись без изменения `users.total_points`) и обновляет `users.total_points` через `SQLAlchemyUserRepository.add_points` в детерминированном порядке `user_id` (для исключения взаимоблокировок).
    - `RatingService` принимает опциональный колбэк `commit: Callable[[], Awaitable[None]] | None` (в `DatabaseMatchLifecycleHandler.on_match_finished` передаётся `session.commit`), что позволяет вызывать `await self._leaderboard_cache.invalidate()` строго **после** успешного коммита транзакции без импорта `sqlalchemy` в `app/modules/rating`. При `CANCELLED` возвращается `{player1_id: 0, player2_id: 0}` без побочных эффектов.

42. **`[ДОПУЩЕНИЕ №42]` Разделение кэшируемой страницы лидерборда и персонального ранга (Шаг 5.2):**
    - В Redis кэшируется только пользовательски-независимая страница `LeaderboardPageCacheDTO` (`{prefix}:leaderboard:v{version}:page:{page}:size:{page_size}`, `TTL = redis_leaderboard_ttl_sec = 60` с), а персональный блок `current_user` (`rank` и `total_points`) вычисляется для авторизованного пользователя отдельно через `SQLAlchemyUserRepository.get_leaderboard_rank`. При временной недоступности Redis адаптер логирует предупреждение и мягко деградирует к БД без падения `GET /api/leaderboard`.

43. **`[ДОПУЩЕНИЕ №43]` Просмотр `IN_REVIEW` жалоб модератора и запрет своего матча в очереди (Шаг 5.3):**
    - `GET /api/moderation/complaints` возвращает разделённые списки `submitted` (с флагом `can_claim = False` для партий, где участвовал текущий модератор) и `in_review` (жалобы, взятые текущим модератором, чтобы работа сохранялась при обновлении страницы), причём `POST /api/moderation/complaints/{id}/claim` строго отклоняет свой матч с `403`.
    - При решении `BAN` обновление `complaints` и `users.status = 'BLOCKED'` выполняются в одной ACID-транзакции (идемпотентно, если обвиняемый уже `BLOCKED` по `СЦ-10` И4), после чего вызывается `invalidate()` кэша лидерборда. Опциональное поле `resolution_note` принимается API без изменения схемы таблицы `complaints`.

44. **`[ДОПУЩЕНИЕ №44]` Защита администраторов от взаимной блокировки/смены роли и запись аудита отмены матча (Шаг 5.4):**
    - `AdminService.set_block` и `AdminService.set_moderator` запрещают изменение статуса блокировки или роли самому себе и другим пользователям с ролью `ADMIN` (`403` по `Д-14` и безопасности админ-аккаунтов); при отмене результата (`UC-18`) `SQLAlchemyMatchRepository.cancel_and_revert_points` сохраняет исторические `p1_points`/`p2_points` в строке `matches` (переводя `status='CANCELLED'` с `cancelled_by` и `cancel_reason`), вычитает очки из `users.total_points` через `GREATEST(total_points - pts, 0)` и записывает `AuditLog(action='CANCEL_MATCH')` в той же транзакции.

45. **`[ДОПУЩЕНИЕ №45]` Персональный исход `PersonalMatchOutcome` и признак `has_complaint` в истории партий (Шаг 5.5):**
    - Для сохранения независимости модулей `app/modules/rating` и `app/modules/game_engine` в `rating/dto.py` определён `PersonalMatchOutcome` (`WIN`, `LOSS`, `DRAW`, `TECH_WIN`, `TECH_LOSS`, `ABORTED`), а `RatingService.get_history` вычисляет его и `points_delta` (`0` при `is_cancelled = True`) от лица текущего игрока.
    - Признак `has_complaint` определяется через `IComplaintRepository.list_reported_match_ids(user_id)` (1 запрос `SELECT match_id FROM complaints WHERE reporter_id = :uid`), чтобы кнопка «Пожаловаться» в `HistoryView` сразу отражала уже поданную жалобу (с сохранением серверной защиты `409` в `POST /api/complaints`).

46. **`[ДОПУЩЕНИЕ №46]` Конфигурация пула Redis и отключение в `ws.py` при высокой конкурентности (Шаг 5.6):**
    - При нагрузочном тестировании `100` одновременных матчей (`200` WS-соединений) выявлено исчерпание дефолтного пула соединений Redis при массовом закрытии сокетов (`MaxConnectionsError`). Клиент Redis переведён на `BlockingConnectionPool(max_connections=256, timeout=5.0)`, а обработчик закрытия WS в `ws.py` пропускает вызов `matchmaking_service.handle_disconnect`, если игрок находится в активном матче (`game_session_manager.is_in_match(user.id)`), исключая лишние запросы к Redis при обрыве связи в матче.

47. **`[ДОПУЩЕНИЕ №47]` Оптимизация горячего пути тика и изоляция генератора нагрузки в `test_100_concurrent_matches.py` (Шаг 5.6 fix):**
    - На горячем пути рассылки и расчёта видимости исключены избыточные аллокации без изменения WS-контракта (`docs/WS_CONTRACT.md`) и правил 0 SQL / 0 Redis: в `MazeGrid` добавлено кэширование неизменяемых `Position` (`position_at`) и `CellDTO` (`to_cell_dto`), в `WebSocketConnectionManager` (`ws_manager.py`) `state.model_dump(mode="json")` заменён на прямую сериализацию `_serialize_match_state` (с тестом эквивалентности формату Pydantic) и прямой вызов `_send_one` без лишнего `asyncio.gather`, а в `ws.py` переиспользуется `closed_task` между фреймами.
    - В `backend/tests/load/test_100_concurrent_matches.py` 200 клиентских WS-соединений вынесены в изолированный процесс (`multiprocessing.get_context("spawn")`), чтобы клиентские корутины не конкурировали с 1-worker сервером Uvicorn за один `asyncio` event loop и GIL, сохраняя замер `turn_resolution_seconds`, `active_matches == 100`, `ws_connections == 200`, `0` SQL / `0` Redis в тиках и жёсткие пороги `p95 <= 0.2 с`, `max <= 0.2 с`.

---

### 5.2. Риски проекта и меры снижения в плане (`architecture.pdf` табл. 8)

| Риск (`architecture.pdf` табл. 8) | Влияние | Мера снижения и шаг плана |
| --- | --- | --- |
| Состояние гонки при атомарном подборе пары (`UC-04`) и взятии жалобы (`UC-13`) | Критическое | Lua-скрипт атомарного извлечения в Redis (Шаг `4.1`); атомарный `UPDATE complaints ... WHERE status='SUBMITTED' RETURNING *` в PostgreSQL (Шаг `5.3`); конкурентные тесты `asyncio.gather` |
| Потеря активных матчей при перезапуске контейнера Backend (ограничение In-Memory) | Высокое | 1 worker Uvicorn + graceful shutdown в `main.py` с закрытием WS и фиксацией незавершённых матчей как `ABORTED` без ложного начисления очков (Шаги `1.2`, `3.5`, `4.3`) |
| Утечка структуры лабиринта, `seed` или хода соперника (читерство) | Критическое | Server-authoritative `FogOfWarService`, изоляция `MazeGrid` и `seed` от `MatchStateDTO`, отдельный WS-тест безопасности тумана войны (Шаги `3.1`, `3.3`, `4.3`) |
| Бесконечное удержание матча при бездействии обоих игроков (`Д-11`) | Среднее | Конфигурируемый `max_consecutive_skips = 10` в `MatchConfig` → автозавершение `ABORTED` (Шаги `3.1`, `3.4`) |
| Дрейф и рассинхронизация таймеров `15 с` / `30 с` при сетевых задержках | Среднее | Отсчёт исключительно по `time.monotonic()` на сервере, сохранение остатка при паузе, передача `turn_deadline_utc` и `reconnect_deadline_utc` клиенту (Шаги `3.5`, `4.5`) |
| Превышение порога `200 мс` при `>= 100` одновременных матчах | Высокое | 0 SQL/Redis на тике хода, рассылка вне `asyncio.Lock` через `asyncio.gather`, `Argon2id` через `asyncio.to_thread`, `O(R²)` видимость, гистограмма `turn_resolution_seconds` и нагрузочный тест 100 матчей (`p50`, `p95 <= 0.2 с`, `max <= 0.2 с`) в CI (Шаги `2.1`, `3.3`, `3.5`, `4.3`, `5.6`) |
| Нумерация `Д-NN` в `analytics.pdf` не совпадает с внутренними ссылками (упомянуты `Д-18`, `Д-19`, а список в разд. 2.8 — `Д-01`–`Д-17`; очки в `АД-4` названы `Д-09`) | Низкое | Правила проверены по смыслу и диаграммам (`АД-4` + `СЦ-07` + `architecture.pdf` 3.2.2) и зафиксированы явно в контрактах и тестах (Шаги `2.2`, `5.1`) |
