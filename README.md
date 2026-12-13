# Maze Clash

**Maze Clash** — синхронная соревновательная веб-игра `1×1` в процедурно генерируемом лабиринте с туманом войны (`fog of war`), пошагово-синхронным разрешением ходов в реальном времени по WebSocket, рейтинговой системой и контуром модерации и администрирования.

---

## Стек и архитектура

- **Backend:** Python 3.12, FastAPI, Uvicorn (`--workers 1`), SQLAlchemy 2.0 (async) + `asyncpg`, Alembic, `redis.asyncio`, Argon2id (`argon2-cffi`), JWT (`HS256`, `PyJWT`), `structlog`, `prometheus-client`.
- **Frontend:** React 18, TypeScript, Vite, HTML5 Canvas (`CanvasMazeRenderer`).
- **Инфраструктура:** PostgreSQL 16, Redis 7, Nginx (SPA + `/api/*` + `/ws`), Prometheus, Docker Compose, GitHub Actions.
- **Архитектура backend:** модульный монолит со строгим направлением зависимостей `gateway -> modules -> domain` и подключением `infrastructure` через порты/репозитории:
  - `backend/app/domain/` — сущности (`User`, `Match`, `Complaint`, `AuditLog`), перечисления, исключения, интерфейсы репозиториев (без импортов фреймворков и БД);
  - `backend/app/modules/` — бизнес-модули `auth`, `game_engine` (полностью in-memory, `0` SQL и `0` Redis в игровом тике), `matchmaking`, `rating`, `moderation`;
  - `backend/app/infrastructure/` — ORM-модели, репозитории PostgreSQL, Lua-адаптер очередей и кэша Redis;
  - `backend/app/gateway/` — REST-роутеры (`/api/*`), WebSocket-шлюз (`/ws`), `WebSocketConnectionManager`, RBAC-зависимости (`get_current_user`, `require_roles`).

### Структура репозитория

```text
maze-clash/
├── backend/                 # Backend (FastAPI, движок, Alembic, unit/integration/load тесты)
├── frontend/                # SPA (React 18, TypeScript, Canvas, Vitest-тесты)
├── e2e/                     # Изолированный E2E-набор (не входит в Docker-образы приложения)
├── infra/                   # Конфиги Nginx, Prometheus и шаблоны окружений Staging/Production
├── scripts/                 # Скрипты init_local_envs.sh, deploy.sh, rollback.sh
├── tools/                   # Утилита maze_stats.py для замера метрик генератора лабиринтов
├── docs/                    # TESTING.md, TRACE.md, WS_CONTRACT.md
├── .github/workflows/       # ci.yml (облачный CI) и deploy-local.yml (локальный 4-шаговый CI/CD)
├── docker-compose.yml       # Локальный стек разработки (build из исходников)
├── docker-compose.deploy.yml# Деплойный стек Staging/Production на готовых версионированных образах
└── PLAN.md                  # План реализации, покрытие НФТ и журнал допущений
```

### Стратегия работы с Git и процесс разработки

Разработка велась по модели **trunk-based development** в основной ветке `main` с разбиением работы на атомарные итерационные коммиты (строго по шагам `PLAN.md` сверху вниз: инфраструктурный каркас → аутентификация и RBAC → игровой движок → матчмейкинг/WS/SPA → рейтинг, модерация и нагрузка → E2E и CI/CD). Перед фиксацией изменений выполнялись локальный линтинг и тесты, а каждый push в `main` проходил обязательную проверку в облачном CI (`.github/workflows/ci.yml`) и локальном четырёхшаговом конвейере CI/CD (`.github/workflows/deploy-local.yml`).

---

## Статус реализации требований (`ФТ-1`–`ФТ-12`)

Весь объём v1 (`ФТ-1`–`ФТ-11`, `UC-01`–`UC-20`) реализован и покрыт автотестами.

| Требование | Описание | Приоритет | Статус |
| --- | --- | --- | --- |
| `ФТ-1` | Регистрация и аутентификация (`UC-01`, `UC-02`) | Обязательное | Реализовано |
| `ФТ-2` | Подбор соперника / matchmaking (`UC-03`, `UC-04`) | Обязательное | Реализовано |
| `ФТ-3` | Синхронный матч `1×1` (`UC-04`–`UC-06`, `UC-09`) | Обязательное | Реализовано |
| `ФТ-4` | Таймер хода 15 с и обработка «пропуска» (`UC-07`) | Обязательное | Реализовано |
| `ФТ-5` | Туман войны и память карты (`UC-08`) | Обязательное | Реализовано |
| `ФТ-6` | Определение победителя и начисление очков (`UC-10`) | Обязательное | Реализовано |
| `ФТ-7` | Единый лидерборд (`UC-11`) | Обязательное | Реализовано |
| `ФТ-8` | Жалоба на соперника (`UC-12`) | Обязательное | Реализовано |
| `ФТ-9` | Модерация жалоб (`UC-13`, `UC-14`) | Обязательное | Реализовано |
| `ФТ-10` | Панель администратора и аудит (`UC-15`–`UC-19`) | Обязательное | Реализовано |
| `ФТ-11` | История сыгранных партий (`UC-20`) | Желательное | Реализовано |
| `ФТ-12` | Реплей партии | Дополнительное | Не входит в v1 (дальнейшее развитие) |

---

## Локальный запуск (без участия автора)

### 1. Подготовка переменных окружения

Скопируйте шаблон `.env.example` в `.env` в корне репозитория и задайте собственные значения для паролей и секрета JWT (заменив все значения-заглушки):

```bash
cp .env.example .env
```

Обязательные переменные в `.env`:
- `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `DATABASE_URL`
- `JWT_SECRET_KEY` (случайная строка достаточной длины)
- `ADMIN_USERNAME` (`3..32` символа `[a-zA-Z0-9_]`) и `ADMIN_PASSWORD` (`8..128` символов)

### 2. Запуск стека в Docker Compose

```bash
docker compose up -d --build
```

При старте контейнер `backend` автоматически применяет миграции (`alembic upgrade head`) и идемпотентно создаёт начальную учётную запись администратора (`python -m app.seed_admin`) с данными `ADMIN_USERNAME` / `ADMIN_PASSWORD` из `.env`.

### 3. Доступные адреса после запуска

| Сервис | URL | Назначение |
| --- | --- | --- |
| SPA (через Nginx) | `http://127.0.0.1/` | Веб-клиент (авторизация, лобби, матч, лидерборд, история, модерация, админка) |
| Healthcheck | `http://127.0.0.1/api/health` | Проверка готовности и текущей версии (`{"status":"ok","version":"..."}`) |
| Метрики backend | `http://127.0.0.1:8000/metrics` | Экспозиция Prometheus (`turn_resolution_seconds`, `active_matches_total`, `ws_connections_total`) |
| Prometheus UI | `http://127.0.0.1:9090/` | Веб-интерфейс Prometheus |

Для входа администратора используйте логин и пароль, указанные в `ADMIN_USERNAME` / `ADMIN_PASSWORD` в вашем `.env`. Обычные игроки регистрируются через экран регистрации или `POST /api/auth/register`.

Остановка стека:

```bash
docker compose down
```

---

## Запуск всех видов тестов

Всего в репозитории **230** автоматизированных тестов: `112` backend unit, `68` backend integration, `1` нагрузочный тест (`100` матчей / `200` WS-клиентов), `41` frontend Vitest и `8` изолированных E2E-тестов.

### 1. Unit-тесты backend (без запущенной БД, Redis и Docker-приложения)

```bash
cd backend && uv run pytest tests/unit -q
```

### 2. Frontend unit/component-тесты и проверка типов

Без установленного Node.js на хосте запускаются через официальный образ `node:22-alpine`:

```bash
docker run --rm -v "$PWD/frontend:/app" -w /app node:22-alpine \
  sh -c "npm ci && npm run typecheck && npm test -- --run"
```

### 3. Интеграционные и нагрузочный тесты backend (с PostgreSQL 16 и Redis 7)

Поднимите локальные PostgreSQL 16 и Redis 7 (например, временными контейнерами), примените миграции и выполните прогон:

```bash
docker run -d --rm --name mc-pg -e POSTGRES_USER=maze -e POSTGRES_PASSWORD=maze -e POSTGRES_DB=maze_clash -p 127.0.0.1:5432:5432 postgres:16-alpine
docker run -d --rm --name mc-redis -p 127.0.0.1:6379:6379 redis:7-alpine

export DATABASE_URL="postgresql+asyncpg://maze:maze@127.0.0.1:5432/maze_clash"
export REDIS_URL="redis://127.0.0.1:6379/0"
export JWT_SECRET_KEY="local-test-jwt-secret-key-min-32b"
export ADMIN_USERNAME="test_admin"
export ADMIN_PASSWORD="test_admin_password_123"

cd backend
uv run alembic upgrade head
uv run pytest tests/integration -q
uv run pytest tests/load -s -q
cd ..

docker stop mc-pg mc-redis
```

### 4. Изолированные E2E-тесты (против уже запущенного окружения)

Набор `e2e/` не копируется в Docker-образы приложения и тестирует систему строго через внешний HTTP/WS шлюз Nginx по `E2E_BASE_URL` (подробнее — в [e2e/README.md](e2e/README.md)):

```bash
cd e2e && E2E_BASE_URL=http://127.0.0.1 E2E_ADMIN_USERNAME=<admin> E2E_ADMIN_PASSWORD=<password> uv run pytest -v
```

Для проверки Prometheus-метрик можно дополнительно передать `E2E_METRICS_URL=http://127.0.0.1:8000/metrics`.

---

## Контуры Staging/Production, откат и CI/CD

- **Облачный CI:** [.github/workflows/ci.yml](.github/workflows/ci.yml) — линтинг (`ruff`), backend unit/integration/load тесты, проверка обратимости миграций Alembic, frontend `typecheck`/Vitest/`build` и smoke-запуск `docker compose`.
- **Локальный 4-шаговый CI/CD (self-hosted macOS runner):** [.github/workflows/deploy-local.yml](.github/workflows/deploy-local.yml) — последовательно выполняет:
  1. `build-and-unit` — линтинг, unit-тесты backend/frontend и сборка образов с единым тегом `sha-<7 символов>`;
  2. `deploy-staging` — раскатка на Staging (`:8081`) через [scripts/deploy.sh](scripts/deploy.sh);
  3. `e2e-staging` — прогон изолированного `e2e/` по `http://127.0.0.1:8081`;
  4. `deploy-production` — автоматическая раскатка проверенных образов на Production (`:8080`).
- **Изолированные контуры и откат:**
  - шаблоны переменных окружения лежат в [infra/deploy/staging.env.example](infra/deploy/staging.env.example) и [infra/deploy/production.env.example](infra/deploy/production.env.example);
  - [scripts/init_local_envs.sh](scripts/init_local_envs.sh) идемпотентно генерирует реальные локальные конфиги со случайными секретами вне репозитория (`$HOME/.config/maze-clash/{staging,production}.env`);
  - [docker-compose.deploy.yml](docker-compose.deploy.yml) разворачивает готовые версионированные образы без пересборки (`-p maze-clash-staging` и `-p maze-clash-prod` со своими volumes и портами);
  - [scripts/rollback.sh](scripts/rollback.sh) откатывает Staging или Production на предыдущий (или указанный) тег из журнала `releases-<env>.log`.

---

## Уточнения относительно исходной архитектуры и их обоснование

1. **Гарантия `2+` маршрутов и калибровка размеров сетки (`[ДОПУЩЕНИЕ №2]`, `[ДОПУЩЕНИЕ №14]`, `[ДОПУЩЕНИЕ №26]`):** базовая проверка связности `ensure_connectivity` расширена до `ensure_multiple_routes()` (проверка максимальным потоком единичной пропускной способности наличия `>= 2` рёберно-непересекающихся маршрутов от старта к выходу с локальным ремонтом мостов и детерминированным запасным вариантом). По замерам [tools/maze_stats.py](tools/maze_stats.py) размеры сетки откалиброваны до `14×14` (`easy`), `19×19` (`medium`), `24×24` (`hard`) под целевые длины кратчайшего пути `~30 / 45 / 60` ходов при `100%` наличии двух маршрутов.
2. **Дополнения к WS-контракту и эндпоинт профиля (`[ДОПУЩЕНИЕ №4]`, `[ДОПУЩЕНИЕ №12]`, `[ДОПУЩЕНИЕ №33]`):** к 8 базовым событиям таблицы 4 добавлены сервисные события `queue.joined`, `queue.left`, `error` и heartbeat `ping`/`pong` (`2 с / 2 с`), зафиксированные в [docs/WS_CONTRACT.md](docs/WS_CONTRACT.md), а также `GET /api/auth/me` для восстановления сессии SPA после обновления вкладки (`F5`).
3. **Жизненный цикл строки `matches` в БД (`[ДОПУЩЕНИЕ №5]`, `[ДОПУЩЕНИЕ №35]`):** запись в таблице `matches` создаётся при старте партии со статусом `RUNNING` и транзакционно обновляется в `FINISHED` при завершении, что позволяет честно отображать активные матчи в `GET /api/admin/matches?status=RUNNING|PAUSED` и переводить зависшие матчи в `ABORTED` при рестарте сервера, сохраняя `0` SQL-запросов на игровом тике.
4. **Мониторинг без Grafana (`[ДОПУЩЕНИЕ №11]`):** локальный стек мониторинга ограничивается контейнером `Prometheus` (опрос `/metrics`) без разворачивания Grafana в соответствии с зафиксированным в проекте стеком.
5. **Переименование enum роли `MOD` → `MODERATOR`:** в доменном перечислении `UserRole`, схеме PostgreSQL, REST API и SPA вместо сокращения `MOD` использовано полное имя `MODERATOR` для однозначной читаемости и единообразия с `PLAYER` и `ADMIN`.
6. **Хранение состояния активного хода в RAM вместо БД (`[ДОПУЩЕНИЕ №1]`):** в отличие от диаграммы `СД-2` этапа аналитики (где фигурировало сохранение позиций и открытых клеток после каждого хода), активное состояние партии (`PlayerMatchState`, матрица стен, таймеры) хранится исключительно в оперативной памяти процесса `backend` (`0 SQL / 0 Redis` в игровом тике), что гарантирует удержание задержки тика `<= 200 мс` при `100+` матчах.
7. **Работа локальных стендов по HTTP без TLS:** контуры локальной разработки (`docker-compose.yml`), Staging (`:8081`) и Production (`:8080`) работают через Nginx по открытым `HTTP`/`WS` на loopback-интерфейсе; терминация TLS (HTTPS/WSS) вынесена за пределы локального контура на внешний прокси-уровень.

---

## Известные ограничения и технический долг

- **In-memory состояние активных матчей:** текущие матчи хранятся в памяти одного worker-процесса Uvicorn (`--workers 1`). При перезапуске контейнера `backend` активные партии закрываются, а их записи в PostgreSQL при старте переводятся в `ABORTED` без начисления очков.
- **Десктопный интерфейс:** SPA-вёрстка рассчитана на десктопные разрешения от `1280×720` (адаптация под мобильные экраны не входит в объём v1).
- **Отложенная функциональность (`ФТ-12`):** просмотр реплеев завершённых партий вынесен за рамки v1.
- **Аутентификация без refresh-токенов:** используется access JWT (`HS256`, TTL `24` часа); отзыв доступа при блокировке пользователя обеспечивается мгновенной проверкой `status == ACTIVE` по PostgreSQL на каждый защищённый REST-запрос и при подключении к WebSocket.

---

## Журнал использования LLM (Раздел 4 — Разработка)

| № | Задача | Результат | Использование и доработка |
| --- | --- | --- | --- |
| 1 | Проектирование генератора лабиринтов (`MazeGenerator`) с гарантией >= 2 рёберно-непересекающихся маршрутов | Предложен базовый каркас генерации остовного дерева и добавления петель (`loop_factor`) | Алгоритм `ensure_multiple_routes()` (макс-поток единичной ёмкости и локальный ремонт мостов) доработан и откалиброван с помощью `tools/maze_stats.py`: размеры сетки уточнены до `14×14`, `19×19`, `24×24` под 100% наличие `2+` путей на `200` seed/уровень |
| 2 | Реализация асинхронного игрового движка (`MatchSession`, `FogOfWarService`, `MatchTimerManager`) | Сгенерированы шаблоны классов сессии, расчёта видимости `O(R²)` и таймеров | Переработана синхронизация блокировки (`asyncio.Lock` снимается перед WS-рассылкой), добавлено кэширование `Position`/`CellDTO`, прямая сериализация в `ws_manager.py` и интеграция метрик `turn_resolution_seconds` / `active_matches_total` |
| 3 | Атомарный подбор соперников в Redis и транзакционное начисление очков/модерация | Подготовлены фрагменты Lua-скрипта для FIFO-очереди и SQL-запросов блокировки строк | Самостоятельно усилена обработка отказов (возврат `p1` в очередь при сбое старта, `SELECT ... FOR UPDATE` в `save_with_points`, `UPDATE ... RETURNING` в `claim_atomic` и идемпотентность повторного вызова) |
| 4 | Создание клиентского SPA на React 18 / TypeScript с отрисовкой лабиринта на HTML5 Canvas | Получены заготовки экранов `AuthView`, `LobbyView`, `MatchView` и `CanvasMaze` | Доработано хранение памяти открытых клеток с восстановлением при реконнекте, отображение статусов (`Идёт` / `Ожидание хода соперника` / `Пауза`), фильтрация матчей в `AdminView` и строгий `tsc --noEmit` |

---

## Документация проекта

- [docs/TESTING.md](docs/TESTING.md) — стратегия тестирования, подробные тестовые сценарии, каталог тест-кейсов `TC-NN`, результаты нагрузочного тестирования и проверки безопасности.
- [docs/TRACE.md](docs/TRACE.md) — матрица трассируемости требований `ФТ-1`–`ФТ-12` и НФТ на модули и автотесты.
- [docs/WS_CONTRACT.md](docs/WS_CONTRACT.md) — полная спецификация WebSocket-протокола `/ws?token=<JWT>`.
- [e2e/README.md](e2e/README.md) — инструкция по запуску изолированного E2E-набора.
- [PLAN.md](PLAN.md) — пошаговый план реализации и полный список архитектурных допущений.
