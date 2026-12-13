# Документация по тестированию — Maze Clash

Настоящий документ описывает стратегию тестирования проекта **Maze Clash**, подробные тестовые сценарии по функциональной модели (`UC-01`–`UC-20`, `СЦ-01`–`СЦ-14`), каталог регрессионных тест-кейсов, результаты нагрузочного тестирования и проверки безопасности, а также границы тестового покрытия.

Матрица трассируемости требований `ФТ-1`–`ФТ-12` и НФТ на конкретные модули и тестовые файлы поддерживается в [docs/TRACE.md](TRACE.md).

---

## 1. Стратегия и пирамида тестирования

Тестовый набор разделён на четыре независимых уровня общей численностью **230** автоматизированных тестов:

| Уровень | Расположение | Кол-во | Внешние зависимости | Назначение |
| --- | --- | --- | --- | --- |
| **Backend Unit** | `backend/tests/unit/` (12 файлов) | **112** | Нет (моки/порты, in-memory) | Доменные инварианты, `AuthService`, генерация лабиринтов (`200` seed/уровень), туман войны `O(R²)`, `TurnResolver`, таймеры `15 с / 30 с`, `active_matches_total`, `RatingService`, `ComplaintService`, `AdminService`, маскирование логов |
| **Frontend Unit / Component** | `frontend/src/tests/` (9 файлов) | **41** | Нет (`jsdom` + Vitest + mock Canvas/WS) | Формы и валидация `AuthView`, `LobbyView` (`<= 2` действий), `MatchView` и `WsSessionProvider`, `CanvasMaze`, `LeaderboardView`, `ModerationAndAdmin`, `HistoryView`, `ApiClient` |
| **Backend Integration** | `backend/tests/integration/` (12 файлов) | **68** | PostgreSQL 16 + Redis 7 | Миграции Alembic и ограничения БД, `Argon2id` + RBAC на реальных роутах, конкурентный matchmaking (Lua), полный WS-жизненный цикл и `ping`/`pong`, безопасность тумана войны, ACID-финализация и отмена матчей |
| **Backend Load** | `backend/tests/load/test_100_concurrent_matches.py` | **1** | PostgreSQL 16 + Redis 7 + 1 worker Uvicorn | `100` одновременных матчей (`200` WS-клиентов, `600` тактов): контроль `p95 <= 200 мс`, `max <= 200 мс`, `0` SQL и `0` Redis в тике |
| **Isolated E2E** | `e2e/tests/` (4 файла) | **8** | Запущенный стек (Nginx + Backend + PG + Redis) | Сквозные сценарии по публичным HTTP/WS контрактам на `E2E_BASE_URL` (набор не входит в Docker-образы приложения) |

---

## 2. Тестовые сценарии (`СЦ-01`–`СЦ-14`)

Ниже приведены сценарии сквозной проверки поведения системы, сопоставленные с вариантами использования (`UC-01`–`UC-20`) и функциональными требованиями (`ФТ-1`–`ФТ-11`).

### `СЦ-01`. Регистрация учётной записи (`ФТ-1`, `UC-01`)
- **Предусловия:** пользователь не авторизован.
- **Основной поток:**
  1. Открыть экран регистрации или отправить `POST /api/auth/register` с уникальным `username` (`3..32` символа `[a-zA-Z0-9_]`), `password` (`8..128` символов) и совпадающим `password_confirm`.
  2. **Ожидаемый результат:** статус `201 Created`, возвращён `UserDTO` с `role="PLAYER"`, `status="ACTIVE"`, пароль сохранён в виде Argon2id-хеша и не попадает в ответ/логи.
- **Альтернативные и исключительные потоки:**
  - *И1 (невалидный формат / несовпадение пароля):* неверный логин, короткий пароль или несовпадающий `password_confirm` → `422 Unprocessable Content`, единый JSON `{"error": {"code": "VALIDATION_ERROR", ...}}` без поля `input`.
  - *И2 (дубликат логина без учёта регистра):* повторная регистрация того же логина в другом регистре (`USER` при существующем `user`) → `409 Conflict` (`UNIQUE INDEX LOWER(username)`).
  - *Безопасность:* передача `role="ADMIN"` или `status="BLOCKED"` в теле запроса игнорируется (`extra="ignore"`), создаётся строго `PLAYER` / `ACTIVE`.

### `СЦ-02`. Вход в систему, восстановление сессии и блокировка (`ФТ-1`, `UC-02`)
- **Предусловия:** в БД существуют активный и заблокированный пользователи.
- **Основной поток:**
  1. Отправить `POST /api/auth/login` с корректными учётными данными активного пользователя (в т.ч. в другом регистре логина).
  2. Выполнить `GET /api/auth/me` с заголовком `Authorization: Bearer <JWT>`.
  3. **Ожидаемый результат:** `200 OK`, выдан `access_token` (`HS256`, TTL `24` ч) и `user`; при обновлении вкладки (`F5`) в SPA профиль восстанавливается через `GET /api/auth/me`.
- **Исключительные потоки:**
  - *И1 (неверный пароль / несуществующий логин):* оба случая возвращают `401 Unauthorized` с единым сообщением «Неверный логин или пароль»; для несуществующего логина выполняется фиктивная проверка Argon2id для выравнивания времени ответа.
  - *И2 (заблокированный пользователь):* при неверном пароле возвращается `401` (без раскрытия факта блокировки); при верном пароле — `403 Forbidden` (`ACCOUNT_BLOCKED`); ранее выданный JWT заблокированного пользователя немедленно отклоняется на защищённых REST-эндпоинтах (`403`).

### `СЦ-03`. Поиск соперника, отмена поиска и формирование пары (`ФТ-2`, `UC-03`, `UC-04`)
- **Предусловия:** два активных игрока подключены к `/ws?token=<JWT>`.
- **Основной поток:**
  1. Игрок 1 в `LobbyView` выбирает «Старт» и уровень (`easy`/`medium`/`hard`) — `<= 2` действий; клиент отправляет `{"type":"queue.join","payload":{"level":"easy"}}`.
  2. Игрок 1 получает `queue.joined`. Игрок 2 отправляет `queue.join` на тот же уровень `easy`.
  3. **Ожидаемый результат:** оба игрока атомарно извлекаются Lua-скриптом Redis в порядке FIFO и получают `match.started` с одинаковым `match_id`, стартовой позицией и начальной видимой зоной.
- **Альтернативные и исключительные потоки:**
  - *А1 (отмена поиска):* `queue.leave` до подбора пары удаляет игрока из очереди и возвращает `queue.left`; повторный `queue.leave` идемпотентен.
  - *А2 (изоляция уровней):* игроки в очередях `easy` и `medium` не смешиваются.
  - *И1 (ошибки допуска):* невалидный уровень → `INVALID_LEVEL`; повторный `queue.join` → `ALREADY_IN_QUEUE`; находясь в матче → `ALREADY_IN_MATCH`; заблокированный пользователь или `ADMIN` → `USER_BLOCKED` / `FORBIDDEN_ROLE`.
  - *И2 (сбой старта или отключение первого игрока):* если `p1` отключился до старта, он удаляется из очереди без создания «зомби»-матча; при сбое старта `p1` возвращается в начало очереди.

### `СЦ-04`. Выполнение хода, одновременное разрешение такта и туман войны (`ФТ-3`, `ФТ-5`, `UC-05`, `UC-06`, `UC-08`)
- **Предусловия:** активный матч в статусе `RUNNING`.
- **Основной поток:**
  1. Игрок 1 отправляет `turn.move` (`UP`/`DOWN`/`LEFT`/`RIGHT`).
  2. Игрок 2 отправляет `turn.move` с тем же `match_id`.
  3. **Ожидаемый результат:** каждый получает `turn.accepted`; сразу после второго хода (без ожидания 15 с) такт разрешается в памяти за `O(R²)` (`0` SQL/Redis), оба получают `turn.state` с новой позицией, `visible_cells` в окне Чебышёва `max(|dx|, |dy|) <= 2` (стены не перекрывают обзор), `opponent_pos` только если соперник в радиусе видимости, и обновлённым `turn_deadline_utc`.
- **Альтернативные и исключительные потоки:**
  - *А1 (упор в стену/границу):* позиция игрока остаётся прежней, но ход считается выполненным и сбрасывает счётчик пропусков.
  - *А2 (победный ход):* при достижении `exit_pos` сначала обоим доставляется `turn.state` (с `status="FINISHED"`), затем `match.finished`.
  - *И1:* повторный `turn.move` в том же такте → `TURN_ALREADY_SUBMITTED`; неверный `match_id` или ход после окончания → `NOT_IN_MATCH`; невалидное направление → `INVALID_DIRECTION`.
  - *Безопасность тумана войны:* в `match.started` и `turn.state` отсутствуют `seed`, полная матрица карты и скрытый флаг `is_exit` до попадания выхода в `visible_cells` / `discovered_cells`.

### `СЦ-05`. Таймер хода `15 с` и обработка пропусков (`ФТ-4`, `UC-07`)
- **Предусловия:** активный матч `RUNNING`.
- **Основной поток:**
  1. Один или оба игрока не отправляют `turn.move` в течение `turn_timeout_sec = 15 с` (`time.monotonic()`).
  2. **Ожидаемый результат:** `MatchTimerManager` инициирует разрешение такта: не сделавшему ход засчитывается пропуск, счётчик пропусков подряд увеличивается на `1`, рассылается `turn.state` следующего такта.
- **Альтернативные и исключительные потоки:**
  - *А1:* любой реальный ход (включая упор в стену) сбрасывает счётчик пропусков этого игрока в `0`.
  - *И1 (обоюдное бездействие):* если оба игрока подряд пропустили `max_consecutive_skips = 10` тактов, матч завершается с исходом `ABORTED` и `0 / 0` очков.
  - *А2 (приоритет победы):* если на 10-м такте один игрок успел дойти до выхода, а второй пропустил ход, исход `WIN` / `DRAW` имеет приоритет над `ABORTED`.

### `СЦ-06`. Разрыв соединения, пауза `30 с` и переподключение (`ФТ-3`, `UC-09`)
- **Предусловия:** активный матч `RUNNING`, оба игрока подключены.
- **Основной поток:**
  1. У Игрока 1 происходит обрыв WS-соединения (или прекращаются ответы на heartbeat `ping`).
  2. Сервер фиксирует разрыв (`<= 4 с` при `2 с / 2 с`), переводит матч в `PAUSED`, ставит таймер хода на паузу с сохранением остатка времени, запускает таймер реконнекта `30 с` и отправляет Игроку 2 `player.disconnected`.
  3. Игрок 1 переподключается к `/ws?token=<JWT>` до истечения `30 с`.
  4. **Ожидаемый результат:** оба получают `player.reconnected`; Игроку 1 полностью восстанавливается память карты (`discovered_cells`), таймер хода возобновляется с сохранённым остатком.
- **Альтернативные и исключительные потоки:**
  - *А1 (вторая вкладка):* при открытии нового WS-соединения тем же пользователем старый сокет закрывается с кодом `4000`, матч не уходит в паузу.
  - *И1 (таймаут реконнекта `30 с`):* если Игрок 1 не вернулся, Игрок 2 получает `TECH_WIN` (`+3`), Игрок 1 — `TECH_LOSS` (`0`).
  - *И2 (отключились оба и не вернулись):* по истечении таймера матч завершается как `ABORTED` (`0 / 0`).

### `СЦ-07`. Определение победителя и начисление очков (`ФТ-6`, `UC-10`)
- **Предусловия:** партия завершается в игровом движке.
- **Основной поток:**
  1. `MatchSession` вызывает `IMatchLifecycleHandler.on_match_finished(match_id, outcome, winner_id)` после отправки `turn.state`.
  2. `RatingService.finalize_match` в одной ACID-транзакции (`SELECT ... FOR UPDATE`) обновляет запись `matches` (`FINISHED`, `outcome`, `winner_id`, `p1_points`, `p2_points`, `finished_at`), начисляет очки (`+3/0` при `WIN`/`TECH_WIN`, `+1/+1` при `DRAW`, `0/0` при `ABORTED`) и после коммита сбрасывает версионированный кэш лидерборда.
  3. Оба игрока получают персональный `match.finished` (`outcome`, `points_delta`).
- **Исключительные потоки:**
  - *И1 (повторный вызов финализации):* идемпотентный возврат без повторного начисления очков.
  - *И2 (сбой БД при сохранении):* ошибка логируется без секретов, транзакция откатывается, клиенты получают best-effort `match.finished` с `points_delta=0`.

### `СЦ-08`. Просмотр единого лидерборда (`ФТ-7`, `UC-11`)
- **Предусловия:** игрок (`PLAYER` или `MODERATOR`) авторизован.
- **Основной поток:**
  1. Запросить `GET /api/leaderboard?page=1&page_size=20`.
  2. **Ожидаемый результат:** `200 OK`, таблица отсортирована по `total_points DESC, username ASC`, заблокированные пользователи и `ADMIN` исключены, возвращён блок `current_user` с его рангом (даже для новичка с `0` очков на другой странице).
- **Альтернативные и исключительные потоки:**
  - *А1 (кэширование):* страница лидерборда кэшируется в Redis (`TTL = 60 с`) и инвалидируется за `O(1)` после финализации матча, бана, блокировки или отмены результата; при недоступности Redis запрос мягко деградирует к БД.
  - *И1 (RBAC):* гость → `401`, `ADMIN` → `403`.

### `СЦ-09`. Подача жалобы на соперника (`ФТ-8`, `UC-12`)
- **Предусловия:** матч завершён (`FINISHED` или `CANCELLED`), пользователь — один из двух участников.
- **Основной поток:**
  1. Открыть `ComplaintModal` (с экрана итога матча или из истории партий) и отправить `POST /api/complaints` с `match_id` и `reason`.
  2. **Ожидаемый результат:** `201 Created`, жалоба создана в статусе `SUBMITTED`, `accused_id` автоматически равен сопернику.
- **Исключительные потоки:**
  - *И1:* пустая или слишком длинная причина (`> 1000` символов) → `422`.
  - *И2 (дубликат):* повторная жалоба от того же игрока на тот же матч → `409 Conflict` (`UNIQUE (match_id, reporter_id)`).
  - *И3:* попытка подать жалобу от неучастника матча или `ADMIN` → `403`; на незавершённый матч → `409`.

### `СЦ-10`. Модерация жалоб (`ФТ-9`, `UC-13`, `UC-14`)
- **Предусловия:** пользователь с ролью `MODERATOR`, в очереди есть жалоба `SUBMITTED`.
- **Основной поток:**
  1. Модератор запрашивает `GET /api/moderation/complaints` (получает `submitted` и свои `in_review`).
  2. Вызывает `POST /api/moderation/complaints/{id}/claim` (`SUBMITTED -> IN_REVIEW`).
  3. Вызывает `POST /api/moderation/complaints/{id}/resolve` с `decision="BAN"` или `"REJECT"`.
  4. **Ожидаемый результат:** статус `RESOLVED`; при `BAN` обвиняемый переводится в `BLOCKED` в той же транзакции, кэш лидерборда инвалидируется, старый JWT и логин забаненного возвращают `403`.
- **Исключительные потоки:**
  - *И1 (гонка при взятии):* при одновременном `claim` двумя модераторами побеждает только один (атомарный `UPDATE ... WHERE status='SUBMITTED' RETURNING id`), второй получает `409`.
  - *И2 (конфликт интересов):* модератор не может взять или решить жалобу по собственному матчу (`can_claim=False`, `POST .../claim` → `403`).
  - *И3 (уже заблокирован):* вынесение `BAN` по уже заблокированному пользователю завершается штатно (`200 OK`).

### `СЦ-11`. Просмотр пользователей и блокировка/разблокировка (`ФТ-10`, `UC-15`, `UC-16`)
- **Предусловия:** пользователь авторизован с ролью `ADMIN`.
- **Основной поток:**
  1. Запросить `GET /api/admin/users?q=...` (фильтр по подстроке логина без учёта регистра; `password_hash` в ответе отсутствует).
  2. Отправить `PATCH /api/admin/users/{id}/status` (`blocked=True/False`, `reason`).
  3. **Ожидаемый результат:** статус пользователя обновлён, в append-only таблицу `audit_logs` добавлена запись `BLOCK_USER`/`UNBLOCK_USER`, кэш лидерборда инвалидирован.
- **Исключительные потоки:**
  - *И1:* попытка заблокировать самого себя или другого `ADMIN` → `403`; повторная блокировка уже заблокированного → `409`.

### `СЦ-12`. Просмотр матчей и отмена результата (`ФТ-10`, `UC-17`, `UC-18`)
- **Предусловия:** пользователь с ролью `ADMIN`, в БД есть завершённый матч (`FINISHED`).
- **Основной поток:**
  1. Запросить `GET /api/admin/matches?status=FINISHED` (без полей `seed`, позиций и ходов).
  2. Отправить `POST /api/admin/matches/{id}/cancel` с обязательным `reason`.
  3. **Ожидаемый результат:** статус матча становится `CANCELLED`, сохраняется `cancel_reason`, начисленные очки вычитаются у участников (`GREATEST(total_points - pts, 0)`), в `audit_logs` пишется `CANCEL_MATCH`, кэш лидерборда инвалидируется.
- **Исключительные потоки:**
  - *И1:* пустая причина → `422`; попытка отменить `RUNNING`/`PAUSED` или уже `CANCELLED` матч → `409`.

### `СЦ-13`. Управление ролями модераторов (`ФТ-10`, `UC-19`)
- **Предусловия:** пользователь с ролью `ADMIN`.
- **Основной поток:**
  1. Назначить активному `PLAYER` роль `MODERATOR`: `PATCH /api/admin/users/{id}/role` (`is_moderator=True`).
  2. Снять роль модератора (`is_moderator=False`), в т.ч. при наличии у него жалоб в `IN_REVIEW`.
  3. **Ожидаемый результат:** при отзыве роли все его незавершённые жалобы `IN_REVIEW` возвращаются в очередь `SUBMITTED` (`release_by_moderator`), пишется аудит `GRANT_MODERATOR`/`REVOKE_MODERATOR`, доступ к `/api/moderation/complaints` сразу закрывается (`403`).
- **Исключительные потоки:**
  - *И1:* попытка назначить модератором заблокированного игрока → `409`; попытка изменить роль себе или другому `ADMIN` → `403`.

### `СЦ-14`. Просмотр истории сыгранных партий (`ФТ-11`, `UC-20`)
- **Предусловия:** авторизованный `PLAYER` или `MODERATOR`.
- **Основной поток:**
  1. Запросить `GET /api/matches/history?page=1&page_size=20`.
  2. **Ожидаемый результат:** возвращаются только собственные матчи в статусах `FINISHED` и `CANCELLED` (от новых к старым) с персональным исходом (`WIN`/`LOSS`/`DRAW`/`TECH_WIN`/`TECH_LOSS`/`ABORTED`), `points_delta` (`0` при `is_cancelled=True`), `cancel_reason` и флагом `has_complaint`.
- **Альтернативные и исключительные потоки:**
  - *А1:* у нового игрока возвращается пустой список (`items=[]`), в `HistoryView` отображается информационное сообщение.
  - *А2:* по матчу без жалобы открывается `ComplaintModal`; после подачи флаг `has_complaint` становится `True`.
  - *И1:* активные (`RUNNING`/`PAUSED`) и чужие матчи не попадают в выдачу; `ADMIN` → `403`, гость → `401`.

---

## 3. Таблица регрессионных тест-кейсов (`TC-01`–`TC-24`)

| ID | Сценарий / Проверка | ФТ / UC | Тип проверки | Автотест в репозитории |
| --- | --- | --- | --- | --- |
| `TC-01` | Успешная регистрация и игнор подмены роли | ФТ-1 / UC-01 | Unit + API + E2E | `backend/tests/unit/test_auth_service.py::test_sc01_register_success_and_ignores_extra_role_fields`, `e2e/tests/test_e2e_auth_and_rbac.py::test_register_duplicate_ci_login_and_me` |
| `TC-02` | Регистрация: невалидный формат, несовпадение пароля, дубль без учёта регистра | ФТ-1 / UC-01 | Unit + Integration + E2E | `backend/tests/integration/test_auth_api.py::test_register_success_duplicate_validation_and_role_ignored`, `backend/tests/integration/test_migrations_and_redis.py::test_users_case_insensitive_unique_username` |
| `TC-03` | Вход: верный пароль, неверный пароль (`401`), несуществующий логин (dummy Argon2id) | ФТ-1 / UC-02 | Unit + Integration | `backend/tests/unit/test_auth_service.py::test_login_uses_dummy_hash_once_for_nonexistent_user`, `backend/tests/integration/test_auth_api.py::test_login_nonexistent_user_calls_dummy_verify_via_api` |
| `TC-04` | Блокировка пользователя: отказ входа (`403`) и отзыв уже выданного JWT | ФТ-1 / UC-02 | Integration + E2E | `backend/tests/integration/test_auth_api.py::test_me_token_validation_and_immediate_block_revocation`, `e2e/tests/test_e2e_moderation_and_admin.py` |
| `TC-05` | RBAC-границы REST (`GUEST`/`PLAYER`/`MODERATOR`/`ADMIN`) и отклонение WS (`1008`) | ФТ-1, ФТ-10 | Integration + E2E | `backend/tests/integration/test_ws_gateway.py::test_auth_rejects_missing_malformed_expired_and_unknown_user`, `e2e/tests/test_e2e_auth_and_rbac.py` |
| `TC-06` | Вход/выход из очереди, `<= 2` действий в UI, FIFO и изоляция уровней | ФТ-2 / UC-03, UC-04 | Integration + Frontend | `backend/tests/integration/test_matchmaking_concurrency.py::test_fifo_queue_order_and_cross_level_isolation`, `frontend/src/tests/LobbyView.test.tsx` |
| `TC-07` | Конкурентный матчмейкинг 20 игроков в одном уровне → 10 непересекающихся пар | ФТ-2 / UC-04 | Integration | `backend/tests/integration/test_matchmaking_concurrency.py::test_concurrent_20_players_same_level_produce_10_disjoint_pairs` |
| `TC-08` | Генератор лабиринтов: детерминизм, размеры `14/19/24`, `100%` `2+` маршрутов на 200 seed | ФТ-3 / UC-04 | Unit | `backend/tests/unit/test_maze_generator.py::test_connectivity_and_multiple_routes_for_200_seeds_per_level` |
| `TC-09` | Одновременный расчёт ходов, упор в стену, порядок `turn.state` перед `match.finished` | ФТ-3 / UC-05, UC-06 | Unit + Integration + E2E | `backend/tests/unit/test_turn_resolver.py`, `backend/tests/integration/test_ws_match_lifecycle.py::test_winning_move_sends_turn_state_strictly_before_match_finished`, `e2e/tests/test_e2e_match_rating_history.py` |
| `TC-10` | Таймер хода `15 с`, учёт пропусков, `ABORTED` при 10 пропусках и приоритет победы | ФТ-4 / UC-07 | Unit + Integration | `backend/tests/unit/test_turn_resolver.py::test_skips_aborted_threshold_and_win_priority_over_aborted`, `backend/tests/integration/test_ws_match_lifecycle.py::test_turn_timer_expiry_records_skip_and_advances_turn` |
| `TC-11` | Туман войны `O(R²)`: сокрытие `seed`, стен и `is_exit` до попадания в `visible_cells` | ФТ-5 / UC-08 | Unit + Integration + E2E | `backend/tests/unit/test_fog_of_war.py`, `backend/tests/integration/test_fog_security_ws.py::test_exit_flag_hidden_until_entering_vision_radius`, `e2e/tests/test_e2e_match_rating_history.py` |
| `TC-12` | Heartbeat `ping`/`pong` (`2 с / 2 с`), обнаружение обрыва `<= 5 с`, реконнект `30 с` и `TECH_WIN` | ФТ-3 / UC-09 | Integration | `backend/tests/integration/test_ws_gateway.py::test_heartbeat_ping_pong_and_silent_client_disconnect_real_2s_config`, `backend/tests/integration/test_ws_match_lifecycle.py::test_disconnect_pauses_db_and_reconnect_resumes_with_discovered_cells` |
| `TC-13` | Очистка зависших `RUNNING`/`PAUSED` матчей в `ABORTED` при старте сервера | ФТ-3 / UC-09 | Integration | `backend/tests/integration/test_ws_match_lifecycle.py::test_startup_aborts_stale_running_and_paused_matches_in_db` |
| `TC-14` | Начисление `+3/0`, `+1/+1`, `0/0`, идемпотентность и ACID-откат финализации | ФТ-6 / UC-10 | Unit + Integration | `backend/tests/integration/test_rating_leaderboard_api.py::test_finalize_match_acid_rollback_on_user_points_failure`, `backend/tests/integration/test_rating_leaderboard_api.py::test_finalize_match_idempotency_and_concurrency_in_postgres` |
| `TC-15` | Лидерборд: сортировка, исключение `BLOCKED`/`ADMIN`, кэш Redis и инвалидация | ФТ-7 / UC-11 | Integration + Frontend + E2E | `backend/tests/integration/test_rating_leaderboard_api.py::test_leaderboard_redis_cache_hit_and_invalidation_after_finalize_match`, `frontend/src/tests/LeaderboardView.test.tsx`, `e2e/tests/test_e2e_match_rating_history.py` |
| `TC-16` | Подача жалобы (`201`), валидация и запрет дубля (`409`) | ФТ-8 / UC-12 | Integration + Frontend + E2E | `backend/tests/integration/test_moderation_api.py::test_submit_complaint_validation_rbac_and_duplicate`, `frontend/src/tests/ModerationAndAdmin.test.tsx`, `e2e/tests/test_e2e_moderation_and_admin.py` |
| `TC-17` | Атомарный `claim` жалобы модератором, запрет своего матча и `BAN`/`REJECT` | ФТ-9 / UC-13, UC-14 | Integration + E2E | `backend/tests/integration/test_moderation_api.py::test_concurrent_claim_atomic_and_own_match_forbidden`, `backend/tests/integration/test_moderation_api.py::test_resolve_reject_ban_leaderboard_invalidation_and_already_blocked` |
| `TC-18` | Админ: поиск пользователей, блокировка/разблокировка и append-only `audit_logs` | ФТ-10 / UC-15, UC-16 | Integration | `backend/tests/integration/test_admin_api.py::test_admin_block_unblock_audit_and_leaderboard_invalidation`, `backend/tests/integration/test_migrations_and_redis.py::test_audit_logs_is_append_only` |
| `TC-19` | Админ: отмена результата матча с откатом очков (`>= 0`) и пометкой в истории | ФТ-10 / UC-17, UC-18 | Integration + E2E | `backend/tests/integration/test_admin_api.py::test_admin_list_matches_and_cancel_reverts_points_and_audits`, `e2e/tests/test_e2e_moderation_and_admin.py` |
| `TC-20` | Админ: выдача/отзыв роли модератора и возврат `IN_REVIEW` жалоб в `SUBMITTED` | ФТ-10 / UC-19 | Integration + E2E | `backend/tests/integration/test_admin_api.py::test_admin_set_moderator_and_release_in_review_complaints`, `e2e/tests/test_e2e_moderation_and_admin.py` |
| `TC-21` | История партий: персональные исходы, пагинация, `CANCELLED`, `has_complaint`, пусто | ФТ-11 / UC-20 | Integration + Frontend + E2E | `backend/tests/integration/test_history_api.py`, `frontend/src/tests/HistoryView.test.tsx`, `e2e/tests/test_e2e_match_rating_history.py` |
| `TC-22` | Отрисовка Canvas (`vision_radius`, память, масштаб `24×24` под `1280×720`, стены) | НФТ «Удобство» | Frontend | `frontend/src/tests/CanvasMaze.test.tsx`, `frontend/src/tests/mazePure.test.ts` |
| `TC-23` | Идемпотентный `seed_admin` и отсутствие утечки пароля/токена в логах | ФТ-10, НФТ «Безопасность» | Unit + Integration | `backend/tests/integration/test_seed_admin.py`, `backend/tests/unit/test_observability.py`, `backend/tests/integration/test_ws_gateway.py::test_token_never_appears_in_logs_and_metrics_update` |
| `TC-24` | Нагрузка `100` параллельных матчей (`p95, max <= 200 мс`, `0` SQL / `0` Redis в тике) | НФТ «Производительность» | Load | `backend/tests/load/test_100_concurrent_matches.py` |

---

## 4. Результаты проверки производительности и безопасности

### 4.1. Нагрузочное тестирование (`test_100_concurrent_matches.py`)

Нагрузочный тест запускает реальный сервер Uvicorn (`1` worker) против PostgreSQL 16 и Redis 7 и моделирует `100` одновременных матчей разных уровней сложности (`34` `easy`, `33` `medium`, `33` `hard`) с `200` активными WebSocket-клиентами, выполняющими `6` синхронных раундов (`600` разрешённых тиков).

**Фактически измеренные результаты прогона (`uv run pytest tests/load -s -q`):**
- Одновременных матчей: **`100`** (`ws_connections_total = 200.0`)
- Разрешённых игровых тактов: **`600`** (`0` потерь сообщений, все `200` клиентов получили все `turn.state`)
- SQL-запросов во время разрешения ходов (`before_cursor_execute`): **`0`**
- Запросов к Redis во время разрешения ходов (`execute_command`): **`0`**
- Задержка разрешения хода `turn_resolution_seconds`:
  - **`p50`:** **`7.23 мс`**
  - **`p95`:** **`11.52 мс`** (порог НФТ: `<= 200 мс`)
  - **`max`:** **`12.53 мс`** (порог НФТ: `<= 200 мс`)

**Оптимизации, внесённые по итогам нагрузочного тестирования:**
1. **Пул подключений Redis (`backend/app/infrastructure/redis/client.py`):** при одновременном закрытии `200` сокетов базовый пул `redis.asyncio` исчерпывал лимит соединений (`MaxConnectionsError`). Клиент переведён на `BlockingConnectionPool.from_url(..., decode_responses=True, max_connections=256, timeout=5.0)`, а обработчик закрытия WS в `backend/app/gateway/routers/ws.py` пропускает обращение к `matchmaking_service.handle_disconnect`, если игрок находится в активном матче.
2. **Устранение лишних аллокаций на горячем пути тика:**
   - в `MazeGrid` (`backend/app/modules/game_engine/maze.py`) добавлено кэширование неизменяемых объектов `Position` и `CellDTO` (`_position_cache`, `_cell_dto_cache`);
   - в `WebSocketConnectionManager` (`backend/app/gateway/ws_manager.py`) сериализация `MatchStateDTO` через `model_dump(mode="json")` заменена на прямое формирование словаря `_serialize_match_state` (с тестом эквивалентности формату Pydantic в `test_game_dtos.py`);
   - в `ws.py` переиспользуется `closed_task` между фреймами сокета.
3. **Изоляция генератора WS-нагрузки:** `200` клиентских WS-соединений в `test_100_concurrent_matches.py` вынесены в отдельный OS-процесс (`multiprocessing.get_context("spawn")`), чтобы клиентские корутины не конкурировали с `1`-worker сервером Uvicorn за один `asyncio` event loop и GIL.

### 4.2. Проверка безопасности и контроля доступа

| Механизм защиты | Реализация | Проверка автотестами |
| --- | --- | --- |
| **RBAC (4 роли: `GUEST`, `PLAYER`, `MODERATOR`, `ADMIN`)** | Зависимости `get_current_user` и `require_roles` в `backend/app/gateway/dependencies.py`; `ADMIN` изолирован от игровых роутов (`/api/leaderboard`, `/api/matches/history`, `/api/complaints`) | `test_auth_api.py`, `test_moderation_api.py`, `test_admin_api.py`, `test_e2e_auth_and_rbac.py` |
| **Мгновенный отзыв доступа при блокировке** | `get_current_user` проверяет `status == ACTIVE` и актуальную `role` в PostgreSQL по PK на каждый REST-запрос; `/ws` проверяет статус при подключении (`1008`) | `test_auth_api.py::test_me_token_validation_and_immediate_block_revocation`, `test_e2e_moderation_and_admin.py` |
| **Защита от перебора и раскрытия факта блокировки** | Единая ошибка `401` при неверном пароле (в т.ч. у `BLOCKED`) и несуществующем логине; выравнивание времени через фиктивный хеш Argon2id | `test_auth_service.py`, `test_auth_api.py` |
| **Безопасность тумана войны** | Server-authoritative `FogOfWarService`: клиент получает только `visible_cells` (`O(R²)`) и при старте/реконнекте `discovered_cells`; поля `seed`, `walls`, `maze`, `grid`, `exit_position` отсутствуют | `test_game_dtos.py`, `test_fog_of_war.py`, `test_fog_security_ws.py`, `test_e2e_match_rating_history.py` |
| **Защита от состояний гонки** | Lua-скрипт атомарного подбора пары в Redis (`RedisCacheAndQueueAdapter`), условный `UPDATE ... WHERE status='SUBMITTED' RETURNING id` (`claim_atomic`), `SELECT ... FOR UPDATE` (`save_with_points`) | `test_matchmaking_concurrency.py`, `test_moderation_api.py`, `test_rating_leaderboard_api.py` |
| **Защита от утечки секретов в логах** | `mask_sensitive_data` (рекурсивное редактирование полей `password`, `token`, `jwt`, `authorization`) и `RedactTokenFilter` в `backend/app/core/logging.py`; `access_log off` на `location /ws` в `infra/nginx/nginx.conf` | `test_observability.py`, `test_ws_gateway.py::test_token_never_appears_in_logs_and_metrics_update` |
| **Защита от WS-флуда и больших фреймов** | Лимит `ws_max_message_bytes = 1024`, rate limit `20` сообщений за `1.0 с` (закрытие `1008` с кодом `RATE_LIMITED`) | `test_ws_gateway.py::test_invalid_messages_keep_socket_alive_and_flood_closes_1008` |

---

## 5. Сводка покрытия и непокрытые области

### Что покрыто
- Все обязательные требования **`ФТ-1`–`ФТ-10`**, желательное требование **`ФТ-11`**, все варианты использования **`UC-01`–`UC-20`** и сценарии **`СЦ-01`–`СЦ-14`**.
- Все ключевые НФТ: время разрешения тика `<= 200 мс` при `100` параллельных матчах, обнаружение разрыва связи `<= 5 с` (конфигурация `2 с / 2 с`), таймеры `15 с / 30 с`, безопасность RBAC и тумана войны, контейнеризация, миграции Alembic и метрики Prometheus.
- Полный сквозной путь через публичный шлюз Nginx в изолированном E2E-наборе `e2e/` (регистрация, RBAC, WS-матч до реальной победы по `visible_cells`, лидерборд, история, жалоба, бан модератором, отмена результата и отзыв роли модератора).

### Что не покрыто и почему
- **`ФТ-12` (реплей партии):** не входит в рамки v1 и исключён из реализации.
- **Визуальный рендеринг HTML5 Canvas в реальных браузерах (Chrome / Firefox / Edge):** в автоматических тестах Vitest (`jsdom`) используется детерминированный mock `CanvasRenderingContext2D` и `offscreenCanvas`, так как браузерный движок рендеринга в headless-контейнере CI не поднимается; визуальная вёрстка и графика от `1280×720` проверяются вручную при дымовой проверке в браузере.
- **Физические сетевые сбои ниже уровня WebSocket (потери пакетов, NAT/TCP reset):** моделируются на уровне обрыва/молчания WS-клиента, heartbeat `ping`/`pong` и таймеров `15 с / 30 с`.

---

## 6. Команды запуска тестов

Подробная инструкция по окружению приведена в [README.md](../README.md) и [e2e/README.md](../e2e/README.md):

- **Backend unit (`112`):** `cd backend && uv run pytest tests/unit -q`
- **Backend integration (`68`):** `cd backend && uv run pytest tests/integration -q` *(требуются PostgreSQL 16 и Redis 7 с применённым `alembic upgrade head`)*
- **Backend load (`1`):** `cd backend && uv run pytest tests/load -s -q` *(требуются PostgreSQL 16 и Redis 7)*
- **Frontend (`41`):** `docker run --rm -v "$PWD/frontend:/app" -w /app node:22-alpine sh -c "npm ci && npm run typecheck && npm test -- --run"`
- **E2E (`8`):** `cd e2e && E2E_BASE_URL=http://127.0.0.1 E2E_ADMIN_USERNAME=<admin> E2E_ADMIN_PASSWORD=<password> uv run pytest -v` *(против запущенного стека)*

---

## 7. Журнал использования LLM (Раздел 5 — Тестирование)

| № | Задача | Результат | Использование и доработка |
| --- | --- | --- | --- |
| 1 | Проектирование unit-тестов для игрового движка (`test_maze_generator.py`, `test_turn_resolver.py`, `test_match_timers_and_session.py`) | Предложены каркасы тестов на `pytest` и фейковые часы (`_FakeClock`) для детерминированной проверки таймеров | Доработаны проверки 200 seed на уровень сложности, приоритет победы над 10 пропусками, изоляция рассылки вне `asyncio.Lock` и проверка счётчика `active_matches_total` при старте, завершении и прерывании матча |
| 2 | Подготовка интеграционных тестов конкурентности и безопасности (`test_matchmaking_concurrency.py`, `test_fog_security_ws.py`, `test_moderation_api.py`) | Сгенерированы шаблоны параллельных вызовов `asyncio.gather` и WS-клиента | Самостоятельно усилены проверки утечек `seed`/координат скрытого выхода, атомарности `claim_atomic` и немедленного отзыва JWT при блокировке в PostgreSQL |
| 3 | Разработка нагрузочного теста `test_100_concurrent_matches.py` (`100` матчей / `200` WS-клиентов) | Предложен сценарий параллельного запуска матчей и сбора метрик `/metrics` | Вынесен генератор 200 WS-клиентов в отдельный OS-процесс (`spawn`) во избежание конкуренции за GIL и добавлены перехватчики SQL/Redis для строгого доказательства `0 SQL / 0 Redis` в игровом тике |
| 4 | Формирование изолированного E2E-набора (`e2e/tests/`) и каталога `TC-01`–`TC-24` | Предложена структура 4 тестовых модулей и таблица тест-кейсов | Адаптирована работа строго по публичным HTTP/WS контрактам через `E2E_BASE_URL` (для переиспользования на контуре Staging) и выполнена привязка каждого тест-кейса к реальному тесту в `docs/TRACE.md` |
