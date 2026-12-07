import ast
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import structlog

from app.domain.entities import User
from app.domain.enums import DifficultyLevel, UserRole, UserStatus
from app.modules.matchmaking.dto import EnqueueResult, EnqueueStatus, QueuePair
from app.modules.matchmaking.ports import IActiveMatchChecker, IMatchStarter, IQueueAdapter
from app.modules.matchmaking.service import (
    MatchmakingError,
    MatchmakingService,
    PairPlayersUnavailableError,
)


def _make_user(
    *,
    role: UserRole = UserRole.PLAYER,
    status: UserStatus = UserStatus.ACTIVE,
) -> User:
    return User(
        id=uuid4(),
        username=f"user_{uuid4().hex[:8]}",
        password_hash="argon2id$fake",
        role=role,
        status=status,
    )


class FakeQueueAdapter(IQueueAdapter):
    """In-memory fake queue adapter for deterministic unit tests of MatchmakingService."""

    def __init__(self) -> None:
        self.queues: dict[DifficultyLevel, list[UUID]] = {lvl: [] for lvl in DifficultyLevel}
        self.index: dict[UUID, DifficultyLevel] = {}

    async def enqueue_or_pair(self, user_id: UUID, level: DifficultyLevel) -> EnqueueResult:
        if user_id in self.index:
            return EnqueueResult(status=EnqueueStatus.ALREADY_QUEUED, level=self.index[user_id])
        queue = self.queues[level]
        while queue:
            candidate = queue.pop(0)
            if candidate != user_id and self.index.get(candidate) == level:
                self.index.pop(candidate, None)
                return EnqueueResult(
                    status=EnqueueStatus.PAIRED,
                    level=level,
                    pair=QueuePair(player1_id=candidate, player2_id=user_id, level=level),
                )
        queue.append(user_id)
        self.index[user_id] = level
        return EnqueueResult(status=EnqueueStatus.QUEUED, level=level)

    async def leave(self, user_id: UUID) -> bool:
        lvl = self.index.pop(user_id, None)
        if lvl is None:
            return False
        self.queues[lvl] = [uid for uid in self.queues[lvl] if uid != user_id]
        return True

    async def is_queued(self, user_id: UUID) -> bool:
        return user_id in self.index

    async def remove(self, user_id: UUID) -> bool:
        return await self.leave(user_id)

    async def restore_to_front(self, user_id: UUID, level: DifficultyLevel) -> bool:
        if user_id in self.index:
            return False
        self.queues[level].insert(0, user_id)
        self.index[user_id] = level
        return True


class FakeActiveMatchChecker(IActiveMatchChecker):
    def __init__(self, active_users: set[UUID] | None = None) -> None:
        self.active_users: set[UUID] = set(active_users or set())

    def is_in_match(self, user_id: UUID) -> bool:
        return user_id in self.active_users


class FakeMatchStarter(IMatchStarter):
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.started: list[tuple[UUID, UUID, DifficultyLevel]] = []

    async def start_match(
        self,
        player1_id: UUID,
        player2_id: UUID,
        level: DifficultyLevel,
    ) -> None:
        if self.fail:
            raise RuntimeError("Simulated match start failure")
        self.started.append((player1_id, player2_id, level))


def test_matchmaking_module_has_no_redis_or_fastapi_imports() -> None:
    forbidden = {"redis", "fastapi", "sqlalchemy", "asyncpg", "alembic", "starlette"}
    mm_dir = Path(__file__).resolve().parents[2] / "app" / "modules" / "matchmaking"

    for py_file in mm_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden, f"{py_file}: {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden, f"{py_file}: {node.module}"
                assert "game_engine" not in node.module, f"{py_file}: {node.module}"


async def test_join_pair_fifo_and_leave_idempotent() -> None:
    queue = FakeQueueAdapter()
    checker = FakeActiveMatchChecker()
    starter = FakeMatchStarter()
    service = MatchmakingService(
        queue_adapter=queue,
        active_match_checker=checker,
        match_starter=starter,
    )

    p1 = _make_user()
    p2 = _make_user(role=UserRole.MODERATOR)

    res1 = await service.join_queue(p1, "easy")
    assert res1.status == "queued"
    assert res1.level == DifficultyLevel.EASY
    assert res1.event is not None
    assert res1.event.type == "queue.joined"
    assert res1.event.payload.model_dump() == {"level": "easy"}

    res2 = await service.join_queue(p2, DifficultyLevel.EASY)
    assert res2.status == "paired"
    assert res2.player1_id == p1.id
    assert res2.player2_id == p2.id
    assert res2.event is None
    assert starter.started == [(p1.id, p2.id, DifficultyLevel.EASY)]

    leave_empty = await service.leave_queue(p1.id)
    assert leave_empty.removed is False
    assert leave_empty.event is None


async def test_join_validation_errors_and_moderator_allowed() -> None:
    queue = FakeQueueAdapter()
    checker = FakeActiveMatchChecker()
    starter = FakeMatchStarter()
    service = MatchmakingService(
        queue_adapter=queue,
        active_match_checker=checker,
        match_starter=starter,
    )

    blocked = _make_user(status=UserStatus.BLOCKED)
    with pytest.raises(MatchmakingError) as exc_blocked:
        await service.join_queue(blocked, "easy")
    assert exc_blocked.value.code == "USER_BLOCKED"

    admin = _make_user(role=UserRole.ADMIN)
    with pytest.raises(MatchmakingError) as exc_admin:
        await service.join_queue(admin, "easy")
    assert exc_admin.value.code == "FORBIDDEN_ROLE"

    player = _make_user()
    with pytest.raises(MatchmakingError) as exc_lvl:
        await service.join_queue(player, "impossible")
    assert exc_lvl.value.code == "INVALID_LEVEL"

    checker.active_users.add(player.id)
    with pytest.raises(MatchmakingError) as exc_match:
        await service.join_queue(player, "medium")
    assert exc_match.value.code == "ALREADY_IN_MATCH"
    checker.active_users.remove(player.id)

    await service.join_queue(player, "medium")
    with pytest.raises(MatchmakingError) as exc_dup_same:
        await service.join_queue(player, "medium")
    assert exc_dup_same.value.code == "ALREADY_IN_QUEUE"

    with pytest.raises(MatchmakingError) as exc_dup_other:
        await service.join_queue(player, "hard")
    assert exc_dup_other.value.code == "ALREADY_IN_QUEUE"


async def test_match_start_failure_restores_waiting_player_to_front() -> None:
    queue = FakeQueueAdapter()
    checker = FakeActiveMatchChecker()
    starter = FakeMatchStarter(fail=True)
    service = MatchmakingService(
        queue_adapter=queue,
        active_match_checker=checker,
        match_starter=starter,
    )

    p1 = _make_user()
    p2 = _make_user()
    p3 = _make_user()

    await service.join_queue(p1, "hard")
    with pytest.raises(MatchmakingError) as exc_fail:
        await service.join_queue(p2, "hard")
    assert exc_fail.value.code == "MATCH_START_FAILED"

    assert await queue.is_queued(p1.id) is True
    assert await queue.is_queued(p2.id) is False

    starter.fail = False
    res3 = await service.join_queue(p3, "hard")
    assert res3.status == "paired"
    assert res3.player1_id == p1.id
    assert res3.player2_id == p3.id


async def test_structlog_contains_only_user_id_level_and_event() -> None:
    queue = FakeQueueAdapter()
    checker = FakeActiveMatchChecker()
    starter = FakeMatchStarter()
    service = MatchmakingService(
        queue_adapter=queue,
        active_match_checker=checker,
        match_starter=starter,
    )

    p1 = _make_user()
    p2 = _make_user()

    with structlog.testing.capture_logs() as logs:
        await service.join_queue(p1, "easy")
        await service.leave_queue(p1.id)
        await service.join_queue(p1, "medium")
        await service.handle_disconnect(p1.id)
        await service.join_queue(p1, "hard")
        await service.join_queue(p2, "hard")

    assert len(logs) == 6
    allowed_keys = {"event", "log_level", "user_id", "level"}
    for entry in logs:
        assert set(entry.keys()).issubset(allowed_keys)
        assert "user_id" in entry
        assert "event" in entry
        assert p1.username not in str(entry)
        assert p2.username not in str(entry)


async def test_pair_players_unavailable_skips_disconnected_p1_and_keeps_p2_in_queue() -> None:
    queue = FakeQueueAdapter()
    checker = FakeActiveMatchChecker()

    class _UnavailableStarter(IMatchStarter):
        def __init__(self) -> None:
            self.calls = 0

        async def start_match(
            self,
            player1_id: UUID,
            player2_id: UUID,
            level: DifficultyLevel,
        ) -> None:
            self.calls += 1
            raise PairPlayersUnavailableError(player1_available=False, player2_available=True)

    starter = _UnavailableStarter()
    service = MatchmakingService(
        queue_adapter=queue,
        active_match_checker=checker,
        match_starter=starter,
    )

    p1 = _make_user()
    p2 = _make_user()
    await service.join_queue(p1, "easy")
    res = await service.join_queue(p2, "easy")
    assert res.status == "queued"
    assert starter.calls == 1
    assert await queue.is_queued(p1.id) is False
    assert await queue.is_queued(p2.id) is True
