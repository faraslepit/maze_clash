from abc import ABC, abstractmethod
from uuid import UUID

from app.domain.entities import AuditLog, Complaint, Match, User
from app.domain.enums import (
    ComplaintDecision,
    MatchOutcome,
    MatchStatus,
    UserRole,
    UserStatus,
)


class IUserRepository(ABC):
    """Abstract repository interface for User persistence."""

    @abstractmethod
    async def get_by_id(self, user_id: UUID) -> User | None:
        """Fetch user by primary key."""

    @abstractmethod
    async def get_by_login_ci(self, username: str) -> User | None:
        """Fetch user by case-insensitive username."""

    @abstractmethod
    async def create(self, user: User) -> User:
        """Persist a new user."""

    @abstractmethod
    async def update_status(self, user_id: UUID, status: UserStatus) -> User:
        """Update user account status."""

    @abstractmethod
    async def update_role(self, user_id: UUID, role: UserRole) -> User:
        """Update user role."""

    @abstractmethod
    async def list_users(self, query: str | None = None) -> list[User]:
        """List users optionally filtered by username substring."""

    @abstractmethod
    async def list_leaderboard(self, page: int, page_size: int) -> tuple[list[User], int]:
        """Return paginated active non-admin users ordered by points DESC, username ASC."""

    @abstractmethod
    async def get_leaderboard_rank(self, user_id: UUID) -> tuple[User, int] | None:
        """Return (user, 1-based rank) in the unified leaderboard if eligible, else None."""


class IMatchRepository(ABC):
    """Abstract repository interface for Match persistence."""

    @abstractmethod
    async def get_by_id(self, match_id: UUID) -> Match | None:
        """Fetch match by primary key."""

    @abstractmethod
    async def create_match(self, match: Match) -> Match:
        """Persist a newly started match."""

    @abstractmethod
    async def update_status(self, match_id: UUID, status: MatchStatus) -> None:
        """Update match status (e.g., RUNNING <-> PAUSED)."""

    @abstractmethod
    async def save_with_points(
        self,
        match_id: UUID,
        outcome: MatchOutcome,
        winner_id: UUID | None,
        p1_points: int,
        p2_points: int,
    ) -> Match:
        """Atomically finalize match and add rating points to both players."""

    @abstractmethod
    async def cancel_and_revert_points(
        self,
        match_id: UUID,
        admin_id: UUID,
        reason: str,
    ) -> Match:
        """Atomically cancel finished match and subtract previously awarded points."""

    @abstractmethod
    async def list_matches(self, status_filter: MatchStatus | None = None) -> list[Match]:
        """List matches optionally filtered by status."""

    @abstractmethod
    async def get_user_history(self, user_id: UUID) -> list[Match]:
        """Return finished/cancelled matches for a user ordered by finished_at DESC."""


class IComplaintRepository(ABC):
    """Abstract repository interface for Complaint persistence."""

    @abstractmethod
    async def create(self, complaint: Complaint) -> Complaint:
        """Persist a new complaint."""

    @abstractmethod
    async def get_by_id(self, complaint_id: UUID) -> Complaint | None:
        """Fetch complaint by primary key."""

    @abstractmethod
    async def list_submitted(self) -> list[Complaint]:
        """List complaints in SUBMITTED status."""

    @abstractmethod
    async def list_in_review_by_moderator(self, mod_id: UUID) -> list[Complaint]:
        """List complaints currently IN_REVIEW assigned to mod_id."""

    @abstractmethod
    async def claim_atomic(self, complaint_id: UUID, mod_id: UUID) -> bool:
        """Atomically claim a SUBMITTED complaint for a moderator."""

    @abstractmethod
    async def resolve(
        self,
        complaint_id: UUID,
        mod_id: UUID,
        decision: ComplaintDecision,
    ) -> Complaint:
        """Persist final complaint decision."""

    @abstractmethod
    async def release_by_moderator(self, mod_id: UUID) -> int:
        """Return all IN_REVIEW complaints held by mod_id back to SUBMITTED."""

    @abstractmethod
    async def list_reported_match_ids(self, reporter_id: UUID) -> set[UUID]:
        """Return set of match IDs already reported by reporter_id."""


class IAuditRepository(ABC):
    """Abstract append-only repository interface for AuditLog."""

    @abstractmethod
    async def append(self, log: AuditLog) -> AuditLog:
        """Insert an immutable audit log record."""
