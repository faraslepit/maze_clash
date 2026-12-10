import asyncio
import json
import time
from typing import Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Query, WebSocket
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.domain.entities import User
from app.domain.enums import Direction, MatchStatus, UserStatus
from app.domain.exceptions import UnauthorizedError
from app.gateway.ws_manager import ConnectionEntry, WebSocketConnectionManager
from app.infrastructure.db.repositories import SQLAlchemyUserRepository
from app.modules.game_engine.manager import GameSessionManager
from app.modules.game_engine.session import GameEngineError
from app.modules.matchmaking.service import MatchmakingError, MatchmakingService

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["ws"])


class WsIncomingEnvelope(BaseModel):
    """Envelope schema for all Client -> Server WebSocket JSON messages."""

    model_config = ConfigDict(extra="forbid")

    type: str = Field(..., min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)


class QueueJoinPayload(BaseModel):
    """Payload schema for 'queue.join'."""

    model_config = ConfigDict(extra="forbid")

    level: str


class QueueLeavePayload(BaseModel):
    """Payload schema for 'queue.leave'."""

    model_config = ConfigDict(extra="ignore")


class PongPayload(BaseModel):
    """Payload schema for 'pong'."""

    model_config = ConfigDict(extra="ignore")


class TurnMovePayload(BaseModel):
    """Payload schema for 'turn.move' (Table 4)."""

    model_config = ConfigDict(extra="forbid")

    match_id: UUID
    direction: str


async def _reject_ws(websocket: WebSocket, reason: str) -> None:
    try:
        await websocket.accept()
        await websocket.close(code=1008, reason=reason)
    except Exception:  # noqa: BLE001
        return


async def _load_user_by_id(
    session_maker: async_sessionmaker[AsyncSession],
    user_id: UUID,
) -> User | None:
    async with session_maker() as session:
        return await SQLAlchemyUserRepository(session).get_by_id(user_id)


async def _authenticate_ws(
    websocket: WebSocket,
    token: str | None,
    session_maker: async_sessionmaker[AsyncSession],
    game_session_manager: GameSessionManager,
) -> User | None:
    if not token:
        await _reject_ws(websocket, "Missing authentication token")
        return None

    try:
        token_payload = decode_access_token(token)
    except UnauthorizedError:
        await _reject_ws(websocket, "Invalid or expired token")
        return None

    user = await _load_user_by_id(session_maker, token_payload.user_id)
    if user is None:
        await _reject_ws(websocket, "User not found")
        return None

    if user.status != UserStatus.ACTIVE and not game_session_manager.is_in_match(user.id):
        await _reject_ws(websocket, "Account is blocked")
        return None

    return user


async def _sync_active_match_on_connect(
    user_id: UUID,
    game_session_manager: GameSessionManager,
    ws_manager: WebSocketConnectionManager,
) -> None:
    session = game_session_manager.get_session_for_user(user_id)
    if session is None:
        return
    if session.status == MatchStatus.PAUSED:
        await game_session_manager.handle_reconnect(user_id)
    else:
        state = await game_session_manager.get_state_for(user_id, include_discovered=True)
        await ws_manager.send_player_reconnected(user_id, state)


async def _handle_message(
    *,
    raw_obj: Any,
    user_id: UUID,
    session_maker: async_sessionmaker[AsyncSession],
    ws_manager: WebSocketConnectionManager,
    matchmaking_service: MatchmakingService,
    game_session_manager: GameSessionManager,
) -> bool:
    """Validate and route a decoded JSON message; return False if connection must close."""
    if not isinstance(raw_obj, dict):
        await ws_manager.send_error(
            user_id, "INVALID_MESSAGE", "Сообщение должно быть JSON-объектом"
        )
        return True

    try:
        envelope = WsIncomingEnvelope.model_validate(raw_obj)
    except ValidationError:
        await ws_manager.send_error(user_id, "INVALID_MESSAGE", "Некорректный формат сообщения")
        return True

    if envelope.type == "pong":
        try:
            PongPayload.model_validate(envelope.payload)
        except ValidationError:
            await ws_manager.send_error(user_id, "INVALID_MESSAGE", "Некорректный payload для pong")
        return True

    if envelope.type == "queue.join":
        try:
            join_payload = QueueJoinPayload.model_validate(envelope.payload)
        except ValidationError:
            await ws_manager.send_error(
                user_id, "INVALID_MESSAGE", "Некорректный payload для queue.join"
            )
            return True

        fresh_user = await _load_user_by_id(session_maker, user_id)
        if fresh_user is None:
            await ws_manager.send_error(user_id, "USER_BLOCKED", "Пользователь не найден")
            return False

        try:
            result = await matchmaking_service.join_queue(fresh_user, join_payload.level)
        except MatchmakingError as exc:
            await ws_manager.send_error(user_id, exc.code, exc.message)
            return True

        if result.event is not None:
            await ws_manager.send_event(
                user_id,
                result.event.type,
                result.event.payload.model_dump(mode="json"),
            )
        return True

    if envelope.type == "queue.leave":
        try:
            QueueLeavePayload.model_validate(envelope.payload)
        except ValidationError:
            await ws_manager.send_error(
                user_id, "INVALID_MESSAGE", "Некорректный payload для queue.leave"
            )
            return True

        leave_result = await matchmaking_service.leave_queue(user_id)
        if leave_result.event is not None:
            await ws_manager.send_event(
                user_id,
                leave_result.event.type,
                leave_result.event.payload.model_dump(mode="json"),
            )
        return True

    if envelope.type == "turn.move":
        try:
            move_payload = TurnMovePayload.model_validate(envelope.payload)
        except ValidationError:
            await ws_manager.send_error(
                user_id, "INVALID_MESSAGE", "Некорректный payload для turn.move"
            )
            return True

        try:
            direction = Direction(move_payload.direction)
        except ValueError:
            await ws_manager.send_error(
                user_id, "INVALID_DIRECTION", "Недопустимое направление движения"
            )
            return True

        try:
            await game_session_manager.submit_move(
                user_id,
                direction,
                match_id=move_payload.match_id,
            )
        except GameEngineError as exc:
            await ws_manager.send_error(user_id, exc.code, exc.message)
        return True

    await ws_manager.send_error(user_id, "INVALID_MESSAGE", "Неизвестный тип сообщения")
    return True


async def _close_policy_violation(websocket: WebSocket, reason: str) -> None:
    try:
        await websocket.close(code=1008, reason=reason)
    except Exception:  # noqa: BLE001
        return


def _check_rate_limit(entry: ConnectionEntry, max_messages: int, window_sec: float) -> bool:
    now = time.monotonic()
    cutoff = now - window_sec
    while entry.rate_timestamps and entry.rate_timestamps[0] < cutoff:
        entry.rate_timestamps.popleft()
    if len(entry.rate_timestamps) >= max_messages:
        return False
    entry.rate_timestamps.append(now)
    return True


@router.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    token: str | None = Query(default=None),
) -> None:
    """Full-duplex WebSocket endpoint (/ws?token=<JWT>) for matchmaking and gameplay."""
    state = websocket.app.state
    session_maker: async_sessionmaker[AsyncSession] = state.db_session_maker
    ws_manager: WebSocketConnectionManager = state.ws_manager
    game_session_manager: GameSessionManager = state.game_session_manager
    matchmaking_service: MatchmakingService = state.matchmaking_service
    settings = getattr(state, "settings", None) or get_settings()

    user = await _authenticate_ws(websocket, token, session_maker, game_session_manager)
    if user is None:
        return

    await websocket.accept()
    entry = await ws_manager.register(user.id, websocket)

    closed_task: asyncio.Task[bool] | None = None
    try:
        await _sync_active_match_on_connect(user.id, game_session_manager, ws_manager)
        closed_task = asyncio.create_task(entry.closed_event.wait())

        while not entry.closed_event.is_set():
            receive_task = asyncio.create_task(websocket.receive())
            done, _ = await asyncio.wait(
                {receive_task, closed_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if closed_task in done or entry.closed_event.is_set():
                if not receive_task.done():
                    receive_task.cancel()
                    await asyncio.gather(receive_task, return_exceptions=True)
                break

            message = receive_task.result()
            if message.get("type") == "websocket.disconnect":
                break

            if not _check_rate_limit(
                entry,
                settings.ws_rate_limit_max_messages,
                settings.ws_rate_limit_window_sec,
            ):
                await ws_manager.send_error(
                    user.id,
                    "RATE_LIMITED",
                    "Превышен лимит частоты сообщений",
                )
                await _close_policy_violation(websocket, "Rate limit exceeded")
                break

            ws_manager.mark_activity(entry)

            raw_text = message.get("text")
            if not isinstance(raw_text, str):
                await ws_manager.send_error(
                    user.id,
                    "INVALID_MESSAGE",
                    "Поддерживаются только текстовые JSON-сообщения",
                )
                continue

            if len(raw_text.encode("utf-8")) > settings.ws_max_message_bytes:
                await ws_manager.send_error(
                    user.id,
                    "INVALID_MESSAGE",
                    "Превышен максимальный размер сообщения",
                )
                continue

            try:
                raw_obj = json.loads(raw_text)
            except json.JSONDecodeError:
                await ws_manager.send_error(user.id, "INVALID_MESSAGE", "Некорректный JSON")
                continue

            keep_open = await _handle_message(
                raw_obj=raw_obj,
                user_id=user.id,
                session_maker=session_maker,
                ws_manager=ws_manager,
                matchmaking_service=matchmaking_service,
                game_session_manager=game_session_manager,
            )
            if not keep_open:
                await _close_policy_violation(websocket, "Authentication invalid")
                break
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "ws_connection_error",
            user_id=str(user.id),
            exc_type=type(exc).__name__,
        )
    finally:
        if closed_task is not None and not closed_task.done():
            closed_task.cancel()
            await asyncio.gather(closed_task, return_exceptions=True)
        is_current = await ws_manager.unregister(user.id, entry.connection_id)
        if is_current:
            if game_session_manager.is_in_match(user.id):
                await game_session_manager.handle_disconnect(user.id)
            else:
                await matchmaking_service.handle_disconnect(user.id)
