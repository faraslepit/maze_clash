import asyncio
import json
import math
import multiprocessing
import socket
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import httpx
import uvicorn
import websockets
from sqlalchemy import event, text

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.domain.enums import DifficultyLevel, UserRole, UserStatus
from app.infrastructure.db.models import UserModel
from app.infrastructure.db.session import get_async_engine, get_session_maker
from app.infrastructure.redis.client import create_redis_client
from app.main import create_app


def _build_isolated_test_redis_url() -> str:
    settings = get_settings()
    parts = urlsplit(settings.redis_url)
    working_db = parts.path.lstrip("/") or "0"
    if str(settings.redis_test_db) == working_db:
        raise RuntimeError(
            f"redis_test_db ({settings.redis_test_db}) must differ from working DB ({working_db})"
        )
    return urlunsplit(
        (parts.scheme, parts.netloc, f"/{settings.redis_test_db}", parts.query, parts.fragment)
    )


def _percentile(sorted_values: list[float], p: float) -> float:
    if not sorted_values:
        raise ValueError("sorted_values must be non-empty")
    idx = min(len(sorted_values) - 1, max(0, math.ceil(p * len(sorted_values)) - 1))
    return sorted_values[idx]


async def _recv_until_types(
    ws: Any,
    required_types: set[str],
    *,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()
    deadline = time.monotonic() + timeout
    while not required_types.issubset(seen):
        remaining = max(0.05, deadline - time.monotonic())
        raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
        msg = json.loads(raw)
        if msg.get("type") == "ping":
            await ws.send('{"type":"pong","payload":{}}')
            continue
        collected.append(msg)
        seen.add(str(msg.get("type")))
    return collected


async def _run_200_clients_async(
    ws_url: str,
    tokens: list[str],
    pair_levels: list[str],
    turns_per_match: int,
    ready_queue: Any,
    start_event: Any,
    done_queue: Any,
    close_event: Any,
) -> None:
    directions = ("RIGHT", "DOWN", "LEFT", "UP")
    player_count = len(tokens)

    async def _connect(tok: str) -> Any:
        return await websockets.connect(f"{ws_url}?token={tok}", open_timeout=15.0)

    sockets = await asyncio.gather(*(_connect(t) for t in tokens))
    try:

        async def _send_queue_join(ws: Any, level_value: str) -> None:
            await ws.send(json.dumps({"type": "queue.join", "payload": {"level": level_value}}))

        await asyncio.gather(
            *(_send_queue_join(sockets[idx], pair_levels[idx // 2]) for idx in range(player_count))
        )

        start_batches = await asyncio.gather(
            *(_recv_until_types(ws, {"match.started"}, timeout=20.0) for ws in sockets)
        )
        match_ids = [
            next(m for m in batch if m["type"] == "match.started")["payload"]["match_id"]
            for batch in start_batches
        ]
        ready_queue.put({"status": "matched", "match_ids": match_ids})

        started = await asyncio.to_thread(start_event.wait, 30.0)
        if not started:
            raise TimeoutError("Timed out waiting for start_event from coordinator")

        for turn_idx in range(turns_per_match):
            direction = directions[turn_idx % len(directions)]
            expected_turn_number = turn_idx + 2

            async def _play_turn(ws: Any, mid: str, move_dir: str) -> int:
                await ws.send(
                    json.dumps(
                        {
                            "type": "turn.move",
                            "payload": {"match_id": mid, "direction": move_dir},
                        }
                    )
                )
                events = await _recv_until_types(ws, {"turn.accepted", "turn.state"}, timeout=15.0)
                state_msg = next(m for m in events if m["type"] == "turn.state")
                return int(state_msg["payload"]["state"]["turn_number"])

            turn_numbers = await asyncio.gather(
                *(
                    _play_turn(sockets[idx], match_ids[idx], direction)
                    for idx in range(player_count)
                )
            )
            if not all(tn == expected_turn_number for tn in turn_numbers):
                raise AssertionError(
                    f"Turn number mismatch on round {turn_idx}: expected {expected_turn_number}"
                )

        done_queue.put({"status": "turns_done"})
        await asyncio.to_thread(close_event.wait, 30.0)
    finally:
        await asyncio.gather(*(ws.close() for ws in sockets), return_exceptions=True)


def _load_client_worker_entry(
    ws_url: str,
    tokens: list[str],
    pair_levels: list[str],
    turns_per_match: int,
    ready_queue: Any,
    start_event: Any,
    done_queue: Any,
    close_event: Any,
) -> None:
    """Run all 200 WebSocket load clients in an isolated OS process & event loop."""
    try:
        asyncio.run(
            _run_200_clients_async(
                ws_url=ws_url,
                tokens=tokens,
                pair_levels=pair_levels,
                turns_per_match=turns_per_match,
                ready_queue=ready_queue,
                start_event=start_event,
                done_queue=done_queue,
                close_event=close_event,
            )
        )
    except Exception as exc:  # noqa: BLE001
        ready_queue.put({"status": "error", "error": repr(exc)})
        done_queue.put({"status": "error", "error": repr(exc)})


@asynccontextmanager
async def _running_load_server() -> AsyncIterator[dict[str, Any]]:
    base = get_settings()
    key_prefix = f"test_load_{uuid4().hex[:12]}"
    test_redis_url = _build_isolated_test_redis_url()

    settings_data = base.model_dump()
    settings_data.update(
        {
            "log_level": "WARNING",
            "redis_url": test_redis_url,
            "redis_key_prefix": key_prefix,
            "ws_heartbeat_interval_sec": 5.0,
            "ws_heartbeat_timeout_sec": 5.0,
            "ws_send_timeout_sec": 2.0,
            "match_turn_timeout_sec": 30.0,
            "match_reconnect_timeout_sec": 30.0,
        }
    )
    test_settings = Settings.model_validate(settings_data)
    app = create_app(settings=test_settings)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(512)
    port = sock.getsockname()[1]

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    serve_task = asyncio.create_task(server.serve(sockets=[sock]))

    for _ in range(150):
        if server.started:
            break
        await asyncio.sleep(0.02)
    assert server.started

    created_user_ids: list[UUID] = []
    cleanup_redis = create_redis_client(test_redis_url)
    try:
        yield {
            "app": app,
            "base_http_url": f"http://127.0.0.1:{port}",
            "ws_url": f"ws://127.0.0.1:{port}/ws",
            "session_maker": app.state.db_session_maker,
            "created_user_ids": created_user_ids,
        }
    finally:
        server.should_exit = True
        await serve_task
        sock.close()

        keys = [k async for k in cleanup_redis.scan_iter(match=f"{key_prefix}:*")]
        if keys:
            await cleanup_redis.delete(*keys)
        await cleanup_redis.aclose()

        if created_user_ids:
            engine = get_async_engine()
            maker = get_session_maker(engine)
            async with maker() as cleanup:
                await cleanup.execute(
                    text(
                        "DELETE FROM matches "
                        "WHERE player1_id = ANY(:uids) OR player2_id = ANY(:uids)"
                    ),
                    {"uids": created_user_ids},
                )
                await cleanup.execute(
                    text("DELETE FROM users WHERE id = ANY(:uids)"),
                    {"uids": created_user_ids},
                )
                await cleanup.commit()
            await engine.dispose()


async def test_100_concurrent_matches_under_200ms_and_zero_sql_redis_in_ticks() -> None:
    match_count = 100
    player_count = match_count * 2
    turns_per_match = 6
    expected_ticks = match_count * turns_per_match

    async with _running_load_server() as env:
        app = env["app"]
        ws_url = env["ws_url"]
        base_http_url = env["base_http_url"]
        session_maker = env["session_maker"]
        created_ids: list[UUID] = env["created_user_ids"]

        # Record exact turn_resolution_seconds samples alongside Prometheus histogram
        observed_durations: list[float] = []
        orig_observer = app.state.game_session_manager._turn_duration_observer

        def _capture_duration(seconds: float) -> None:
            observed_durations.append(seconds)
            if orig_observer is not None:
                orig_observer(seconds)

        app.state.game_session_manager._turn_duration_observer = _capture_duration

        # Bulk-insert 200 active players and issue valid JWTs
        run_tag = uuid4().hex[:6]
        users = [
            UserModel(
                id=uuid4(),
                username=f"ld_{run_tag}_{idx:03d}",
                password_hash="argon2id$load_test",
                role=UserRole.PLAYER.value,
                status=UserStatus.ACTIVE.value,
                total_points=0,
            )
            for idx in range(player_count)
        ]
        async with session_maker() as db_sess:
            db_sess.add_all(users)
            await db_sess.commit()
        created_ids.extend(u.id for u in users)
        tokens = [create_access_token(u.id, UserRole.PLAYER) for u in users]

        pair_levels: list[str] = [
            (
                DifficultyLevel.EASY.value
                if i < 34
                else DifficultyLevel.MEDIUM.value
                if i < 67
                else DifficultyLevel.HARD.value
            )
            for i in range(match_count)
        ]

        # Run the 200 WS load-generator clients in an isolated OS process so they never
        # contend with the 1-worker Uvicorn server for the same GIL or asyncio event loop.
        mp_ctx = multiprocessing.get_context("spawn")
        ready_queue = mp_ctx.Queue()
        done_queue = mp_ctx.Queue()
        start_event = mp_ctx.Event()
        close_event = mp_ctx.Event()

        worker = mp_ctx.Process(
            target=_load_client_worker_entry,
            args=(
                ws_url,
                tokens,
                pair_levels,
                turns_per_match,
                ready_queue,
                start_event,
                done_queue,
                close_event,
            ),
            daemon=True,
        )
        worker.start()

        try:
            ready_msg = await asyncio.to_thread(ready_queue.get, True, 45.0)
            assert ready_msg.get("status") == "matched", f"Client worker setup failed: {ready_msg}"
            match_ids: list[str] = ready_msg["match_ids"]
            assert len(set(match_ids)) == match_count
            assert len(app.state.game_session_manager.active_matches) == match_count
            assert app.state.ws_manager.active_connections_count() == player_count

            # Instrument SQL & Redis strictly before the concurrent turn resolution burst
            sql_count = 0
            redis_count = 0

            @event.listens_for(app.state.db_engine.sync_engine, "before_cursor_execute")
            def _count_sql(*_args: Any, **_kwargs: Any) -> None:
                nonlocal sql_count
                sql_count += 1

            orig_exec = app.state.redis_client.execute_command

            async def _counting_redis(*args: Any, **kwargs: Any) -> Any:
                nonlocal redis_count
                redis_count += 1
                return await orig_exec(*args, **kwargs)

            app.state.redis_client.execute_command = _counting_redis

            try:
                start_event.set()
                done_msg = await asyncio.to_thread(done_queue.get, True, 45.0)
                assert done_msg.get("status") == "turns_done", f"Turn burst failed: {done_msg}"
                assert sql_count == 0, f"Expected 0 SQL queries during ticks, got {sql_count}"
                assert redis_count == 0, f"Expected 0 Redis calls during ticks, got {redis_count}"
            finally:
                event.remove(app.state.db_engine.sync_engine, "before_cursor_execute", _count_sql)
                app.state.redis_client.execute_command = orig_exec

            # Verify /metrics reports turn_resolution_seconds and ws_connections_total
            async with httpx.AsyncClient(base_url=base_http_url) as http_client:
                metrics_resp = await http_client.get("/metrics")
                assert metrics_resp.status_code == 200
                metrics_text = metrics_resp.text
                assert "turn_resolution_seconds_count" in metrics_text
                assert "ws_connections_total 200.0" in metrics_text

            assert len(observed_durations) == expected_ticks
            sorted_durs = sorted(observed_durations)
            p50_sec = _percentile(sorted_durs, 0.50)
            p95_sec = _percentile(sorted_durs, 0.95)
            max_sec = sorted_durs[-1]

            print(
                f"\nLOAD_TEST_REPORT: matches={match_count} ws_clients={player_count} "
                f"ticks={len(sorted_durs)} p50={p50_sec * 1000:.2f}ms "
                f"p95={p95_sec * 1000:.2f}ms max={max_sec * 1000:.2f}ms "
                f"sql_in_ticks={sql_count} redis_in_ticks={redis_count}"
            )

            assert p95_sec <= 0.2, f"p95 turn resolution exceeded 200ms: {p95_sec:.4f}s"
            assert max_sec <= 0.2, f"max turn resolution exceeded 200ms: {max_sec:.4f}s"
        finally:
            close_event.set()
            start_event.set()
            await asyncio.to_thread(worker.join, 15.0)
            if worker.is_alive():
                worker.terminate()
                await asyncio.to_thread(worker.join, 5.0)
            for _ in range(50):
                if app.state.ws_manager.active_connections_count() == 0:
                    break
                await asyncio.sleep(0.02)
            # Allow all 200 WS finally-blocks (matchmaking/game disconnect) to finish before shutdown.
            await asyncio.sleep(0.35)
