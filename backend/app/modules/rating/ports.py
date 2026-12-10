from typing import Protocol, runtime_checkable

from app.modules.rating.dto import LeaderboardPageCacheDTO


@runtime_checkable
class ILeaderboardCache(Protocol):
    """Outbound port for versioned leaderboard caching and invalidation (Assumption 8)."""

    async def get_page(self, page: int, page_size: int) -> LeaderboardPageCacheDTO | None:
        """Return cached leaderboard page if present, otherwise None."""
        ...

    async def set_page(self, page_dto: LeaderboardPageCacheDTO) -> None:
        """Store a leaderboard page in cache with configured TTL."""
        ...

    async def invalidate(self) -> None:
        """Invalidate cached leaderboard pages after rating-affecting changes."""
        ...


class NoopLeaderboardCache:
    """Default no-op ILeaderboardCache used in unit tests or when cache is disabled."""

    async def get_page(self, page: int, page_size: int) -> LeaderboardPageCacheDTO | None:
        """Always miss cache when caching is disabled."""
        return None

    async def set_page(self, page_dto: LeaderboardPageCacheDTO) -> None:
        """Do nothing when caching is disabled."""
        return

    async def invalidate(self) -> None:
        """Do nothing when leaderboard caching is disabled."""
        return
