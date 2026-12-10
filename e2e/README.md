# Maze Clash — End-to-End (E2E) Test Suite

Изолированный набор сквозных тестов (`e2e/`) против **уже запущенного** окружения Maze Clash (через публичный HTTP/WS шлюз Nginx).

Тесты не поднимают backend, PostgreSQL или Redis самостоятельно и не входят в Docker-образы приложения.

## Переменные окружения

- `E2E_BASE_URL` — базовый URL приложения (по умолчанию `http://127.0.0.1`, для Staging например `http://127.0.0.1:8081`). WebSocket-адрес (`ws://` / `wss://` + `/ws?token=...`) вычисляется автоматически.
- `E2E_ADMIN_USERNAME` — логин администратора (обязателен для `test_e2e_moderation_and_admin.py` и RBAC-проверок роли `ADMIN`).
- `E2E_ADMIN_PASSWORD` — пароль администратора.
- `E2E_METRICS_URL` — опциональный URL метрик Prometheus (например `http://127.0.0.1:8000/metrics`).

## Запуск одной командой

```bash
cd e2e && E2E_BASE_URL=http://127.0.0.1 E2E_ADMIN_USERNAME=<admin> E2E_ADMIN_PASSWORD=<password> uv run pytest -v
```
