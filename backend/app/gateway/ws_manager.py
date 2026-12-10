import asyncio
import json
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import structlog
from fastapi import WebSocket

from app.core.metrics import WS_CONNECTIONS_TOTAL
from app.modules.game_engine.dto import CellDTO, MatchStateDTO, PlayerOutcome
from app.modules.game_engine.ports import IMatchNotifier

logger = structlog.get_logger(__name__)

_PING_PAYLOAD_JSON = '{"type":"ping","payload":{}}'


def _serialize_cell(cell: CellDTO) -> dict[str, Any]:
    return {
        "x": cell.x,
        "y": cell.y,
        "wall_up": cell.wall_up,
        "wall_down": cell.wall_down,
        "wall_left": cell.wall_left,
        "wall_right": cell.wall_right,
        "is_exit": cell.is_exit,
    }


def _serialize_match_state(state: MatchStateDTO) -> dict[str, Any]:
    """Fast direct dict serialization matching MatchStateDTO.model_dump(mode='json')."""
    return {
        "match_id": str(state.match_id),
        "position": {"x": state.position.x, "y": state.position.y},
        "opponent_pos": (
            None
            if state.opponent_pos is None
            else {"x": state.opponent_pos.x, "y": state.opponent_pos.y}
        ),
        "visible_cells": [_serialize_cell(cell) for cell in state.visible_cells],
        "discovered_cells": (
            None
            if state.discovered_cells is None
            else [_serialize_cell(cell) for cell in state.discovered_cells]
        ),
        "maze_width": state.maze_width,
        "maze_height": state.maze_height,
        "vision_radius": state.vision_radius,
        "turn_number": state.turn_number,
        "turn_deadline_utc": state.turn_deadline_utc.astimezone(UTC)
        .isoformat()
        .replace("+00:00", "Z"),
        "waiting_for_opponent": state.waiting_for_opponent,
        "status": state.status.value,
    }


@dataclass
class ConnectionEntry:
    """State tracked for a single active WebSocket connection."""

    connection_id: UUID
    user_id: UUID
    websocket: WebSocket
    last_seen: float
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    activity_event: asyncio.Event = field(default_factory=asyncio.Event)
    closed_event: asyncio.Event = field(default_factory=asyncio.Event)
    heartbeat_task: asyncio.Task[None] | None = None
    rate_timestamps: deque[float] = field(default_factory=deque)


class WebSocketConnectionManager(IMatchNotifier):
    """Registry, heartbeat monitor, and IMatchNotifier implementation for WS clients."""

    def __init__(
        self,
        *,
        heartbeat_interval_sec: float = 2.0,
        heartbeat_timeout_sec: float = 2.0,
        send_timeout_sec: float = 2.0,
        time_source: Callable[[], float] = time.monotonic,
    ) -> None:
        self._heartbeat_interval_sec = heartbeat_interval_sec
        self._heartbeat_timeout_sec = heartbeat_timeout_sec
        self._send_timeout_sec = send_timeout_sec
        self._time_source = time_source
        self._connections: dict[UUID, ConnectionEntry] = {}

    def is_connected(self, user_id: UUID) -> bool:
        """Return True iff user_id currently holds an active registered WebSocket."""
        return user_id in self._connections

    def active_connections_count(self) -> int:
        """Return the number of currently registered active WebSocket connections."""
        return len(self._connections)

    async def register(self, user_id: UUID, websocket: WebSocket) -> ConnectionEntry:
        """Register a new connection, closing any prior socket for user_id with code 4000."""
        old_entry = self._connections.get(user_id)
        new_entry = ConnectionEntry(
            connection_id=uuid4(),
            user_id=user_id,
            websocket=websocket,
            last_seen=self._time_source(),
        )
        self._connections[user_id] = new_entry
        WS_CONNECTIONS_TOTAL.set(len(self._connections))
        new_entry.heartbeat_task = asyncio.create_task(self._heartbeat_loop(new_entry))

        if old_entry is not None:
            if old_entry.heartbeat_task is not None and not old_entry.heartbeat_task.done():
                old_entry.heartbeat_task.cancel()
            old_entry.closed_event.set()
            await self._safe_close(old_entry.websocket, code=4000, reason="replaced")
            logger.info("ws_connection_replaced", user_id=str(user_id))
        else:
            logger.info("ws_connected", user_id=str(user_id))

        return new_entry

    async def unregister(self, user_id: UUID, connection_id: UUID) -> bool:
        """Unregister connection_id if it is still the active entry for user_id."""
        current = self._connections.get(user_id)
        if current is None or current.connection_id != connection_id:
            return False

        self._connections.pop(user_id, None)
        WS_CONNECTIONS_TOTAL.set(len(self._connections))
        current.closed_event.set()

        task = current.heartbeat_task
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        logger.info("ws_disconnected", user_id=str(user_id))
        return True

    def mark_activity(self, entry: ConnectionEntry) -> None:
        """Record incoming client activity so heartbeat knows the connection is alive."""
        entry.last_seen = self._time_source()
        entry.activity_event.set()

    async def close_all(
        self,
        *,
        code: int = 1001,
        reason: str = "Server shutting down",
    ) -> None:
        """Close every active WebSocket connection gracefully during server shutdown."""
        entries = list(self._connections.values())
        self._connections.clear()
        WS_CONNECTIONS_TOTAL.set(0)

        tasks: list[asyncio.Task[None]] = []
        for entry in entries:
            entry.closed_event.set()
            if (
                entry.heartbeat_task is not None
                and not entry.heartbeat_task.done()
                and entry.heartbeat_task is not asyncio.current_task()
            ):
                entry.heartbeat_task.cancel()
                tasks.append(entry.heartbeat_task)

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if entries:
            await asyncio.gather(
                *(self._safe_close(entry.websocket, code=code, reason=reason) for entry in entries),
                return_exceptions=True,
            )

    async def send_event(
        self,
        user_id: UUID,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        """Serialize and send a JSON event envelope to user_id without raising on failure."""
        serialized = json.dumps({"type": event_type, "payload": payload}, separators=(",", ":"))
        await self._send_one(user_id, serialized, event_type)

    async def send_match_started(self, user_id: UUID, state: MatchStateDTO) -> None:
        await self.send_event(
            user_id,
            "match.started",
            {
                "match_id": str(state.match_id),
                "state": _serialize_match_state(state),
            },
        )

    async def send_turn_accepted(self, user_id: UUID, match_id: UUID) -> None:
        await self.send_event(
            user_id,
            "turn.accepted",
            {"match_id": str(match_id)},
        )

    async def send_turn_state(self, user_id: UUID, state: MatchStateDTO) -> None:
        await self.send_event(
            user_id,
            "turn.state",
            {
                "match_id": str(state.match_id),
                "state": _serialize_match_state(state),
            },
        )

    async def send_player_disconnected(
        self,
        user_id: UUID,
        match_id: UUID,
        reconnect_deadline_utc: datetime,
    ) -> None:
        await self.send_event(
            user_id,
            "player.disconnected",
            {
                "match_id": str(match_id),
                "reconnect_deadline_utc": reconnect_deadline_utc.astimezone(UTC).isoformat(),
            },
        )

    async def send_player_reconnected(self, user_id: UUID, state: MatchStateDTO) -> None:
        await self.send_event(
            user_id,
            "player.reconnected",
            {
                "match_id": str(state.match_id),
                "state": _serialize_match_state(state),
            },
        )

    async def send_match_finished(
        self,
        user_id: UUID,
        match_id: UUID,
        outcome: PlayerOutcome,
        points_delta: int,
    ) -> None:
        await self.send_event(
            user_id,
            "match.finished",
            {
                "match_id": str(match_id),
                "outcome": outcome.value,
                "points_delta": points_delta,
            },
        )

    async def send_error(self, user_id: UUID, code: str, message: str) -> None:
        await self.send_event(
            user_id,
            "error",
            {"code": code, "message": message},
        )

    async def _send_to_users(
        self,
        targets: Sequence[tuple[UUID, str]],
        event_type: str,
    ) -> None:
        await asyncio.gather(
            *(self._send_one(uid, text, event_type) for uid, text in targets),
            return_exceptions=True,
        )

    async def _send_one(self, user_id: UUID, serialized: str, event_type: str) -> None:
        entry = self._connections.get(user_id)
        if entry is None:
            logger.warning(
                "ws_recipient_not_connected",
                user_id=str(user_id),
                ws_event=event_type,
            )
            return
        await self._send_entry(entry, serialized, event_type)

    async def _send_entry(
        self,
        entry: ConnectionEntry,
        serialized: str,
        event_type: str,
    ) -> bool:
        try:
            async with entry.send_lock:
                await asyncio.wait_for(
                    entry.websocket.send_text(serialized),
                    timeout=self._send_timeout_sec,
                )
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "ws_send_failed",
                user_id=str(entry.user_id),
                ws_event=event_type,
                exc_type=type(exc).__name__,
            )
            return False

    async def _heartbeat_loop(self, entry: ConnectionEntry) -> None:
        try:
            while self._connections.get(entry.user_id) is entry:
                await asyncio.sleep(self._heartbeat_interval_sec)
                if self._connections.get(entry.user_id) is not entry:
                    return

                ping_sent_at = self._time_source()
                entry.activity_event.clear()
                sent = await self._send_entry(entry, _PING_PAYLOAD_JSON, "ping")
                if not sent:
                    await self._expire_connection(entry, reason="heartbeat send failed")
                    return

                try:
                    await asyncio.wait_for(
                        entry.activity_event.wait(),
                        timeout=self._heartbeat_timeout_sec,
                    )
                except TimeoutError:
                    if (
                        self._connections.get(entry.user_id) is entry
                        and entry.last_seen <= ping_sent_at
                    ):
                        await self._expire_connection(entry, reason="heartbeat timeout")
                        return
        except asyncio.CancelledError:
            return

    async def _expire_connection(self, entry: ConnectionEntry, *, reason: str) -> None:
        entry.closed_event.set()
        await self._safe_close(entry.websocket, code=1001, reason=reason)
        logger.info("ws_heartbeat_timeout", user_id=str(entry.user_id))

    async def _safe_close(
        self,
        websocket: WebSocket,
        *,
        code: int,
        reason: str,
    ) -> None:
        try:
            await asyncio.wait_for(
                websocket.close(code=code, reason=reason),
                timeout=self._send_timeout_sec,
            )
        except Exception:  # noqa: BLE001
            return
