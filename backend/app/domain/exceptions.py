class DomainError(Exception):
    """Base exception for domain invariant violations."""


class ValidationError(DomainError):
    """Raised when domain input or invariant validation fails."""


class ConflictError(DomainError):
    """Raised on uniqueness or concurrent state conflicts."""


class ForbiddenError(DomainError):
    """Raised when an actor lacks permission for an action."""


class NotFoundError(DomainError):
    """Raised when a requested domain entity does not exist."""


class InvalidStateTransitionError(DomainError):
    """Raised when an entity lifecycle transition is not allowed."""


class UnauthorizedError(DomainError):
    """Raised when authentication credentials or tokens are missing or invalid."""


class AuthenticationError(UnauthorizedError):
    """Raised when login credentials are invalid."""


class AccountBlockedError(ForbiddenError):
    """Raised when a blocked account attempts to authenticate."""
