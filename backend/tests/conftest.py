import os
from collections.abc import AsyncIterator

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key-for-pytest-min-32b")

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.session import get_async_engine, get_session_maker
from app.infrastructure.redis.client import create_redis_client


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """Provide a clean async SQLAlchemy session rolled back after each integration test."""
    engine = get_async_engine()
    session_maker = get_session_maker(engine)
    async with session_maker() as session:
        try:
            yield session
        finally:
            await session.rollback()
    await engine.dispose()


@pytest.fixture
async def redis_client() -> AsyncIterator[Redis]:
    """Provide an async Redis client closed after each integration test."""
    client = create_redis_client()
    try:
        yield client
    finally:
        await client.aclose()
