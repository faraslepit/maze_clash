import asyncio
from collections.abc import AsyncIterator
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis

from app.core.config import get_settings
from app.domain.entities import User
from app.domain.enums import DifficultyLevel, UserRole, UserStatus
from app.infrastructure.redis.adapters import RedisCacheAndQueueAdapter
from app.infrastructure.redis.client import create_redis_client
from app.modules.matchmaking.dto import EnqueueStatus
from app.modules.matchmaking.ports import IActiveMatchChecker, IMatchStarter
from app.modules.matchmaking.service import MatchmakingError, MatchmakingService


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


def _make_user(
    *,
    role: UserRole = UserRole.PLAYER,
    status: UserStatus = UserStatus.ACTIVE,
) -> User:
    return User(
        id=uuid4(),
        username=f"player_{uuid4().hex[:8]}",
        password_hash="argon2id$test",
        role=role,
        status=status,
    )


class FakeActiveMatchChecker(IActiveMatchChecker):
    def __init__(self) -> None:
        self.active_users: set[UUID] = set()

    def is_in_match(self, user_id: UUID) -> bool:
        return user_id in self.active_users


class RecordingMatchStarter(IMatchStarter):
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.started_matches: list[tuple[UUID, UUID, DifficultyLevel]] = []

    async def start_match(
        self,
        player1_id: UUID,
        player2_id: UUID,
        level: DifficultyLevel,
    ) -> None:
        if self.fail:
            raise RuntimeError("Simulated DB/Engine error on match start")
        self.started_matches.append((player1_id, player2_id, level))


@pytest.fixture
async def isolated_redis() -> AsyncIterator[tuple[Redis, str]]:
    """Connect to the dedicated test Redis DB from settings and clean only test-prefix keys."""
    test_url = _build_isolated_test_redis_url()
    client = create_redis_client(test_url)
    key_prefix = f"test_mm_{uuid4().hex[:12]}"
    try:
        assert await client.ping() is True
        yield client, key_prefix
    finally:
        keys = [k async for k in client.scan_iter(match=f"{key_prefix}:*")]
        if keys:
            await client.delete(*keys)
        await client.aclose()


async def test_fifo_pairing_and_level_isolation(
    isolated_redis: tuple[Redis, str],
) -> None:
    redis, prefix = isolated_redis
    adapter = RedisCacheAndQueueAdapter(redis, key_prefix=prefix, index_ttl_sec=3600)
    checker = FakeActiveMatchChecker()
    starter = RecordingMatchStarter()
    service = MatchmakingService(
        queue_adapter=adapter,
        active_match_checker=checker,
        match_starter=starter,
    )

    p1 = _make_user()
    p2 = _make_user()
    p3 = _make_user()
    p_med = _make_user()
    p_hard = _make_user()

    res_med = await service.join_queue(p_med, "medium")
    res_hard = await service.join_queue(p_hard, "hard")
    assert res_med.status == "queued"
    assert res_hard.status == "queued"

    res1 = await service.join_queue(p1, "easy")
    assert res1.status == "queued"
    assert res1.event is not None and res1.event.type == "queue.joined"

    res2 = await service.join_queue(p2, "easy")
    assert res2.status == "paired"
    assert res2.player1_id == p1.id
    assert res2.player2_id == p2.id
    assert res2.event is None
    assert starter.started_matches == [(p1.id, p2.id, DifficultyLevel.EASY)]

    res3 = await service.join_queue(p3, "easy")
    assert res3.status == "queued"
    assert await adapter.is_queued(p_med.id) is True
    assert await adapter.is_queued(p_hard.id) is True
    assert await adapter.is_queued(p3.id) is True
    assert await adapter.is_queued(p1.id) is False
    assert await adapter.is_queued(p2.id) is False


async def test_fifo_queue_order_and_cross_level_isolation(
    isolated_redis: tuple[Redis, str],
) -> None:
    redis, prefix = isolated_redis
    adapter = RedisCacheAndQueueAdapter(redis, key_prefix=prefix, index_ttl_sec=3600)
    checker = FakeActiveMatchChecker()
    starter = RecordingMatchStarter()
    service = MatchmakingService(
        queue_adapter=adapter,
        active_match_checker=checker,
        match_starter=starter,
    )

    p_easy = _make_user()
    p_med = _make_user()
    p_hard = _make_user()

    r_easy = await service.join_queue(p_easy, "easy")
    r_med = await service.join_queue(p_med, "medium")
    r_hard = await service.join_queue(p_hard, "hard")

    assert r_easy.status == "queued"
    assert r_easy.event is not None and r_easy.event.type == "queue.joined"
    assert r_med.status == "queued"
    assert r_hard.status == "queued"
    assert starter.started_matches == []

    # Verify strict FIFO when a pre-seeded queue has [u1, u2] and u3, u4 arrive
    u1, u2, u3, u4 = uuid4(), uuid4(), uuid4(), uuid4()
    await redis.rpush(adapter.queue_key(DifficultyLevel.EASY), str(u1), str(u2))
    await redis.set(adapter.player_key(u1), "easy", ex=3600)
    await redis.set(adapter.player_key(u2), "easy", ex=3600)

    pair1 = await adapter.enqueue_or_pair(u3, DifficultyLevel.EASY)
    assert pair1.status == EnqueueStatus.PAIRED
    assert pair1.pair is not None
    # p_easy was ahead of u1 and u2, so u3 pairs with p_easy first (FIFO)
    assert pair1.pair.player1_id == p_easy.id
    assert pair1.pair.player2_id == u3

    pair2 = await adapter.enqueue_or_pair(u4, DifficultyLevel.EASY)
    assert pair2.status == EnqueueStatus.PAIRED
    assert pair2.pair is not None
    assert pair2.pair.player1_id == u1
    assert pair2.pair.player2_id == u4

    # u2 remains at head of easy; p_med and p_hard remain in medium and hard
    assert await redis.lrange(adapter.queue_key(DifficultyLevel.EASY), 0, -1) == [str(u2)]
    assert await redis.lrange(adapter.queue_key(DifficultyLevel.MEDIUM), 0, -1) == [str(p_med.id)]
    assert await redis.lrange(adapter.queue_key(DifficultyLevel.HARD), 0, -1) == [str(p_hard.id)]


async def test_leave_queue_and_disconnect_are_idempotent(
    isolated_redis: tuple[Redis, str],
) -> None:
    redis, prefix = isolated_redis
    adapter = RedisCacheAndQueueAdapter(redis, key_prefix=prefix, index_ttl_sec=3600)
    service = MatchmakingService(
        queue_adapter=adapter,
        active_match_checker=FakeActiveMatchChecker(),
        match_starter=RecordingMatchStarter(),
    )

    p1 = _make_user()
    await service.join_queue(p1, "easy")
    assert await adapter.is_queued(p1.id) is True

    leave1 = await service.leave_queue(p1.id)
    assert leave1.removed is True
    assert leave1.event is not None
    assert leave1.event.type == "queue.left"
    assert await adapter.is_queued(p1.id) is False
    assert await redis.llen(adapter.queue_key(DifficultyLevel.EASY)) == 0

    leave2 = await service.leave_queue(p1.id)
    assert leave2.removed is False
    assert leave2.event is None
    assert await redis.llen(adapter.queue_key(DifficultyLevel.EASY)) == 0

    p2 = _make_user()
    await service.join_queue(p2, "medium")
    assert await adapter.is_queued(p2.id) is True
    assert await service.handle_disconnect(p2.id) is True
    assert await adapter.is_queued(p2.id) is False
    assert await redis.llen(adapter.queue_key(DifficultyLevel.MEDIUM)) == 0
    assert await service.handle_disconnect(p2.id) is False


async def test_rejects_duplicate_queue_active_match_blocked_admin_and_invalid_level(
    isolated_redis: tuple[Redis, str],
) -> None:
    redis, prefix = isolated_redis
    adapter = RedisCacheAndQueueAdapter(redis, key_prefix=prefix, index_ttl_sec=3600)
    checker = FakeActiveMatchChecker()
    starter = RecordingMatchStarter()
    service = MatchmakingService(
        queue_adapter=adapter,
        active_match_checker=checker,
        match_starter=starter,
    )

    p1 = _make_user()
    await service.join_queue(p1, "easy")

    with pytest.raises(MatchmakingError) as exc_same:
        await service.join_queue(p1, "easy")
    assert exc_same.value.code == "ALREADY_IN_QUEUE"

    with pytest.raises(MatchmakingError) as exc_other:
        await service.join_queue(p1, "hard")
    assert exc_other.value.code == "ALREADY_IN_QUEUE"

    p_in_match = _make_user()
    checker.active_users.add(p_in_match.id)
    with pytest.raises(MatchmakingError) as exc_match:
        await service.join_queue(p_in_match, "easy")
    assert exc_match.value.code == "ALREADY_IN_MATCH"

    blocked = _make_user(status=UserStatus.BLOCKED)
    with pytest.raises(MatchmakingError) as exc_blocked:
        await service.join_queue(blocked, "easy")
    assert exc_blocked.value.code == "USER_BLOCKED"

    admin = _make_user(role=UserRole.ADMIN)
    with pytest.raises(MatchmakingError) as exc_admin:
        await service.join_queue(admin, "easy")
    assert exc_admin.value.code == "FORBIDDEN_ROLE"

    p_bad_lvl = _make_user()
    with pytest.raises(MatchmakingError) as exc_lvl:
        await service.join_queue(p_bad_lvl, "extreme")
    assert exc_lvl.value.code == "INVALID_LEVEL"


async def test_self_match_is_impossible_even_under_concurrency_or_stale_entry(
    isolated_redis: tuple[Redis, str],
) -> None:
    redis, prefix = isolated_redis
    adapter = RedisCacheAndQueueAdapter(redis, key_prefix=prefix, index_ttl_sec=3600)
    starter = RecordingMatchStarter()
    service = MatchmakingService(
        queue_adapter=adapter,
        active_match_checker=FakeActiveMatchChecker(),
        match_starter=starter,
    )

    same_user = _make_user()
    results = await asyncio.gather(
        *(service.join_queue(same_user, "easy") for _ in range(20)),
        return_exceptions=True,
    )
    succeeded = [r for r in results if not isinstance(r, BaseException)]
    errors = [r for r in results if isinstance(r, MatchmakingError)]
    assert len(succeeded) == 1
    assert succeeded[0].status == "queued"
    assert len(errors) == 19
    assert all(e.code == "ALREADY_IN_QUEUE" for e in errors)
    assert starter.started_matches == []

    # Even if a stale list entry existed without an index key, self-match cannot happen
    ghost_id = uuid4()
    await redis.rpush(adapter.queue_key(DifficultyLevel.HARD), str(ghost_id))
    res = await adapter.enqueue_or_pair(ghost_id, DifficultyLevel.HARD)
    assert res.status == EnqueueStatus.QUEUED
    assert await redis.lrange(adapter.queue_key(DifficultyLevel.HARD), 0, -1) == [str(ghost_id)]


async def test_ttl_on_index_key_and_stale_zombie_candidate_skipped(
    isolated_redis: tuple[Redis, str],
) -> None:
    redis, prefix = isolated_redis
    adapter = RedisCacheAndQueueAdapter(redis, key_prefix=prefix, index_ttl_sec=3600)

    p1 = uuid4()
    res = await adapter.enqueue_or_pair(p1, DifficultyLevel.EASY)
    assert res.status == EnqueueStatus.QUEUED

    ttl = await redis.ttl(adapter.player_key(p1))
    assert 3500 < ttl <= 3600

    # Simulate an expired zombie entry in the list whose index key no longer exists
    zombie_id = uuid4()
    await redis.lpush(adapter.queue_key(DifficultyLevel.EASY), str(zombie_id))
    p2 = uuid4()
    res2 = await adapter.enqueue_or_pair(p2, DifficultyLevel.EASY)
    assert res2.status == EnqueueStatus.PAIRED
    assert res2.pair is not None
    assert res2.pair.player1_id == p1
    assert res2.pair.player2_id == p2
    assert await redis.llen(adapter.queue_key(DifficultyLevel.EASY)) == 0


async def test_match_start_failure_restores_waiting_player_in_redis(
    isolated_redis: tuple[Redis, str],
) -> None:
    redis, prefix = isolated_redis
    adapter = RedisCacheAndQueueAdapter(redis, key_prefix=prefix, index_ttl_sec=3600)
    starter = RecordingMatchStarter(fail=True)
    service = MatchmakingService(
        queue_adapter=adapter,
        active_match_checker=FakeActiveMatchChecker(),
        match_starter=starter,
    )

    p1 = _make_user()
    p2 = _make_user()
    p3 = _make_user()

    await service.join_queue(p1, "medium")
    with pytest.raises(MatchmakingError) as exc_fail:
        await service.join_queue(p2, "medium")
    assert exc_fail.value.code == "MATCH_START_FAILED"

    assert await adapter.is_queued(p1.id) is True
    assert await adapter.is_queued(p2.id) is False
    assert await redis.lrange(adapter.queue_key(DifficultyLevel.MEDIUM), 0, -1) == [str(p1.id)]

    starter.fail = False
    res3 = await service.join_queue(p3, "medium")
    assert res3.status == "paired"
    assert res3.player1_id == p1.id
    assert res3.player2_id == p3.id
    assert await redis.llen(adapter.queue_key(DifficultyLevel.MEDIUM)) == 0


async def test_concurrent_20_players_same_level_produce_10_disjoint_pairs(
    isolated_redis: tuple[Redis, str],
) -> None:
    redis, prefix = isolated_redis
    adapter = RedisCacheAndQueueAdapter(redis, key_prefix=prefix, index_ttl_sec=3600)
    starter = RecordingMatchStarter()
    service = MatchmakingService(
        queue_adapter=adapter,
        active_match_checker=FakeActiveMatchChecker(),
        match_starter=starter,
    )

    players = [_make_user() for _ in range(20)]
    results = await asyncio.gather(*(service.join_queue(p, "easy") for p in players))

    queued_count = sum(1 for r in results if r.status == "queued")
    paired_count = sum(1 for r in results if r.status == "paired")
    assert queued_count == 10
    assert paired_count == 10

    assert len(starter.started_matches) == 10
    seen_ids: list[UUID] = []
    for p1_id, p2_id, lvl in starter.started_matches:
        assert p1_id != p2_id
        assert lvl == DifficultyLevel.EASY
        seen_ids.extend([p1_id, p2_id])

    assert len(seen_ids) == 20
    assert set(seen_ids) == {p.id for p in players}
    assert await redis.llen(adapter.queue_key(DifficultyLevel.EASY)) == 0
    for p in players:
        assert await adapter.is_queued(p.id) is False


async def test_concurrent_mixed_three_levels_simultaneously(
    isolated_redis: tuple[Redis, str],
) -> None:
    redis, prefix = isolated_redis
    adapter = RedisCacheAndQueueAdapter(redis, key_prefix=prefix, index_ttl_sec=3600)
    starter = RecordingMatchStarter()
    service = MatchmakingService(
        queue_adapter=adapter,
        active_match_checker=FakeActiveMatchChecker(),
        match_starter=starter,
    )

    by_level: dict[DifficultyLevel, list[User]] = {
        DifficultyLevel.EASY: [_make_user() for _ in range(10)],
        DifficultyLevel.MEDIUM: [_make_user() for _ in range(10)],
        DifficultyLevel.HARD: [_make_user() for _ in range(10)],
    }
    tasks = [
        service.join_queue(user, lvl)
        for lvl, users in by_level.items()
        for user in users
    ]
    await asyncio.gather(*tasks)

    assert len(starter.started_matches) == 15
    for lvl, users in by_level.items():
        lvl_matches = [m for m in starter.started_matches if m[2] == lvl]
        assert len(lvl_matches) == 5
        matched_ids = [uid for p1, p2, _ in lvl_matches for uid in (p1, p2)]
        assert len(matched_ids) == 10
        assert set(matched_ids) == {u.id for u in users}
        assert await redis.llen(adapter.queue_key(lvl)) == 0


async def test_adapter_uses_settings_prefix_and_ttl_by_default(
    isolated_redis: tuple[Redis, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis, prefix = isolated_redis
    monkeypatch.setenv("REDIS_KEY_PREFIX", prefix)
    monkeypatch.setenv("REDIS_QUEUE_INDEX_TTL_SEC", "1800")
    get_settings.cache_clear()
    try:
        adapter = RedisCacheAndQueueAdapter(redis)
        uid = uuid4()
        assert adapter.queue_key(DifficultyLevel.EASY) == f"{prefix}:mm:queue:easy"
        assert adapter.player_key(uid) == f"{prefix}:mm:player:{uid}"

        res = await adapter.enqueue_or_pair(uid, DifficultyLevel.EASY)
        assert res.status == EnqueueStatus.QUEUED
        ttl = await redis.ttl(adapter.player_key(uid))
        assert 1700 < ttl <= 1800
    finally:
        get_settings.cache_clear()
