from redis.asyncio import Redis

from app.core.config import get_settings


def create_redis_client(redis_url: str | None = None) -> Redis:
    """Create an async Redis 7 client."""
    url = redis_url or get_settings().redis_url
    return Redis.from_url(url, decode_responses=True)


async def ping_redis(client: Redis) -> bool:
    """Verify Redis connectivity via PING."""
    return bool(await client.ping())
