# WebSocket-контракт (`/ws?token=<JWT>`) — Maze Clash

## 1. Базовая таблица 4 (`architecture.pdf`, раздел 3.2.3)

| Тип события (`type`) | Направление | Ключевые поля `payload` и назначение |
| --- | --- | --- |
| `queue.join` / `queue.leave` | `Client -> Server` | `{level: 'easy' \| 'medium' \| 'hard'}` — вход в очередь или отмена поиска (`UC-03`). |
| `match.started` | `Server -> Client` | `{match_id, state: MatchStateDTO}` — пара найдена, стартовая позиция и видимая зона (`UC-04`). |
| `turn.move` | `Client -> Server` | `{match_id, direction: 'UP' \| 'DOWN' \| 'LEFT' \| 'RIGHT'}` — отправка хода (`UC-05`). |
| `turn.accepted` | `Server -> Client` | `{match_id}` — подтверждение приёма хода, статус «ожидание соперника». |
| `turn.state` | `Server -> Client` | `{match_id, state: MatchStateDTO}` — обновлённая позиция, видимая зона и `turn_deadline_utc` (`UC-06`, `UC-08`). |
| `player.disconnected` | `Server -> Client` | `{match_id, reconnect_deadline_utc}` — матч на паузе, отсчёт 30 с (`UC-09`). |
| `player.reconnected` | `Server -> Client` | `{match_id, state: MatchStateDTO}` — восстановление открытых клеток и продолжение (`UC-09`). |
| `match.finished` | `Server -> Client` | `{match_id, outcome, points_delta}` — итог матча и начисленные очки (`UC-10`). |

---

## 2. Расширения и допущения реализации (допущения №4, №21, №22)

### 2.1. Дополнительные события (допущения №4 и шаг 4.2)
- `queue.joined` (`Server -> Client`): `{level}` — подтверждение постановки в очередь (`СЦ-03` А1).
- `queue.left` (`Server -> Client`): `{reason}` — подтверждение отмены поиска (`СЦ-03` А2).
- `error` (`Server -> Client`): `{code, message}` — унифицированная ошибка по WebSocket (`ALREADY_IN_QUEUE`, `ALREADY_IN_MATCH`, `INVALID_LEVEL`, `USER_BLOCKED`, `MATCH_PAUSED`, `TURN_ALREADY_SUBMITTED`, `TURN_EXPIRED`, `NOT_IN_MATCH`, `INVALID_DIRECTION`, `FORBIDDEN_ROLE`, `INVALID_MESSAGE`, `MATCH_START_FAILED`, `RATE_LIMITED`).
- `ping` (`Server -> Client`): `{}` — служебный heartbeat-запрос сервера (интервал `2 с` по умолчанию, шаг 4.2).
- `pong` (`Client -> Server`): `{}` — служебный heartbeat-ответ клиента (любое валидное входящее сообщение также обновляет время последней активности; при отсутствии активности в течение `2 с` после `ping` соединение закрывается сервером с кодом `1001`, что даёт обнаружение обрыва не позднее `4 с <= 5 с`).

### 2.2. Поля `MatchStateDTO`, `CellDTO` и `turn.move`
- По рис. 5 `architecture.pdf` в `MatchStateDTO` входят: `match_id`, `position`, `opponent_pos` (`Position | None`), `visible_cells`, `turn_deadline_utc`, `status`.
- Дополнительно по допущению №4 добавлены поля:
  - `maze_width: int`, `maze_height: int`, `vision_radius: int` (для отображения радиуса видимости на экране без дополнительных действий);
  - `turn_number: int`, `waiting_for_opponent: bool`;
  - `discovered_cells: list[CellDTO] | None` (заполняется при `match.started` и `player.reconnected` для восстановления памяти карты по `UC-08`/`UC-09`).
- `CellDTO` (допущение №21): `{x, y, wall_up, wall_down, wall_left, wall_right, is_exit}`. Отдельное поле `exit_position` в `MatchStateDTO` отсутствует: игрок узнаёт о выходе только при его попадании в `visible_cells` или `discovered_cells`.
- **Валидация `turn.move` в WS-слое (шаг 4.2):** движок использует `MoveCommandDTO {direction}`, а WS-шлюз принимает отдельную схему payload `{match_id, direction}` (табл. 4) и проверяет, что `match_id` совпадает с активным матчем игрока (иначе отправляет событие `error` с кодом `NOT_IN_MATCH`).

### 2.3. Персональный формат `match.finished` (`outcome` и `points_delta`)
- Событие `match.finished` (`{match_id, outcome, points_delta}`) отправляется **каждому игроку индивидуально с его точки зрения**:
  - `points_delta` — начисленные конкретному получателю очки за матч (`+3` при победе/техпобеде, `+1` при ничьей, `0` при поражении/прерывании);
  - `outcome` — значение `PlayerOutcome` (`WIN`, `LOSS`, `DRAW`, `TECH_WIN`, `TECH_LOSS`, `ABORTED`) для данного получателя (допущение №23). Доменный `winner_id` передаётся только во внутреннем порту `IMatchLifecycleHandler.on_match_finished`.
