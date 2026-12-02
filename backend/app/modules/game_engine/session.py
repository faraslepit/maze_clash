import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from uuid import UUID

import structlog

from app.domain.enums import DifficultyLevel, Direction, MatchOutcome, MatchStatus
from app.domain.exceptions import DomainError
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import MatchStateDTO, TurnResult, to_player_outcome
from app.modules.game_engine.fog_of_war import FogOfWarService, MatchMeta, PlayerMatchState
from app.modules.game_engine.maze import MazeGrid
from app.modules.game_engine.ports import IMatchLifecycleHandler, IMatchNotifier
from app.modules.game_engine.timers import MatchTimerManager, TimeSource, UtcNowSource
from app.modules.game_engine.turn_resolver import SkipCounters, TurnResolver

logger = structlog.get_logger(__name__)

TurnDurationObserver = Callable[[float], None]
CleanupCallback = Callable[[UUID], None]


def _default_utc_now() -> datetime:
    return datetime.now(UTC)


def _default_turn_duration_observer(seconds: float) -> None:
    from app.core.metrics import TURN_RESOLUTION_SECONDS

    TURN_RESOLUTION_SECONDS.observe(seconds)


class GameEngineError(DomainError):
    """Domain error raised by the game engine with a standardized WS error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class MatchSession:
    """In-memory state machine and lock-protected coordinator for a single 1x1 match."""

    def __init__(
        self,
        *,
        match_id: UUID,
        level: DifficultyLevel,
        maze: MazeGrid,
        player1_id: UUID,
        player2_id: UUID,
        config: MatchConfig,
        notifier: IMatchNotifier,
        lifecycle_handler: IMatchLifecycleHandler,
        timer_manager: MatchTimerManager,
        fog_of_war: FogOfWarService | None = None,
        turn_resolver: TurnResolver | None = None,
        turn_duration_observer: TurnDurationObserver | None = None,
        on_finished_cleanup: CleanupCallback | None = None,
        time_source: TimeSource = time.monotonic,
        utc_now_source: UtcNowSource = _default_utc_now,
        send_timeout_sec: float = 2.0,
    ) -> None:
        if player1_id == player2_id:
            raise ValueError("player1_id and player2_id must be distinct")

        self.match_id = match_id
        self.level = level
        self.maze = maze
        self.config = config
        self.player1_id = player1_id
        self.player2_id = player2_id

        self._notifier = notifier
        self._lifecycle_handler = lifecycle_handler
        self._timers = timer_manager
        self._fog_of_war = fog_of_war or FogOfWarService(vision_radius=config.vision_radius)
        self._turn_resolver = turn_resolver or TurnResolver(config)
        self._turn_duration_observer = turn_duration_observer or _default_turn_duration_observer
        self._on_finished_cleanup = on_finished_cleanup
        self._time_source = time_source
        self._utc_now_source = utc_now_source
        self._send_timeout_sec = send_timeout_sec

        self._players: dict[UUID, PlayerMatchState] = {
            player1_id: PlayerMatchState(user_id=player1_id, position=maze.start_pos),
            player2_id: PlayerMatchState(user_id=player2_id, position=maze.start_pos),
        }
        self._status: MatchStatus = MatchStatus.RUNNING
        self._turn_number: int = 1
        self._pending_moves: dict[UUID, Direction] = {}
        self._skip_counters: SkipCounters = SkipCounters()
        self._outcome: MatchOutcome | None = None
        self._winner_id: UUID | None = None
        self._lock: asyncio.Lock = asyncio.Lock()

    @property
    def lock(self) -> asyncio.Lock:
        """Expose session lock for concurrency verification."""
        return self._lock

    @property
    def players(self) -> dict[UUID, PlayerMatchState]:
        return self._players

    @property
    def status(self) -> MatchStatus:
        return self._status

    @property
    def turn_number(self) -> int:
        return self._turn_number

    @property
    def pending_moves(self) -> dict[UUID, Direction]:
        return dict(self._pending_moves)

    @property
    def skip_counters(self) -> SkipCounters:
        return self._skip_counters

    @property
    def outcome(self) -> MatchOutcome | None:
        return self._outcome

    @property
    def winner_id(self) -> UUID | None:
        return self._winner_id

    def _opponent_id(self, user_id: UUID) -> UUID:
        return self.player2_id if user_id == self.player1_id else self.player1_id

    def _make_turn_timeout_cb(self, expected_turn: int) -> Callable[[], Awaitable[None]]:
        async def _expire() -> None:
            await self.on_turn_timeout(expected_turn=expected_turn)

        return _expire

    async def start(self) -> tuple[MatchStateDTO, MatchStateDTO]:
        """Reveal initial vision for both players, start turn 1 timer, and build initial DTOs."""
        async with self._lock:
            p1_state = self._players[self.player1_id]
            p2_state = self._players[self.player2_id]
            self._fog_of_war.reveal(p1_state, self.maze, radius=self.config.vision_radius)
            self._fog_of_war.reveal(p2_state, self.maze, radius=self.config.vision_radius)

            deadline_utc = self._timers.start_turn_timer(
                self.match_id,
                self.config.turn_timeout_sec,
                on_expire=self._make_turn_timeout_cb(self._turn_number),
            )
            meta = MatchMeta(
                match_id=self.match_id,
                turn_number=self._turn_number,
                turn_deadline_utc=deadline_utc,
                status=self._status,
                waiting_for_opponent=False,
            )
            dto_p1 = self._fog_of_war.build_state(
                viewer=p1_state,
                opponent=p2_state,
                maze=self.maze,
                config=self.config,
                match_meta=meta,
                include_discovered=True,
            )
            dto_p2 = self._fog_of_war.build_state(
                viewer=p2_state,
                opponent=p1_state,
                maze=self.maze,
                config=self.config,
                match_meta=meta,
                include_discovered=True,
            )
            return dto_p1, dto_p2

    async def accept_move(self, user_id: UUID, direction: Direction) -> TurnResult | None:
        """Accept a player's move under Lock and immediately resolve turn if both arrived."""
        resolved_payload: tuple[TurnResult, MatchStateDTO, MatchStateDTO, float] | None = None

        async with self._lock:
            if user_id not in self._players:
                raise GameEngineError("NOT_IN_MATCH", "Игрок не участвует в данном матче")
            if self._status == MatchStatus.FINISHED or self._status == MatchStatus.CANCELLED:
                raise GameEngineError("NOT_IN_MATCH", "Матч уже завершён")
            if self._status == MatchStatus.PAUSED:
                raise GameEngineError("MATCH_PAUSED", "Матч приостановлен")
            if not isinstance(direction, Direction):
                raise GameEngineError("INVALID_DIRECTION", "Недопустимое направление движения")
            if user_id in self._pending_moves:
                raise GameEngineError("TURN_ALREADY_SUBMITTED", "Ход в текущем такте уже принят")

            deadline_mono = self._timers.turn_deadline_mono(self.match_id)
            if deadline_mono is not None and self._time_source() >= deadline_mono:
                raise GameEngineError("TURN_EXPIRED", "Время на ход истекло")

            self._pending_moves[user_id] = direction
            if len(self._pending_moves) == 2:
                turn_start_mono = self._time_source()
                result, dto_p1, dto_p2 = self._resolve_turn_locked()
                resolved_payload = (result, dto_p1, dto_p2, turn_start_mono)

        # Network sends and lifecycle persistence strictly outside Lock
        await self._safe_send_turn_accepted(user_id)
        if resolved_payload is None:
            return None

        result, dto_p1, dto_p2, turn_start_mono = resolved_payload
        await self._broadcast_and_finalize_turn(result, dto_p1, dto_p2, turn_start_mono)
        return result

    async def on_turn_timeout(self, expected_turn: int | None = None) -> TurnResult | None:
        """Handle turn timer expiration (treat missing moves as skips and resolve turn)."""
        turn_start_mono = self._time_source()
        resolved_payload: tuple[TurnResult, MatchStateDTO, MatchStateDTO] | None = None

        async with self._lock:
            if self._status != MatchStatus.RUNNING:
                return None
            if expected_turn is not None and expected_turn != self._turn_number:
                return None
            resolved_payload = self._resolve_turn_locked()

        result, dto_p1, dto_p2 = resolved_payload
        await self._broadcast_and_finalize_turn(result, dto_p1, dto_p2, turn_start_mono)
        return result

    def _resolve_turn_locked(self) -> tuple[TurnResult, MatchStateDTO, MatchStateDTO]:
        """Resolve current turn synchronously inside self._lock without any I/O awaits."""
        self._timers.cancel_turn_timer(self.match_id)

        p1_state = self._players[self.player1_id]
        p2_state = self._players[self.player2_id]
        moves_snapshot: dict[UUID, Direction | None] = {
            self.player1_id: self._pending_moves.get(self.player1_id),
            self.player2_id: self._pending_moves.get(self.player2_id),
        }
        self._pending_moves.clear()

        result = self._turn_resolver.apply_moves(
            maze=self.maze,
            p1_state=p1_state,
            p2_state=p2_state,
            moves=moves_snapshot,
            skip_counters=self._skip_counters,
            turn_number=self._turn_number,
            config=self.config,
        )

        p1_state.position = result.p1_position
        p2_state.position = result.p2_position
        self._fog_of_war.reveal(p1_state, self.maze, radius=self.config.vision_radius)
        self._fog_of_war.reveal(p2_state, self.maze, radius=self.config.vision_radius)
        self._skip_counters = SkipCounters(
            p1_skips=result.p1_consecutive_skips,
            p2_skips=result.p2_consecutive_skips,
        )

        if result.outcome is None:
            self._turn_number += 1
            deadline_utc = self._timers.start_turn_timer(
                self.match_id,
                self.config.turn_timeout_sec,
                on_expire=self._make_turn_timeout_cb(self._turn_number),
            )
            meta = MatchMeta(
                match_id=self.match_id,
                turn_number=self._turn_number,
                turn_deadline_utc=deadline_utc,
                status=self._status,
                waiting_for_opponent=False,
            )
        else:
            self._status = MatchStatus.FINISHED
            self._outcome = result.outcome
            self._winner_id = result.winner_id
            self._timers.cancel_match_timers(self.match_id)
            meta = MatchMeta(
                match_id=self.match_id,
                turn_number=self._turn_number,
                turn_deadline_utc=self._utc_now_source(),
                status=self._status,
                waiting_for_opponent=False,
            )

        dto_p1 = self._fog_of_war.build_state(
            viewer=p1_state,
            opponent=p2_state,
            maze=self.maze,
            config=self.config,
            match_meta=meta,
            include_discovered=False,
        )
        dto_p2 = self._fog_of_war.build_state(
            viewer=p2_state,
            opponent=p1_state,
            maze=self.maze,
            config=self.config,
            match_meta=meta,
            include_discovered=False,
        )
        return result, dto_p1, dto_p2

    async def _broadcast_and_finalize_turn(
        self,
        result: TurnResult,
        dto_p1: MatchStateDTO,
        dto_p2: MatchStateDTO,
        turn_start_mono: float,
    ) -> None:
        await asyncio.gather(
            self._safe_send_turn_state(self.player1_id, dto_p1),
            self._safe_send_turn_state(self.player2_id, dto_p2),
        )
        elapsed_sec = max(0.0, self._time_source() - turn_start_mono)
        self._turn_duration_observer(elapsed_sec)

        if result.outcome is not None:
            await self._finalize_and_notify_finished(result.outcome, result.winner_id)
            await self._timers.aclose_match_timers(self.match_id)

    async def handle_disconnect(self, user_id: UUID) -> None:
        """Pause match, preserve turn timer remainder, and start 30s reconnect timer."""
        other_to_notify: UUID | None = None
        reconnect_deadline_utc: datetime | None = None
        transitioned_to_paused = False

        async with self._lock:
            if user_id not in self._players:
                raise GameEngineError("NOT_IN_MATCH", "Игрок не участвует в данном матче")
            if self._status == MatchStatus.FINISHED:
                return

            player = self._players[user_id]
            if not player.connected:
                return

            player.connected = False
            player.disconnected_at = self._utc_now_source()

            if self._status == MatchStatus.RUNNING:
                self._status = MatchStatus.PAUSED
                self._timers.pause_turn_timer(self.match_id)
                transitioned_to_paused = True

            async def _reconnect_expired() -> None:
                await self.on_reconnect_timeout(user_id)

            reconnect_deadline_utc = self._timers.start_reconnect_timer(
                self.match_id,
                user_id,
                self.config.reconnect_timeout_sec,
                on_expire=_reconnect_expired,
            )

            other_id = self._opponent_id(user_id)
            if self._players[other_id].connected:
                other_to_notify = other_id

        logger.info("player_disconnected", match_id=str(self.match_id), user_id=str(user_id))

        if transitioned_to_paused:
            await self._safe_on_status_changed(MatchStatus.PAUSED)
        if other_to_notify is not None and reconnect_deadline_utc is not None:
            await self._safe_send_player_disconnected(other_to_notify, reconnect_deadline_utc)

    async def handle_reconnect(self, user_id: UUID) -> MatchStateDTO:
        """Restore returning player state, resume match if both connected, and notify."""
        resumed_to_running = False
        opp_dto: MatchStateDTO | None = None

        async with self._lock:
            if user_id not in self._players:
                raise GameEngineError("NOT_IN_MATCH", "Игрок не участвует в данном матче")
            if self._status == MatchStatus.FINISHED:
                raise GameEngineError("NOT_IN_MATCH", "Матч уже завершён")

            player = self._players[user_id]
            other_id = self._opponent_id(user_id)
            opponent = self._players[other_id]

            self._timers.cancel_reconnect_timer(self.match_id, user_id)
            player.connected = True
            player.disconnected_at = None

            if opponent.connected:
                if self._status == MatchStatus.PAUSED:
                    self._status = MatchStatus.RUNNING
                    resumed_to_running = True
                turn_deadline_utc = self._timers.resume_turn_timer(
                    self.match_id,
                    on_expire=self._make_turn_timeout_cb(self._turn_number),
                )
            else:
                turn_deadline_utc = self._timers.turn_deadline_utc(self.match_id)

            returning_meta = MatchMeta(
                match_id=self.match_id,
                turn_number=self._turn_number,
                turn_deadline_utc=turn_deadline_utc,
                status=self._status,
                waiting_for_opponent=(user_id in self._pending_moves),
            )
            returning_dto = self._fog_of_war.build_state(
                viewer=player,
                opponent=opponent,
                maze=self.maze,
                config=self.config,
                match_meta=returning_meta,
                include_discovered=True,
            )

            if resumed_to_running:
                opp_meta = MatchMeta(
                    match_id=self.match_id,
                    turn_number=self._turn_number,
                    turn_deadline_utc=turn_deadline_utc,
                    status=self._status,
                    waiting_for_opponent=(other_id in self._pending_moves),
                )
                opp_dto = self._fog_of_war.build_state(
                    viewer=opponent,
                    opponent=player,
                    maze=self.maze,
                    config=self.config,
                    match_meta=opp_meta,
                    include_discovered=False,
                )

        logger.info("player_reconnected", match_id=str(self.match_id), user_id=str(user_id))

        if resumed_to_running and opp_dto is not None:
            await self._safe_on_status_changed(MatchStatus.RUNNING)
            await asyncio.gather(
                self._safe_send_player_reconnected(user_id, returning_dto),
                self._safe_send_player_reconnected(other_id, opp_dto),
            )
        else:
            await self._safe_send_player_reconnected(user_id, returning_dto)

        return returning_dto

    async def on_reconnect_timeout(self, user_id: UUID) -> None:
        """Finish match with TECH_WIN (opponent connected) or ABORTED (both disconnected)."""
        outcome: MatchOutcome | None = None
        winner_id: UUID | None = None

        async with self._lock:
            if self._status == MatchStatus.FINISHED or user_id not in self._players:
                return
            if self._players[user_id].connected:
                return

            other_id = self._opponent_id(user_id)
            if self._players[other_id].connected:
                outcome = MatchOutcome.TECH_WIN
                winner_id = other_id
            else:
                outcome = MatchOutcome.ABORTED
                winner_id = None

            self._status = MatchStatus.FINISHED
            self._outcome = outcome
            self._winner_id = winner_id
            self._timers.cancel_match_timers(self.match_id)

        logger.info(
            "reconnect_timeout_finished",
            match_id=str(self.match_id),
            user_id=str(user_id),
            outcome=outcome.value,
        )
        await self._finalize_and_notify_finished(outcome, winner_id)
        await self._timers.aclose_match_timers(self.match_id)

    async def get_state_for(
        self,
        user_id: UUID,
        *,
        include_discovered: bool = True,
    ) -> MatchStateDTO:
        """Return a snapshot MatchStateDTO for user_id without mutating match state."""
        async with self._lock:
            if user_id not in self._players:
                raise GameEngineError("NOT_IN_MATCH", "Игрок не участвует в данном матче")
            player = self._players[user_id]
            opponent = self._players[self._opponent_id(user_id)]
            deadline_utc = (
                self._timers.turn_deadline_utc(self.match_id)
                if self._status != MatchStatus.FINISHED
                else self._utc_now_source()
            )
            meta = MatchMeta(
                match_id=self.match_id,
                turn_number=self._turn_number,
                turn_deadline_utc=deadline_utc,
                status=self._status,
                waiting_for_opponent=(user_id in self._pending_moves),
            )
            return self._fog_of_war.build_state(
                viewer=player,
                opponent=opponent,
                maze=self.maze,
                config=self.config,
                match_meta=meta,
                include_discovered=include_discovered,
            )

    async def force_abort(self) -> None:
        """Force-abort an unfinished match (used during graceful shutdown)."""
        async with self._lock:
            if self._status == MatchStatus.FINISHED:
                return
            self._status = MatchStatus.FINISHED
            self._outcome = MatchOutcome.ABORTED
            self._winner_id = None
            self._timers.cancel_match_timers(self.match_id)

        logger.info("match_force_aborted", match_id=str(self.match_id))
        await self._finalize_and_notify_finished(MatchOutcome.ABORTED, None)
        await self._timers.aclose_match_timers(self.match_id)

    async def _finalize_and_notify_finished(
        self,
        outcome: MatchOutcome,
        winner_id: UUID | None,
    ) -> None:
        deltas: Mapping[UUID, int]
        try:
            deltas = await self._lifecycle_handler.on_match_finished(
                self.match_id,
                outcome,
                winner_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "match_finalize_failed",
                match_id=str(self.match_id),
                outcome=outcome.value,
                exc_type=type(exc).__name__,
            )
            deltas = {self.player1_id: 0, self.player2_id: 0}

        if self._on_finished_cleanup is not None:
            self._on_finished_cleanup(self.match_id)

        p1_outcome = to_player_outcome(outcome, self.player1_id, winner_id)
        p2_outcome = to_player_outcome(outcome, self.player2_id, winner_id)
        await asyncio.gather(
            self._safe_send_match_finished(
                self.player1_id,
                p1_outcome,
                deltas.get(self.player1_id, 0),
            ),
            self._safe_send_match_finished(
                self.player2_id,
                p2_outcome,
                deltas.get(self.player2_id, 0),
            ),
        )

    async def _safe_on_status_changed(self, status: MatchStatus) -> None:
        try:
            await self._lifecycle_handler.on_match_status_changed(self.match_id, status)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "match_status_persist_failed",
                match_id=str(self.match_id),
                status=status.value,
                exc_type=type(exc).__name__,
            )

    async def _safe_send(self, event: str, user_id: UUID, coro: Awaitable[None]) -> None:
        try:
            await asyncio.wait_for(coro, timeout=self._send_timeout_sec)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "match_notify_failed",
                ws_event=event,
                match_id=str(self.match_id),
                user_id=str(user_id),
                exc_type=type(exc).__name__,
            )

    async def _safe_send_turn_accepted(self, user_id: UUID) -> None:
        await self._safe_send(
            "turn.accepted",
            user_id,
            self._notifier.send_turn_accepted(user_id, self.match_id),
        )

    async def _safe_send_turn_state(self, user_id: UUID, state: MatchStateDTO) -> None:
        await self._safe_send(
            "turn.state",
            user_id,
            self._notifier.send_turn_state(user_id, state),
        )

    async def _safe_send_player_disconnected(
        self,
        user_id: UUID,
        reconnect_deadline_utc: datetime,
    ) -> None:
        await self._safe_send(
            "player.disconnected",
            user_id,
            self._notifier.send_player_disconnected(
                user_id,
                self.match_id,
                reconnect_deadline_utc,
            ),
        )

    async def _safe_send_player_reconnected(
        self,
        user_id: UUID,
        state: MatchStateDTO,
    ) -> None:
        await self._safe_send(
            "player.reconnected",
            user_id,
            self._notifier.send_player_reconnected(user_id, state),
        )

    async def _safe_send_match_finished(
        self,
        user_id: UUID,
        outcome,
        points_delta: int,
    ) -> None:
        await self._safe_send(
            "match.finished",
            user_id,
            self._notifier.send_match_finished(user_id, self.match_id, outcome, points_delta),
        )
