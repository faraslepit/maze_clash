from typing import Protocol, runtime_checkable


@runtime_checkable
class ILeaderboardCache(Protocol):
    """Outbound port for leaderboard cache invalidation (Assumption 8)."""

    async def invalidate(self) -> None:
        """Invalidate cached leaderboard pages after rating-affecting changes."""
        ...


class NoopLeaderboardCache:
    """Default no-op ILeaderboardCache used before Redis leaderboard cache is wired."""

    async def invalidate(self) -> None:
        """Do nothing when leaderboard caching is disabled."""
        return
