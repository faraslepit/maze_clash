from enum import StrEnum


class UserRole(StrEnum):
    """User roles defined by the RBAC model."""

    PLAYER = "PLAYER"
    MODERATOR = "MODERATOR"
    ADMIN = "ADMIN"


class UserStatus(StrEnum):
    """Account lifecycle states (ДС-3)."""

    ACTIVE = "ACTIVE"
    BLOCKED = "BLOCKED"


class MatchStatus(StrEnum):
    """Match lifecycle states (ДС-1)."""

    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    FINISHED = "FINISHED"
    CANCELLED = "CANCELLED"


class MatchOutcome(StrEnum):
    """Finished match outcomes (ДС-1, АД-4)."""

    WIN = "WIN"
    DRAW = "DRAW"
    TECH_WIN = "TECH_WIN"
    ABORTED = "ABORTED"


class DifficultyLevel(StrEnum):
    """Matchmaking difficulty levels (Д-02)."""

    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class Direction(StrEnum):
    """Player movement directions (Table 4)."""

    UP = "UP"
    DOWN = "DOWN"
    LEFT = "LEFT"
    RIGHT = "RIGHT"


class ComplaintStatus(StrEnum):
    """Complaint lifecycle states (ДС-2)."""

    SUBMITTED = "SUBMITTED"
    IN_REVIEW = "IN_REVIEW"
    RESOLVED = "RESOLVED"


class ComplaintDecision(StrEnum):
    """Final moderation decisions for a complaint (ДС-2, UC-14)."""

    BAN = "BAN"
    REJECT = "REJECT"
