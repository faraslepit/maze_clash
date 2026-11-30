import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from jwt import InvalidTokenError

from app.core.config import get_settings
from app.domain.enums import UserRole
from app.domain.exceptions import UnauthorizedError

_password_hasher = PasswordHasher()


@dataclass(frozen=True)
class TokenPayload:
    """Decoded and validated JWT access token claims."""

    user_id: UUID
    role: UserRole
    expires_at: datetime


def _hash_sync(password: str) -> str:
    return _password_hasher.hash(password)


def _verify_sync(password: str, password_hash: str) -> bool:
    if not password_hash:
        return False
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


async def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id in a worker thread."""
    return await asyncio.to_thread(_hash_sync, password)


async def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash in a worker thread."""
    return await asyncio.to_thread(_verify_sync, password, password_hash)


def create_access_token(
    user_id: UUID,
    role: UserRole,
    secret_key: str | None = None,
    expire_minutes: int | None = None,
    algorithm: str | None = None,
) -> str:
    """Issue a signed HS256 JWT access token for an authenticated user."""
    settings = get_settings() if (secret_key is None or expire_minutes is None or algorithm is None) else None
    resolved_secret = secret_key if secret_key is not None else settings.jwt_secret_key  # type: ignore[union-attr]
    resolved_minutes = (
        expire_minutes if expire_minutes is not None else settings.jwt_expire_minutes  # type: ignore[union-attr]
    )
    resolved_alg = algorithm if algorithm is not None else settings.jwt_algorithm  # type: ignore[union-attr]

    now = datetime.now(UTC)
    exp = now + timedelta(minutes=resolved_minutes)
    payload = {
        "sub": str(user_id),
        "role": role.value,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, resolved_secret, algorithm=resolved_alg)


def decode_access_token(
    token: str,
    secret_key: str | None = None,
    algorithm: str | None = None,
) -> TokenPayload:
    """Validate and decode a JWT access token into a TokenPayload."""
    settings = get_settings() if (secret_key is None or algorithm is None) else None
    resolved_secret = secret_key if secret_key is not None else settings.jwt_secret_key  # type: ignore[union-attr]
    resolved_alg = algorithm if algorithm is not None else settings.jwt_algorithm  # type: ignore[union-attr]

    try:
        raw = jwt.decode(
            token,
            resolved_secret,
            algorithms=[resolved_alg],
            options={"require": ["sub", "role", "exp"]},
        )
        user_id = UUID(str(raw["sub"]))
        role = UserRole(str(raw["role"]))
        expires_at = datetime.fromtimestamp(int(raw["exp"]), tz=UTC)
    except (InvalidTokenError, ValueError, TypeError, KeyError) as exc:
        raise UnauthorizedError("Invalid or expired authentication token") from exc

    return TokenPayload(user_id=user_id, role=role, expires_at=expires_at)
