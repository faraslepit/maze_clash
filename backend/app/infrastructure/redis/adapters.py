from uuid import UUID

import structlog
from redis.asyncio import Redis

from app.core.config import get_settings
from app.domain.enums import DifficultyLevel
from app.modules.matchmaking.dto import EnqueueResult, EnqueueStatus, QueuePair
from app.modules.rating.dto import LeaderboardPageCacheDTO

logger = structlog.get_logger(__name__)

_ENQUEUE_OR_PAIR_LUA = """
local queue_key = KEYS[1]
local player_key = KEYS[2]
local user_id = ARGV[1]
local level = ARGV[2]
local ttl_sec = tonumber(ARGV[3])
local player_prefix = ARGV[4]

local existing_level = redis.call('GET', player_key)
if existing_level then
    return {'ALREADY_QUEUED', existing_level}
end

redis.call('LREM', queue_key, 0, user_id)

while true do
    local candidate = redis.call('LPOP', queue_key)
    if not candidate then
        break
    end
    if candidate ~= user_id then
        local candidate_key = player_prefix .. candidate
        local candidate_level = redis.call('GET', candidate_key)
        if candidate_level == level then
            redis.call('DEL', candidate_key)
            return {'PAIRED', candidate}
        end
    end
end

redis.call('RPUSH', queue_key, user_id)
redis.call('SET', player_key, level, 'EX', ttl_sec)
return {'QUEUED', level}
"""

_REMOVE_FROM_QUEUE_LUA = """
local player_key = KEYS[1]
local user_id = ARGV[1]

local level = redis.call('GET', player_key)
if not level then
    redis.call('LREM', KEYS[2], 0, user_id)
    redis.call('LREM', KEYS[3], 0, user_id)
    redis.call('LREM', KEYS[4], 0, user_id)
    return 0
end

if level == 'easy' then
    redis.call('LREM', KEYS[2], 0, user_id)
elseif level == 'medium' then
    redis.call('LREM', KEYS[3], 0, user_id)
elseif level == 'hard' then
    redis.call('LREM', KEYS[4], 0, user_id)
end

redis.call('DEL', player_key)
return 1
"""

_RESTORE_TO_FRONT_LUA = """
local queue_key = KEYS[1]
local player_key = KEYS[2]
local user_id = ARGV[1]
local level = ARGV[2]
local ttl_sec = tonumber(ARGV[3])

if redis.call('EXISTS', player_key) == 1 then
    return 0
end

redis.call('LREM', queue_key, 0, user_id)
redis.call('LPUSH', queue_key, user_id)
redis.call('SET', player_key, level, 'EX', ttl_sec)
return 1
"""


def _decode_str(value: str | bytes) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)


class RedisCacheAndQueueAdapter:
    """Redis 7 adapter implementing IQueueAdapter (Lua) and ILeaderboardCache (versioned)."""

    def __init__(
        self,
        redis: Redis,
        *,
        key_prefix: str | None = None,
        index_ttl_sec: int | None = None,
        leaderboard_ttl_sec: int | None = None,
    ) -> None:
        if key_prefix is None or index_ttl_sec is None or leaderboard_ttl_sec is None:
            settings = get_settings()
            if key_prefix is None:
                key_prefix = settings.redis_key_prefix
            if index_ttl_sec is None:
                index_ttl_sec = settings.redis_queue_index_ttl_sec
            if leaderboard_ttl_sec is None:
                leaderboard_ttl_sec = settings.redis_leaderboard_ttl_sec

        cleaned_prefix = key_prefix.rstrip(":")
        if not cleaned_prefix:
            raise ValueError("key_prefix must be non-empty")
        if index_ttl_sec <= 0:
            raise ValueError("index_ttl_sec must be positive")
        if leaderboard_ttl_sec <= 0:
            raise ValueError("leaderboard_ttl_sec must be positive")

        self._redis = redis
        self._key_prefix = cleaned_prefix
        self._index_ttl_sec = index_ttl_sec
        self._leaderboard_ttl_sec = leaderboard_ttl_sec
        self._enqueue_script = self._redis.register_script(_ENQUEUE_OR_PAIR_LUA)
        self._remove_script = self._redis.register_script(_REMOVE_FROM_QUEUE_LUA)
        self._restore_script = self._redis.register_script(_RESTORE_TO_FRONT_LUA)

    def queue_key(self, level: DifficultyLevel) -> str:
        """Return the Redis list key for a difficulty level queue."""
        return f"{self._key_prefix}:mm:queue:{level.value}"

    def player_key(self, user_id: UUID) -> str:
        """Return the Redis string index key mapping a queued player to their level."""
        return f"{self._key_prefix}:mm:player:{user_id}"

    @property
    def _player_key_prefix(self) -> str:
        return f"{self._key_prefix}:mm:player:"

    async def enqueue_or_pair(self, user_id: UUID, level: DifficultyLevel) -> EnqueueResult:
        """Atomically enqueue user_id or extract a waiting opponent in FIFO order."""
        raw_result = await self._enqueue_script(
            keys=[self.queue_key(level), self.player_key(user_id)],
            args=[
                str(user_id),
                level.value,
                str(self._index_ttl_sec),
                self._player_key_prefix,
            ],
        )
        status_raw = _decode_str(raw_result[0])
        detail_raw = _decode_str(raw_result[1])

        if status_raw == "ALREADY_QUEUED":
            return EnqueueResult(
                status=EnqueueStatus.ALREADY_QUEUED,
                level=DifficultyLevel(detail_raw),
            )
        if status_raw == "PAIRED":
            opponent_id = UUID(detail_raw)
            return EnqueueResult(
                status=EnqueueStatus.PAIRED,
                level=level,
                pair=QueuePair(player1_id=opponent_id, player2_id=user_id, level=level),
            )
        if status_raw == "QUEUED":
            return EnqueueResult(
                status=EnqueueStatus.QUEUED,
                level=level,
            )
        raise RuntimeError(f"Unexpected Lua script status: {status_raw}")

    async def leave(self, user_id: UUID) -> bool:
        """Atomically remove user_id from their queue; return True if removed."""
        removed = await self._remove_script(
            keys=[
                self.player_key(user_id),
                self.queue_key(DifficultyLevel.EASY),
                self.queue_key(DifficultyLevel.MEDIUM),
                self.queue_key(DifficultyLevel.HARD),
            ],
            args=[str(user_id)],
        )
        return bool(int(removed))

    async def is_queued(self, user_id: UUID) -> bool:
        """Return True if user_id currently has an active queue index key."""
        return bool(await self._redis.exists(self.player_key(user_id)))

    async def remove(self, user_id: UUID) -> bool:
        """Idempotently remove user_id from any queue on WebSocket disconnect."""
        return await self.leave(user_id)

    async def restore_to_front(self, user_id: UUID, level: DifficultyLevel) -> bool:
        """Atomically restore a popped player to the front of the queue on match start failure."""
        restored = await self._restore_script(
            keys=[self.queue_key(level), self.player_key(user_id)],
            args=[str(user_id), level.value, str(self._index_ttl_sec)],
        )
        return bool(int(restored))

    def leaderboard_version_key(self) -> str:
        """Return the Redis key storing the current leaderboard cache version."""
        return f"{self._key_prefix}:leaderboard:version"

    def leaderboard_page_key(self, version: int, page: int, page_size: int) -> str:
        """Return the versioned Redis key for a cached leaderboard page."""
        return f"{self._key_prefix}:leaderboard:v{version}:page:{page}:size:{page_size}"

    async def _get_leaderboard_version(self) -> int:
        raw = await self._redis.get(self.leaderboard_version_key())
        if raw is None:
            return 0
        return int(_decode_str(raw))

    async def get_page(self, page: int, page_size: int) -> LeaderboardPageCacheDTO | None:
        """Return cached leaderboard page or None on miss / transient Redis failure."""
        try:
            version = await self._get_leaderboard_version()
            raw = await self._redis.get(self.leaderboard_page_key(version, page, page_size))
            if raw is None:
                return None
            return LeaderboardPageCacheDTO.model_validate_json(_decode_str(raw))
        except Exception as exc:  # noqa: BLE001
            logger.warning("leaderboard_cache_get_failed", exc_type=type(exc).__name__)
            return None

    async def set_page(self, page_dto: LeaderboardPageCacheDTO) -> None:
        """Store leaderboard page in Redis with configured TTL (soft-degrading on failure)."""
        try:
            version = await self._get_leaderboard_version()
            key = self.leaderboard_page_key(version, page_dto.page, page_dto.page_size)
            await self._redis.set(
                key,
                page_dto.model_dump_json(),
                ex=self._leaderboard_ttl_sec,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("leaderboard_cache_set_failed", exc_type=type(exc).__name__)

    async def invalidate(self) -> None:
        """Invalidate leaderboard cache in O(1) via INCR on version counter."""
        try:
            await self._redis.incr(self.leaderboard_version_key())
        except Exception as exc:  # noqa: BLE001
            logger.warning("leaderboard_cache_invalidate_failed", exc_type=type(exc).__name__)
