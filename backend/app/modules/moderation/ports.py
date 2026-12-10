from typing import Protocol, runtime_checkable


@runtime_checkable
class ILeaderboardInvalidator(Protocol):
    """Outbound port for invalidating leaderboard cache after moderation bans."""

    async def invalidate(self) -> None:
        """Invalidate cached leaderboard pages."""
        ...


class NoopLeaderboardInvalidator:
    """Default no-op invalidator used when cache is disabled."""

    async def invalidate(self) -> None:
        """Do nothing."""
        return
