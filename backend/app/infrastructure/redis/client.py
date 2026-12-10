from redis.asyncio import BlockingConnectionPool, Redis

from app.core.config import get_settings


def create_redis_client(redis_url: str | None = None) -> Redis:
    """Create an async Redis 7 client backed by a blocking pool for high concurrency."""
    url = redis_url or get_settings().redis_url
    pool = BlockingConnectionPool.from_url(
        url,
        decode_responses=True,
        max_connections=256,
        timeout=5.0,
    )
    return Redis(connection_pool=pool)


async def ping_redis(client: Redis) -> bool:
    """Verify Redis connectivity via PING."""
    return bool(await client.ping())
