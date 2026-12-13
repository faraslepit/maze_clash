import ast
import asyncio
import json
import time
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.core.logging import configure_logging
from app.core.metrics import ACTIVE_MATCHES_TOTAL, TURN_RESOLUTION_SECONDS
from app.domain.enums import DifficultyLevel, Direction, MatchOutcome, MatchStatus
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import MatchStateDTO, PlayerOutcome, Position
from app.modules.game_engine.manager import GameSessionManager
from app.modules.game_engine.maze import MazeGrid
from app.modules.game_engine.ports import IMatchLifecycleHandler, IMatchNotifier
from app.modules.game_engine.session import GameEngineError, MatchSession
from app.modules.game_engine.timers import MatchTimerManager


class _FakeClock:
    def __init__(self, start_mono: float = 1000.0, start_utc: datetime | None = None) -> None:
        self.mono = start_mono
        self.utc = start_utc or datetime(2026, 12, 2, 12, 0, 0, tzinfo=UTC)

    def monotonic(self) -> float:
        return self.mono

    def utc_now(self) -> datetime:
        return self.utc

    def advance(self, seconds: float) -> None:
        self.mono += seconds
        self.utc += timedelta(seconds=seconds)


class _RecordingNotifier:
    def __init__(self) -> None:
        self.events: list[tuple[str, UUID, object]] = []
        self.states_by_user: dict[UUID, list[MatchStateDTO]] = {}
        self.finished_by_user: dict[UUID, tuple[PlayerOutcome, int]] = {}
        self.disconnected_deadlines: list[tuple[UUID, datetime]] = []
        self.reconnected_states: list[tuple[UUID, MatchStateDTO]] = []
        self.fail_for_user: UUID | None = None
        self.block_turn_state_for: UUID | None = None
        self.turn_state_entered = asyncio.Event()
        self.turn_state_release = asyncio.Event()

    async def send_match_started(self, user_id: UUID, state: MatchStateDTO) -> None:
        self.events.append(("match.started", user_id, state))
        self.states_by_user.setdefault(user_id, []).append(state)

    async def send_turn_accepted(self, user_id: UUID, match_id: UUID) -> None:
        self.events.append(("turn.accepted", user_id, match_id))

    async def send_turn_state(self, user_id: UUID, state: MatchStateDTO) -> None:
        if self.block_turn_state_for == user_id:
            self.turn_state_entered.set()
            await self.turn_state_release.wait()
        if self.fail_for_user == user_id:
            raise RuntimeError("Simulated WebSocket write failure")
        self.events.append(("turn.state", user_id, state))
        self.states_by_user.setdefault(user_id, []).append(state)

    async def send_player_disconnected(
        self,
        user_id: UUID,
        match_id: UUID,
        reconnect_deadline_utc: datetime,
    ) -> None:
        self.events.append(("player.disconnected", user_id, reconnect_deadline_utc))
        self.disconnected_deadlines.append((user_id, reconnect_deadline_utc))

    async def send_player_reconnected(self, user_id: UUID, state: MatchStateDTO) -> None:
        self.events.append(("player.reconnected", user_id, state))
        self.reconnected_states.append((user_id, state))

    async def send_match_finished(
        self,
        user_id: UUID,
        match_id: UUID,
        outcome: PlayerOutcome,
        points_delta: int,
    ) -> None:
        if self.fail_for_user == user_id:
            raise RuntimeError("Simulated WebSocket write failure on finish")
        self.events.append(("match.finished", user_id, (outcome, points_delta)))
        self.finished_by_user[user_id] = (outcome, points_delta)

    async def send_error(self, user_id: UUID, code: str, message: str) -> None:
        self.events.append(("error", user_id, (code, message)))


class _RecordingLifecycleHandler:
    def __init__(self, notifier: _RecordingNotifier | None = None) -> None:
        self._notifier = notifier
        self.calls: list[tuple[str, tuple[object, ...]]] = []
        self.ordered_events: list[str] = []
        self.seeds_seen: list[int] = []
        self.fail_on_finish = False
        self.fail_on_start = False

    async def on_match_started(
        self,
        match_id: UUID,
        player1_id: UUID,
        player2_id: UUID,
        level: DifficultyLevel,
        seed: int,
    ) -> None:
        if self.fail_on_start:
            raise RuntimeError("Simulated DB error on start")
        self.calls.append(("on_match_started", (match_id, player1_id, player2_id, level)))
        self.seeds_seen.append(seed)

    async def on_match_status_changed(self, match_id: UUID, status: MatchStatus) -> None:
        self.calls.append(("on_match_status_changed", (match_id, status)))

    async def on_match_finished(
        self,
        match_id: UUID,
        outcome: MatchOutcome,
        winner_id: UUID | None,
    ) -> Mapping[UUID, int]:
        if self._notifier is not None:
            # Snapshot how many turn.state events were already sent before finalize
            turn_states_sent = sum(1 for e in self._notifier.events if e[0] == "turn.state")
            match_finished_sent = sum(1 for e in self._notifier.events if e[0] == "match.finished")
            self.ordered_events.append(
                f"on_match_finished(turn_states={turn_states_sent},"
                f"match_finished={match_finished_sent})"
            )
        self.calls.append(("on_match_finished", (match_id, outcome, winner_id)))
        if self.fail_on_finish:
            raise RuntimeError("Simulated DB failure on finalize")

        # Return standard points deltas for tests
        start_call = next(c for c in self.calls if c[0] == "on_match_started" and c[1][0] == match_id)
        p1_id = start_call[1][1]
        p2_id = start_call[1][2]
        assert isinstance(p1_id, UUID) and isinstance(p2_id, UUID)
        if outcome == MatchOutcome.DRAW:
            return {p1_id: 1, p2_id: 1}
        if outcome in (MatchOutcome.WIN, MatchOutcome.TECH_WIN):
            assert winner_id is not None
            loser_id = p2_id if winner_id == p1_id else p1_id
            return {winner_id: 3, loser_id: 0}
        return {p1_id: 0, p2_id: 0}


def _simple_corridor_maze() -> MazeGrid:
    """3x2 maze: start=(0,0) -> (1,0) -> (2,0)=exit, plus (0,1)-(1,1)-(2,1)."""
    passages = [
        (Position(x=0, y=0), Position(x=1, y=0)),
        (Position(x=1, y=0), Position(x=2, y=0)),
        (Position(x=0, y=0), Position(x=0, y=1)),
        (Position(x=0, y=1), Position(x=1, y=1)),
        (Position(x=1, y=1), Position(x=2, y=1)),
        (Position(x=2, y=1), Position(x=2, y=0)),
    ]
    return MazeGrid.from_passages(
        width=3,
        height=2,
        start_pos=Position(x=0, y=0),
        exit_pos=Position(x=2, y=0),
        passages=passages,
    )


def test_game_engine_has_no_framework_or_db_imports() -> None:
    forbidden = {"fastapi", "sqlalchemy", "redis"}
    engine_dir = Path(__file__).resolve().parents[2] / "app" / "modules" / "game_engine"
    for py_file in engine_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden, f"{py_file}: {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden, f"{py_file}: {node.module}"


async def test_both_moves_resolve_immediately_without_waiting_15s() -> None:
    notifier = _RecordingNotifier()
    lifecycle = _RecordingLifecycleHandler(notifier)
    assert isinstance(notifier, IMatchNotifier)
    assert isinstance(lifecycle, IMatchLifecycleHandler)

    cfg = MatchConfig()  # real 15s / 30s timeouts
    clock = _FakeClock()
    mgr = GameSessionManager(
        notifier=notifier,
        lifecycle_handler=lifecycle,
        config=cfg,
        time_source=clock.monotonic,
        utc_now_source=clock.utc_now,
    )

    p1, p2 = uuid4(), uuid4()
    t0 = time.perf_counter()
    session = await mgr.create_match(p1, p2, DifficultyLevel.EASY)

    # Check real 15s deadline on match.started without sleeping
    p1_start_dto = notifier.states_by_user[p1][0]
    assert p1_start_dto.discovered_cells is not None
    assert p1_start_dto.turn_number == 1
    assert p1_start_dto.turn_deadline_utc == clock.utc + timedelta(seconds=15)

    res1 = await mgr.submit_move(p1, Direction.UP)
    assert res1 is None
    res2 = await mgr.submit_move(p2, Direction.RIGHT)
    assert res2 is not None
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.0  # Did not wait 15s!

    assert session.turn_number == 2
    assert any(e[0] == "turn.accepted" and e[1] == p1 for e in notifier.events)
    assert any(e[0] == "turn.accepted" and e[1] == p2 for e in notifier.events)
    assert sum(1 for e in notifier.events if e[0] == "turn.state") == 2

    await mgr.shutdown()


async def test_accept_move_error_codes_and_already_in_match() -> None:
    notifier = _RecordingNotifier()
    lifecycle = _RecordingLifecycleHandler(notifier)
    clock = _FakeClock()
    mgr = GameSessionManager(
        notifier=notifier,
        lifecycle_handler=lifecycle,
        config=MatchConfig(),
        time_source=clock.monotonic,
        utc_now_source=clock.utc_now,
    )

    p1, p2, outsider = uuid4(), uuid4(), uuid4()
    session = await mgr.create_match(p1, p2, DifficultyLevel.EASY)

    # Duplicate match creation rejected
    with pytest.raises(GameEngineError) as exc_dup_match:
        await mgr.create_match(p1, outsider, DifficultyLevel.EASY)
    assert exc_dup_match.value.code == "ALREADY_IN_MATCH"

    # Outsider rejected
    with pytest.raises(GameEngineError) as exc_outsider:
        await session.accept_move(outsider, Direction.UP)
    assert exc_outsider.value.code == "NOT_IN_MATCH"

    with pytest.raises(GameEngineError) as exc_mgr_outsider:
        await mgr.submit_move(outsider, Direction.UP)
    assert exc_mgr_outsider.value.code == "NOT_IN_MATCH"

    # Duplicate move in same turn
    await session.accept_move(p1, Direction.UP)
    with pytest.raises(GameEngineError) as exc_dup_move:
        await session.accept_move(p1, Direction.DOWN)
    assert exc_dup_move.value.code == "TURN_ALREADY_SUBMITTED"

    # Move while PAUSED
    await mgr.handle_disconnect(p1)
    assert session.status == MatchStatus.PAUSED
    with pytest.raises(GameEngineError) as exc_paused:
        await session.accept_move(p2, Direction.RIGHT)
    assert exc_paused.value.code == "MATCH_PAUSED"

    # Reconnect resumes, then advance clock past 15s -> TURN_EXPIRED
    await mgr.handle_reconnect(p1)
    assert session.status == MatchStatus.RUNNING
    clock.advance(16.0)
    with pytest.raises(GameEngineError) as exc_expired:
        await session.accept_move(p2, Direction.RIGHT)
    assert exc_expired.value.code == "TURN_EXPIRED"

    # Finish match -> move after finish returns NOT_IN_MATCH
    await mgr.shutdown()
    assert session.status == MatchStatus.FINISHED
    with pytest.raises(GameEngineError) as exc_finished:
        await session.accept_move(p1, Direction.UP)
    assert exc_finished.value.code == "NOT_IN_MATCH"


async def test_winning_turn_strict_event_order_win_draw_and_finalize_error_fallback() -> None:
    maze = _simple_corridor_maze()
    p1, p2 = uuid4(), uuid4()

    # Case 1: WIN (p1 moves to (2,0) via (1,0), p2 waits)
    notifier = _RecordingNotifier()
    lifecycle = _RecordingLifecycleHandler(notifier)
    timers = MatchTimerManager()
    session = MatchSession(
        match_id=uuid4(),
        level=DifficultyLevel.EASY,
        maze=maze,
        player1_id=p1,
        player2_id=p2,
        config=MatchConfig(),
        notifier=notifier,
        lifecycle_handler=lifecycle,
        timer_manager=timers,
    )
    await lifecycle.on_match_started(session.match_id, p1, p2, DifficultyLevel.EASY, 1)
    await session.start()

    # Turn 1: p1 -> (1, 0), p2 -> (0, 1)
    await session.accept_move(p1, Direction.RIGHT)
    await session.accept_move(p2, Direction.DOWN)

    # Clear recorded events before winning turn 2
    notifier.events.clear()
    await session.accept_move(p1, Direction.RIGHT)  # reaches (2, 0) = exit_pos
    res = await session.accept_move(p2, Direction.LEFT)  # stays at (0, 1)
    assert res is not None
    assert res.outcome == MatchOutcome.WIN
    assert res.winner_id == p1

    # Verify strict sequence: turn.state (x2) -> on_match_finished -> match.finished (x2)
    assert lifecycle.ordered_events == ["on_match_finished(turn_states=2,match_finished=0)"]
    event_names = [e[0] for e in notifier.events]
    assert event_names == [
        "turn.accepted",
        "turn.accepted",
        "turn.state",
        "turn.state",
        "match.finished",
        "match.finished",
    ]
    assert notifier.finished_by_user[p1] == (PlayerOutcome.WIN, 3)
    assert notifier.finished_by_user[p2] == (PlayerOutcome.LOSS, 0)
    assert timers.active_task_count(session.match_id) == 0

    # Case 2: DRAW (+1 / +1)
    notifier2 = _RecordingNotifier()
    lifecycle2 = _RecordingLifecycleHandler(notifier2)
    timers2 = MatchTimerManager()
    session2 = MatchSession(
        match_id=uuid4(),
        level=DifficultyLevel.EASY,
        maze=maze,
        player1_id=p1,
        player2_id=p2,
        config=MatchConfig(),
        notifier=notifier2,
        lifecycle_handler=lifecycle2,
        timer_manager=timers2,
    )
    await lifecycle2.on_match_started(session2.match_id, p1, p2, DifficultyLevel.EASY, 2)
    await session2.start()
    await session2.accept_move(p1, Direction.RIGHT)
    await session2.accept_move(p2, Direction.RIGHT)
    await session2.accept_move(p1, Direction.RIGHT)
    draw_res = await session2.accept_move(p2, Direction.RIGHT)
    assert draw_res is not None
    assert draw_res.outcome == MatchOutcome.DRAW
    assert notifier2.finished_by_user[p1] == (PlayerOutcome.DRAW, 1)
    assert notifier2.finished_by_user[p2] == (PlayerOutcome.DRAW, 1)

    # Case 3: on_match_finished raises exception -> still sends match.finished with points_delta=0
    notifier3 = _RecordingNotifier()
    lifecycle3 = _RecordingLifecycleHandler(notifier3)
    lifecycle3.fail_on_finish = True
    timers3 = MatchTimerManager()
    session3 = MatchSession(
        match_id=uuid4(),
        level=DifficultyLevel.EASY,
        maze=maze,
        player1_id=p1,
        player2_id=p2,
        config=MatchConfig(),
        notifier=notifier3,
        lifecycle_handler=lifecycle3,
        timer_manager=timers3,
    )
    await session3.start()
    await session3.accept_move(p1, Direction.RIGHT)
    await session3.accept_move(p2, Direction.DOWN)
    await session3.accept_move(p1, Direction.RIGHT)
    await session3.accept_move(p2, Direction.LEFT)
    assert notifier3.finished_by_user[p1] == (PlayerOutcome.WIN, 0)
    assert notifier3.finished_by_user[p2] == (PlayerOutcome.LOSS, 0)


async def test_turn_timer_expiry_deterministic_and_aborted_after_max_skips() -> None:
    notifier = _RecordingNotifier()
    lifecycle = _RecordingLifecycleHandler(notifier)
    cfg = MatchConfig(turn_timeout_sec=15.0, reconnect_timeout_sec=30.0, max_consecutive_skips=3)
    clock = _FakeClock()
    timers = MatchTimerManager(time_source=clock.monotonic, utc_now_source=clock.utc_now)
    mgr = GameSessionManager(
        notifier=notifier,
        lifecycle_handler=lifecycle,
        config=cfg,
        timer_manager=timers,
        time_source=clock.monotonic,
        utc_now_source=clock.utc_now,
    )

    for lvl in DifficultyLevel:
        p1, p2 = uuid4(), uuid4()
        session = await mgr.create_match(p1, p2, lvl)
        assert session.turn_number == 1
        assert timers.get_turn_remaining(session.match_id) == pytest.approx(15.0)

        # Turn 1 expires -> both skipped, turn advances to 2
        res1 = await session.on_turn_timeout(expected_turn=1)
        assert res1 is not None
        assert res1.p1_skipped is True
        assert res1.p2_skipped is True
        assert session.turn_number == 2
        assert timers.get_turn_remaining(session.match_id) == pytest.approx(15.0)

        # Turn 2 expires via MatchTimerManager deterministic trigger
        await timers.fire_turn_timer(session.match_id)
        assert session.turn_number == 3

        # Turn 3 expires -> reaches max_consecutive_skips=3 -> ABORTED
        await timers.fire_turn_timer(session.match_id)
        assert session.status == MatchStatus.FINISHED
        assert session.outcome == MatchOutcome.ABORTED
        assert notifier.finished_by_user[p1] == (PlayerOutcome.ABORTED, 0)
        assert notifier.finished_by_user[p2] == (PlayerOutcome.ABORTED, 0)
        assert not mgr.is_in_match(p1)
        assert not mgr.is_in_match(p2)


async def test_disconnect_preserves_remainder_and_reconnect_resumes_for_both() -> None:
    notifier = _RecordingNotifier()
    lifecycle = _RecordingLifecycleHandler(notifier)
    cfg = MatchConfig(turn_timeout_sec=15.0, reconnect_timeout_sec=30.0)
    clock = _FakeClock()
    timers = MatchTimerManager(time_source=clock.monotonic, utc_now_source=clock.utc_now)
    mgr = GameSessionManager(
        notifier=notifier,
        lifecycle_handler=lifecycle,
        config=cfg,
        timer_manager=timers,
        time_source=clock.monotonic,
        utc_now_source=clock.utc_now,
    )

    p1, p2 = uuid4(), uuid4()
    session = await mgr.create_match(p1, p2, DifficultyLevel.EASY)

    # p2 submits move before p1 disconnects
    await mgr.submit_move(p2, Direction.UP)
    clock.advance(4.0)  # 11.0s left on turn timer

    await mgr.handle_disconnect(p1)
    assert session.status == MatchStatus.PAUSED
    assert timers.get_turn_remaining(session.match_id) == pytest.approx(11.0)
    assert ("on_match_status_changed", (session.match_id, MatchStatus.PAUSED)) in lifecycle.calls

    # Opponent receives player.disconnected with 30s reconnect deadline
    assert len(notifier.disconnected_deadlines) == 1
    opp_notified, rec_deadline = notifier.disconnected_deadlines[0]
    assert opp_notified == p2
    assert rec_deadline == clock.utc + timedelta(seconds=30)

    # Time passes during pause -> turn remainder MUST NOT decrease!
    clock.advance(10.0)
    assert timers.get_turn_remaining(session.match_id) == pytest.approx(11.0)

    # p1 reconnects at t+10s (< 30s)
    restored = await mgr.handle_reconnect(p1)
    assert session.status == MatchStatus.RUNNING
    assert timers.get_turn_remaining(session.match_id) == pytest.approx(11.0)
    assert ("on_match_status_changed", (session.match_id, MatchStatus.RUNNING)) in lifecycle.calls

    # Both players received player.reconnected; only returning p1 gets discovered_cells
    assert len(notifier.reconnected_states) == 2
    by_uid = dict(notifier.reconnected_states)
    assert by_uid[p1].discovered_cells is not None
    assert by_uid[p1] == restored
    assert by_uid[p2].discovered_cells is None
    assert by_uid[p2].waiting_for_opponent is True  # p2's pending move was preserved!
    assert by_uid[p2].turn_deadline_utc == clock.utc + timedelta(seconds=11)

    # Match continues cleanly when p1 submits move
    res = await mgr.submit_move(p1, Direction.RIGHT)
    assert res is not None
    await mgr.shutdown()


async def test_reconnect_timeout_tech_win_and_both_disconnected_aborted() -> None:
    notifier = _RecordingNotifier()
    lifecycle = _RecordingLifecycleHandler(notifier)
    clock = _FakeClock()
    timers = MatchTimerManager(time_source=clock.monotonic, utc_now_source=clock.utc_now)
    mgr = GameSessionManager(
        notifier=notifier,
        lifecycle_handler=lifecycle,
        config=MatchConfig(),
        timer_manager=timers,
        time_source=clock.monotonic,
        utc_now_source=clock.utc_now,
    )

    # Case 1: One disconnects and times out while opponent stays connected -> TECH_WIN
    p1, p2 = uuid4(), uuid4()
    s1 = await mgr.create_match(p1, p2, DifficultyLevel.MEDIUM)
    await mgr.handle_disconnect(p1)
    await timers.fire_reconnect_timer(s1.match_id, p1)
    assert s1.status == MatchStatus.FINISHED
    assert s1.outcome == MatchOutcome.TECH_WIN
    assert s1.winner_id == p2
    assert notifier.finished_by_user[p2] == (PlayerOutcome.TECH_WIN, 3)
    assert notifier.finished_by_user[p1] == (PlayerOutcome.TECH_LOSS, 0)
    assert not mgr.is_in_match(p1) and not mgr.is_in_match(p2)

    # Case 2: Both disconnect -> 1st returns -> stays PAUSED; both disconnect again & timeout -> ABORTED
    p3, p4 = uuid4(), uuid4()
    s2 = await mgr.create_match(p3, p4, DifficultyLevel.HARD)
    await mgr.handle_disconnect(p3)
    await mgr.handle_disconnect(p4)
    assert s2.status == MatchStatus.PAUSED
    # p3 returns while p4 is still offline -> stays PAUSED
    p3_state = await mgr.handle_reconnect(p3)
    assert p3_state.status == MatchStatus.PAUSED
    assert s2.status == MatchStatus.PAUSED
    # p3 disconnects again, then p4's reconnect timer expires -> ABORTED
    await mgr.handle_disconnect(p3)
    await timers.fire_reconnect_timer(s2.match_id, p4)
    assert s2.status == MatchStatus.FINISHED
    assert s2.outcome == MatchOutcome.ABORTED
    assert notifier.finished_by_user[p3] == (PlayerOutcome.ABORTED, 0)
    assert notifier.finished_by_user[p4] == (PlayerOutcome.ABORTED, 0)
    assert timers.active_task_count() == 0


async def test_fast_real_asyncio_timers_no_sleep_flakiness(
    fast_match_config: MatchConfig,
) -> None:
    notifier = _RecordingNotifier()
    lifecycle = _RecordingLifecycleHandler(notifier)
    # Give generous margin relative to fast_match_config (0.05s / 0.1s)
    cfg = fast_match_config.model_copy(
        update={"turn_timeout_sec": 0.04, "reconnect_timeout_sec": 0.08, "max_consecutive_skips": 2}
    )
    mgr = GameSessionManager(notifier=notifier, lifecycle_handler=lifecycle, config=cfg)

    p1, p2 = uuid4(), uuid4()
    session = await mgr.create_match(p1, p2, DifficultyLevel.EASY)

    # Wait up to 2s in small polls for 2 turn expirations -> ABORTED
    for _ in range(100):
        if session.status == MatchStatus.FINISHED:
            break
        await asyncio.sleep(0.02)

    assert session.status == MatchStatus.FINISHED
    assert session.outcome == MatchOutcome.ABORTED

    # Also test real reconnect timeout -> TECH_WIN
    p3, p4 = uuid4(), uuid4()
    s2 = await mgr.create_match(p3, p4, DifficultyLevel.EASY)
    await mgr.handle_disconnect(p3)
    for _ in range(100):
        if s2.status == MatchStatus.FINISHED:
            break
        await asyncio.sleep(0.02)

    assert s2.status == MatchStatus.FINISHED
    assert s2.outcome == MatchOutcome.TECH_WIN
    assert s2.winner_id == p4


async def test_broadcast_does_not_hold_lock_and_send_error_is_isolated() -> None:
    p1, p2 = uuid4(), uuid4()
    notifier = _RecordingNotifier()
    notifier.block_turn_state_for = p1
    notifier.fail_for_user = p2
    lifecycle = _RecordingLifecycleHandler(notifier)
    mgr = GameSessionManager(notifier=notifier, lifecycle_handler=lifecycle, config=MatchConfig())
    session = await mgr.create_match(p1, p2, DifficultyLevel.EASY)

    await mgr.submit_move(p1, Direction.UP)
    submit_task = asyncio.create_task(mgr.submit_move(p2, Direction.DOWN))

    # Wait until p1's send_turn_state is blocked inside broadcast
    await asyncio.wait_for(notifier.turn_state_entered.wait(), timeout=2.0)

    # Verify another coroutine can acquire session.lock immediately during blocked broadcast!
    assert not session.lock.locked()
    async with asyncio.timeout(0.5):
        async with session.lock:
            pass

    notifier.turn_state_release.set()
    await submit_task

    # Even though p2's send_turn_state failed, session continues running normally
    assert session.status == MatchStatus.RUNNING
    assert session.turn_number == 2
    await mgr.shutdown()

    # Also test per-socket send timeout isolation
    slow_p1, fast_p2 = uuid4(), uuid4()
    slow_notifier = _RecordingNotifier()
    slow_notifier.block_turn_state_for = slow_p1
    slow_mgr = GameSessionManager(
        notifier=slow_notifier,
        lifecycle_handler=_RecordingLifecycleHandler(slow_notifier),
        config=MatchConfig(),
        send_timeout_sec=0.03,
    )
    slow_session = await slow_mgr.create_match(slow_p1, fast_p2, DifficultyLevel.EASY)
    await slow_mgr.submit_move(slow_p1, Direction.UP)
    await slow_mgr.submit_move(fast_p2, Direction.DOWN)
    assert slow_session.turn_number == 2
    assert any(e[0] == "turn.state" and e[1] == fast_p2 for e in slow_notifier.events)
    slow_notifier.turn_state_release.set()
    await slow_mgr.shutdown()


async def test_turn_resolution_seconds_metric_and_1000_tick_benchmark_24x24() -> None:
    notifier = _RecordingNotifier()
    lifecycle = _RecordingLifecycleHandler(notifier)
    cfg = MatchConfig()  # 24x24 hard maze
    mgr = GameSessionManager(
        notifier=notifier,
        lifecycle_handler=lifecycle,
        config=cfg,
        # Uses default TURN_RESOLUTION_SECONDS observer!
    )
    p1, p2 = uuid4(), uuid4()
    session = await mgr.create_match(p1, p2, DifficultyLevel.HARD)
    assert (session.maze.width, session.maze.height) == (24, 24)

    before_count = TURN_RESOLUTION_SECONDS._sum.get()

    # Run 1000 turn resolutions on 24x24 (alternating UP/DOWN near start)
    t0 = time.perf_counter()
    for i in range(1000):
        # Keep match running even if close to exit by using on_turn_timeout with real moves
        d = Direction.UP if i % 2 == 0 else Direction.DOWN
        if session.status == MatchStatus.FINISHED:
            p1, p2 = uuid4(), uuid4()
            session = await mgr.create_match(p1, p2, DifficultyLevel.HARD)
        await session.accept_move(p1, d)
        await session.accept_move(p2, d)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    avg_tick_ms = elapsed_ms / 1000.0

    after_count = TURN_RESOLUTION_SECONDS._sum.get()
    assert after_count > before_count
    assert avg_tick_ms < 10.0

    await mgr.shutdown()


async def test_two_independent_matches_shutdown_and_no_dangling_tasks_or_secret_logs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO")
    notifier = _RecordingNotifier()
    lifecycle = _RecordingLifecycleHandler(notifier)
    mgr = GameSessionManager(notifier=notifier, lifecycle_handler=lifecycle, config=MatchConfig())

    p1, p2, p3, p4 = uuid4(), uuid4(), uuid4(), uuid4()
    s1 = await mgr.create_match(p1, p2, DifficultyLevel.EASY)
    s2 = await mgr.create_match(p3, p4, DifficultyLevel.HARD)

    assert len(mgr.active_matches) == 2
    assert mgr.is_in_match(p1) and mgr.is_in_match(p3)

    # Resolve 1 turn in s1 without affecting s2
    await mgr.submit_move(p1, Direction.RIGHT)
    await mgr.submit_move(p2, Direction.LEFT)
    assert s1.turn_number == 2
    assert s2.turn_number == 1

    # get_state_for works while active
    s2_state = await mgr.get_state_for(p3)
    assert s2_state.discovered_cells is not None

    # Graceful shutdown aborts both matches, empties registry, cancels all tasks
    await mgr.shutdown()
    assert s1.status == MatchStatus.FINISHED and s1.outcome == MatchOutcome.ABORTED
    assert s2.status == MatchStatus.FINISHED and s2.outcome == MatchOutcome.ABORTED
    assert len(mgr.active_matches) == 0
    assert len(mgr.user_to_match) == 0

    current = asyncio.current_task()
    remaining_tasks = [t for t in asyncio.all_tasks() if t is not current and not t.done()]
    assert remaining_tasks == []

    # Check structured logs do not contain any seed, walls, or coordinate structures
    captured = capsys.readouterr().out.strip()
    for line in captured.splitlines():
        if not line.startswith("{"):
            continue
        record = json.loads(line)
        assert "seed" not in record
        assert "walls" not in record
        assert "position" not in record
        for seed in lifecycle.seeds_seen:
            assert str(seed) not in line


async def test_active_matches_total_updates_on_start_finish_and_abort() -> None:
    notifier = _RecordingNotifier()
    lifecycle = _RecordingLifecycleHandler(notifier)
    clock = _FakeClock()
    timers = MatchTimerManager(time_source=clock.monotonic, utc_now_source=clock.utc_now)
    mgr = GameSessionManager(
        notifier=notifier,
        lifecycle_handler=lifecycle,
        config=MatchConfig(),
        timer_manager=timers,
        time_source=clock.monotonic,
        utc_now_source=clock.utc_now,
    )
    assert ACTIVE_MATCHES_TOTAL._value.get() == 0.0

    p1, p2, p3, p4 = uuid4(), uuid4(), uuid4(), uuid4()
    s1 = await mgr.create_match(p1, p2, DifficultyLevel.EASY)
    assert ACTIVE_MATCHES_TOTAL._value.get() == 1.0

    s2 = await mgr.create_match(p3, p4, DifficultyLevel.MEDIUM)
    assert ACTIVE_MATCHES_TOTAL._value.get() == 2.0

    # Natural finish (reconnect timeout -> TECH_WIN) decrements gauge back to 1
    await mgr.handle_disconnect(p1)
    await timers.fire_reconnect_timer(s1.match_id, p1)
    assert s1.status == MatchStatus.FINISHED
    assert ACTIVE_MATCHES_TOTAL._value.get() == 1.0

    # Force abort / shutdown decrements gauge back to 0
    await mgr.shutdown()
    assert s2.status == MatchStatus.FINISHED
    assert s2.outcome == MatchOutcome.ABORTED
    assert ACTIVE_MATCHES_TOTAL._value.get() == 0.0
