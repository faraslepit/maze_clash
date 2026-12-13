import asyncio
import secrets
import time
from datetime import UTC, datetime
from uuid import UUID, uuid4

import structlog

from app.core.metrics import ACTIVE_MATCHES_TOTAL
from app.domain.enums import DifficultyLevel, Direction
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import MatchStateDTO, TurnResult
from app.modules.game_engine.fog_of_war import FogOfWarService
from app.modules.game_engine.maze import MazeGenerator
from app.modules.game_engine.ports import IMatchLifecycleHandler, IMatchNotifier
from app.modules.game_engine.session import (
    GameEngineError,
    MatchSession,
    TurnDurationObserver,
)
from app.modules.game_engine.timers import MatchTimerManager, TimeSource, UtcNowSource
from app.modules.game_engine.turn_resolver import TurnResolver

logger = structlog.get_logger(__name__)


def _default_utc_now() -> datetime:
    return datetime.now(UTC)


class GameSessionManager:
    """In-memory registry and coordinator for active 1x1 match sessions."""

    def __init__(
        self,
        *,
        notifier: IMatchNotifier,
        lifecycle_handler: IMatchLifecycleHandler,
        config: MatchConfig | None = None,
        timer_manager: MatchTimerManager | None = None,
        maze_generator: MazeGenerator | None = None,
        fog_of_war: FogOfWarService | None = None,
        turn_resolver: TurnResolver | None = None,
        turn_duration_observer: TurnDurationObserver | None = None,
        time_source: TimeSource = time.monotonic,
        utc_now_source: UtcNowSource = _default_utc_now,
        send_timeout_sec: float = 2.0,
    ) -> None:
        self.config = config or MatchConfig()
        self._notifier = notifier
        self._lifecycle_handler = lifecycle_handler
        self._time_source = time_source
        self._utc_now_source = utc_now_source
        self._timers = timer_manager or MatchTimerManager(
            time_source=time_source,
            utc_now_source=utc_now_source,
        )
        self._maze_generator = maze_generator or MazeGenerator(self.config)
        self._fog_of_war = fog_of_war or FogOfWarService(vision_radius=self.config.vision_radius)
        self._turn_resolver = turn_resolver or TurnResolver(self.config)
        self._turn_duration_observer = turn_duration_observer
        self._send_timeout_sec = send_timeout_sec

        self.active_matches: dict[UUID, MatchSession] = {}
        self.user_to_match: dict[UUID, UUID] = {}
        ACTIVE_MATCHES_TOTAL.set(0)

    def is_in_match(self, user_id: UUID) -> bool:
        """Return True iff user_id currently belongs to an active match."""
        return user_id in self.user_to_match

    def get_session(self, match_id: UUID) -> MatchSession | None:
        """Return active MatchSession by match_id if present."""
        return self.active_matches.get(match_id)

    def get_session_for_user(self, user_id: UUID) -> MatchSession | None:
        """Return active MatchSession for user_id if present."""
        match_id = self.user_to_match.get(user_id)
        if match_id is None:
            return None
        return self.active_matches.get(match_id)

    async def create_match(
        self,
        p1_id: UUID,
        p2_id: UUID,
        level: DifficultyLevel,
    ) -> MatchSession:
        """Create and start a new 1x1 match session for two distinct players."""
        if p1_id == p2_id:
            raise GameEngineError("NOT_IN_MATCH", "Нельзя создать матч с самим собой")
        if p1_id in self.user_to_match or p2_id in self.user_to_match:
            raise GameEngineError("ALREADY_IN_MATCH", "Игрок уже участвует в активном матче")

        match_id = uuid4()
        seed = secrets.randbits(63)
        maze = self._maze_generator.generate(level=level, seed=seed, config=self.config)

        session = MatchSession(
            match_id=match_id,
            level=level,
            maze=maze,
            player1_id=p1_id,
            player2_id=p2_id,
            config=self.config,
            notifier=self._notifier,
            lifecycle_handler=self._lifecycle_handler,
            timer_manager=self._timers,
            fog_of_war=self._fog_of_war,
            turn_resolver=self._turn_resolver,
            turn_duration_observer=self._turn_duration_observer,
            on_finished_cleanup=self._remove_match,
            time_source=self._time_source,
            utc_now_source=self._utc_now_source,
            send_timeout_sec=self._send_timeout_sec,
        )

        self.active_matches[match_id] = session
        self.user_to_match[p1_id] = match_id
        self.user_to_match[p2_id] = match_id
        ACTIVE_MATCHES_TOTAL.set(len(self.active_matches))

        await self._safe_on_match_started(match_id, p1_id, p2_id, level, seed)
        dto_p1, dto_p2 = await session.start()

        await asyncio.gather(
            self._safe_send_match_started(match_id, p1_id, dto_p1),
            self._safe_send_match_started(match_id, p2_id, dto_p2),
        )

        logger.info(
            "match_created",
            match_id=str(match_id),
            player1_id=str(p1_id),
            player2_id=str(p2_id),
            level=level.value,
        )
        return session

    async def submit_move(
        self,
        user_id: UUID,
        direction: Direction,
        match_id: UUID | None = None,
    ) -> TurnResult | None:
        """Forward a move command to the player's active MatchSession."""
        active_match_id = self.user_to_match.get(user_id)
        if active_match_id is None or (match_id is not None and active_match_id != match_id):
            raise GameEngineError("NOT_IN_MATCH", "Игрок не находится в активном матче")

        session = self.active_matches.get(active_match_id)
        if session is None:
            raise GameEngineError("NOT_IN_MATCH", "Активный матч не найден")

        return await session.accept_move(user_id, direction)

    async def handle_disconnect(self, user_id: UUID) -> None:
        """Handle player WebSocket disconnect if they are in an active match."""
        session = self.get_session_for_user(user_id)
        if session is None:
            return
        await session.handle_disconnect(user_id)

    async def handle_reconnect(self, user_id: UUID) -> MatchStateDTO:
        """Handle player WebSocket reconnect and return their restored MatchStateDTO."""
        session = self.get_session_for_user(user_id)
        if session is None:
            raise GameEngineError("NOT_IN_MATCH", "Активный матч не найден")
        return await session.handle_reconnect(user_id)

    async def get_state_for(
        self,
        user_id: UUID,
        *,
        include_discovered: bool = True,
    ) -> MatchStateDTO:
        """Return current MatchStateDTO snapshot for user_id."""
        session = self.get_session_for_user(user_id)
        if session is None:
            raise GameEngineError("NOT_IN_MATCH", "Активный матч не найден")
        return await session.get_state_for(user_id, include_discovered=include_discovered)

    async def shutdown(self) -> None:
        """Gracefully abort all active matches and cancel all timer tasks."""
        sessions = list(self.active_matches.values())
        if sessions:
            await asyncio.gather(*(session.force_abort() for session in sessions))
        self.active_matches.clear()
        self.user_to_match.clear()
        ACTIVE_MATCHES_TOTAL.set(0)
        await self._timers.aclose_all()
        logger.info("game_session_manager_shutdown", aborted_matches=len(sessions))

    def _remove_match(self, match_id: UUID) -> None:
        session = self.active_matches.pop(match_id, None)
        if session is None:
            return
        if self.user_to_match.get(session.player1_id) == match_id:
            self.user_to_match.pop(session.player1_id, None)
        if self.user_to_match.get(session.player2_id) == match_id:
            self.user_to_match.pop(session.player2_id, None)
        ACTIVE_MATCHES_TOTAL.set(len(self.active_matches))

    async def _safe_on_match_started(
        self,
        match_id: UUID,
        p1_id: UUID,
        p2_id: UUID,
        level: DifficultyLevel,
        seed: int,
    ) -> None:
        try:
            await self._lifecycle_handler.on_match_started(
                match_id,
                p1_id,
                p2_id,
                level,
                seed,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "match_start_persist_failed",
                match_id=str(match_id),
                exc_type=type(exc).__name__,
            )

    async def _safe_send_match_started(
        self,
        match_id: UUID,
        user_id: UUID,
        state: MatchStateDTO,
    ) -> None:
        try:
            await asyncio.wait_for(
                self._notifier.send_match_started(user_id, state),
                timeout=self._send_timeout_sec,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "match_notify_failed",
                ws_event="match.started",
                match_id=str(match_id),
                user_id=str(user_id),
                exc_type=type(exc).__name__,
            )
