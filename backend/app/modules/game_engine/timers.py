import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

TimeSource = Callable[[], float]
UtcNowSource = Callable[[], datetime]
TimerCallback = Callable[[], Awaitable[None]]


def _default_utc_now() -> datetime:
    return datetime.now(UTC)


async def _run_after(delay: float, callback: TimerCallback) -> None:
    try:
        if delay > 0:
            await asyncio.sleep(delay)
        await callback()
    except asyncio.CancelledError:
        return


def _cancel_non_current(task: asyncio.Task[None] | None) -> list[asyncio.Task[None]]:
    if task is None or task.done():
        return []
    current = asyncio.current_task()
    if task is current:
        return []
    task.cancel()
    return [task]


class MatchTimerManager:
    """Manages monotonic turn (15s) and per-player reconnect (30s) timers."""

    def __init__(
        self,
        time_source: TimeSource = time.monotonic,
        utc_now_source: UtcNowSource = _default_utc_now,
    ) -> None:
        self._time_source = time_source
        self._utc_now_source = utc_now_source

        self._turn_tasks: dict[UUID, asyncio.Task[None]] = {}
        self._turn_deadlines: dict[UUID, float] = {}
        self._turn_remaining: dict[UUID, float] = {}
        self._turn_callbacks: dict[UUID, TimerCallback] = {}

        self._reconnect_tasks: dict[tuple[UUID, UUID], asyncio.Task[None]] = {}
        self._reconnect_deadlines: dict[tuple[UUID, UUID], float] = {}
        self._reconnect_callbacks: dict[tuple[UUID, UUID], TimerCallback] = {}

        self._pending_cleanup_tasks: dict[UUID, list[asyncio.Task[None]]] = {}

    def start_turn_timer(
        self,
        match_id: UUID,
        sec: float,
        on_expire: TimerCallback | None = None,
    ) -> datetime:
        """Start (or restart) the turn timer for match_id and return UTC deadline."""
        if sec < 0:
            raise ValueError(f"Turn timer duration must be non-negative, got {sec}")
        old_task = self._turn_tasks.pop(match_id, None)
        cancelled = _cancel_non_current(old_task)
        if cancelled:
            self._pending_cleanup_tasks.setdefault(match_id, []).extend(cancelled)

        if on_expire is not None:
            self._turn_callbacks[match_id] = on_expire
        callback = self._turn_callbacks.get(match_id)
        if callback is None:
            raise ValueError("on_expire callback must be provided for turn timer")

        self._turn_remaining.pop(match_id, None)
        now_mono = self._time_source()
        self._turn_deadlines[match_id] = now_mono + sec
        self._turn_tasks[match_id] = asyncio.create_task(_run_after(sec, callback))
        return self._utc_now_source() + timedelta(seconds=sec)

    def pause_turn_timer(self, match_id: UUID) -> float:
        """Pause the running turn timer, preserving remaining monotonic seconds."""
        old_task = self._turn_tasks.pop(match_id, None)
        cancelled = _cancel_non_current(old_task)
        if cancelled:
            self._pending_cleanup_tasks.setdefault(match_id, []).extend(cancelled)

        deadline = self._turn_deadlines.pop(match_id, None)
        if deadline is None:
            return self._turn_remaining.get(match_id, 0.0)

        remaining = max(0.0, deadline - self._time_source())
        self._turn_remaining[match_id] = remaining
        return remaining

    def resume_turn_timer(
        self,
        match_id: UUID,
        on_expire: TimerCallback | None = None,
    ) -> datetime:
        """Resume a paused turn timer from its preserved remaining seconds."""
        remaining = self._turn_remaining.pop(match_id, 0.0)
        return self.start_turn_timer(match_id, remaining, on_expire=on_expire)

    def cancel_turn_timer(self, match_id: UUID) -> list[asyncio.Task[None]]:
        """Cancel any active or paused turn timer for match_id."""
        old_task = self._turn_tasks.pop(match_id, None)
        cancelled = _cancel_non_current(old_task)
        if cancelled:
            self._pending_cleanup_tasks.setdefault(match_id, []).extend(cancelled)
        self._turn_deadlines.pop(match_id, None)
        self._turn_remaining.pop(match_id, None)
        self._turn_callbacks.pop(match_id, None)
        return cancelled

    def get_turn_remaining(self, match_id: UUID) -> float:
        """Return remaining seconds on the active or paused turn timer."""
        deadline = self._turn_deadlines.get(match_id)
        if deadline is not None:
            return max(0.0, deadline - self._time_source())
        return max(0.0, self._turn_remaining.get(match_id, 0.0))

    def turn_deadline_mono(self, match_id: UUID) -> float | None:
        """Return monotonic deadline timestamp if turn timer is running, else None."""
        return self._turn_deadlines.get(match_id)

    def turn_deadline_utc(self, match_id: UUID) -> datetime:
        """Compute client-facing turn_deadline_utc from UTC now + monotonic remaining."""
        remaining = self.get_turn_remaining(match_id)
        return self._utc_now_source() + timedelta(seconds=remaining)

    def start_reconnect_timer(
        self,
        match_id: UUID,
        user_id: UUID,
        sec: float,
        on_expire: TimerCallback,
    ) -> datetime:
        """Start an independent reconnect timer for (match_id, user_id)."""
        if sec < 0:
            raise ValueError(f"Reconnect timer duration must be non-negative, got {sec}")
        key = (match_id, user_id)
        old_task = self._reconnect_tasks.pop(key, None)
        cancelled = _cancel_non_current(old_task)
        if cancelled:
            self._pending_cleanup_tasks.setdefault(match_id, []).extend(cancelled)

        self._reconnect_callbacks[key] = on_expire
        self._reconnect_deadlines[key] = self._time_source() + sec
        self._reconnect_tasks[key] = asyncio.create_task(_run_after(sec, on_expire))
        return self._utc_now_source() + timedelta(seconds=sec)

    def cancel_reconnect_timer(
        self,
        match_id: UUID,
        user_id: UUID,
    ) -> list[asyncio.Task[None]]:
        """Cancel the reconnect timer for (match_id, user_id)."""
        key = (match_id, user_id)
        old_task = self._reconnect_tasks.pop(key, None)
        cancelled = _cancel_non_current(old_task)
        if cancelled:
            self._pending_cleanup_tasks.setdefault(match_id, []).extend(cancelled)
        self._reconnect_deadlines.pop(key, None)
        self._reconnect_callbacks.pop(key, None)
        return cancelled

    def get_reconnect_remaining(self, match_id: UUID, user_id: UUID) -> float:
        """Return remaining seconds on the reconnect timer for (match_id, user_id)."""
        deadline = self._reconnect_deadlines.get((match_id, user_id))
        if deadline is None:
            return 0.0
        return max(0.0, deadline - self._time_source())

    def reconnect_deadline_utc(self, match_id: UUID, user_id: UUID) -> datetime:
        """Compute client-facing reconnect_deadline_utc from UTC now + monotonic remaining."""
        remaining = self.get_reconnect_remaining(match_id, user_id)
        return self._utc_now_source() + timedelta(seconds=remaining)

    def cancel_match_timers(self, match_id: UUID) -> list[asyncio.Task[None]]:
        """Cancel turn and all reconnect timers belonging to match_id."""
        cancelled: list[asyncio.Task[None]] = []
        cancelled.extend(self.cancel_turn_timer(match_id))

        matching_keys = [key for key in self._reconnect_tasks if key[0] == match_id]
        for _, uid in matching_keys:
            cancelled.extend(self.cancel_reconnect_timer(match_id, uid))

        # Clean up any remaining metadata for match_id without active task
        for key in [k for k in self._reconnect_deadlines if k[0] == match_id]:
            self._reconnect_deadlines.pop(key, None)
            self._reconnect_callbacks.pop(key, None)
        return cancelled

    async def aclose_match_timers(self, match_id: UUID) -> None:
        """Cancel and await all non-current timer tasks for match_id."""
        self.cancel_match_timers(match_id)
        tasks = self._pending_cleanup_tasks.pop(match_id, [])
        pending = [t for t in tasks if not t.done() and t is not asyncio.current_task()]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def aclose_all(self) -> None:
        """Cancel and await every timer task across all matches."""
        match_ids = (
            set(self._turn_tasks.keys())
            | {k[0] for k in self._reconnect_tasks}
            | set(self._pending_cleanup_tasks.keys())
        )
        for match_id in list(match_ids):
            await self.aclose_match_timers(match_id)

    async def fire_turn_timer(self, match_id: UUID) -> None:
        """Deterministically trigger turn expiration without sleeping (for tests)."""
        callback = self._turn_callbacks.get(match_id)
        task = self._turn_tasks.pop(match_id, None)
        for cancelled in _cancel_non_current(task):
            await asyncio.gather(cancelled, return_exceptions=True)
        self._turn_deadlines.pop(match_id, None)
        self._turn_remaining.pop(match_id, None)
        if callback is not None:
            await callback()

    async def fire_reconnect_timer(self, match_id: UUID, user_id: UUID) -> None:
        """Deterministically trigger reconnect expiration without sleeping (for tests)."""
        key = (match_id, user_id)
        callback = self._reconnect_callbacks.get(key)
        task = self._reconnect_tasks.pop(key, None)
        for cancelled in _cancel_non_current(task):
            await asyncio.gather(cancelled, return_exceptions=True)
        self._reconnect_deadlines.pop(key, None)
        if callback is not None:
            await callback()

    def active_task_count(self, match_id: UUID | None = None) -> int:
        """Return count of currently active non-done timer tasks."""
        if match_id is None:
            turn_count = sum(1 for t in self._turn_tasks.values() if not t.done())
            rec_count = sum(1 for t in self._reconnect_tasks.values() if not t.done())
            return turn_count + rec_count

        count = 0
        t = self._turn_tasks.get(match_id)
        if t is not None and not t.done():
            count += 1
        for (mid, _), rt in self._reconnect_tasks.items():
            if mid == match_id and not rt.done():
                count += 1
        return count
