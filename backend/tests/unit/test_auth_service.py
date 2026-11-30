from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from pydantic import ValidationError as PydanticValidationError

from app.core.config import Settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.domain.enums import UserRole
from app.domain.exceptions import UnauthorizedError


async def test_argon2id_hash_and_verify_success_and_wrong_password() -> None:
    plain = "StrongPass123!"
    hashed = await hash_password(plain)

    assert hashed != plain
    assert hashed.startswith("$argon2id$")

    # Salted hashes must differ for the same password
    hashed_again = await hash_password(plain)
    assert hashed_again != hashed

    # СЦ-02 step 2: valid password matches
    assert await verify_password(plain, hashed) is True
    # СЦ-02 И1: wrong password fails without raising
    assert await verify_password("WrongPass123!", hashed) is False


async def test_verify_password_handles_malformed_hash_safely() -> None:
    assert await verify_password("StrongPass123!", "not-a-valid-argon2-hash") is False
    assert await verify_password("StrongPass123!", "") is False


def test_jwt_create_and_decode_roundtrip() -> None:
    user_id = uuid4()
    secret = "unit-test-jwt-secret-key-32bytes!!"

    token = create_access_token(
        user_id=user_id,
        role=UserRole.PLAYER,
        secret_key=secret,
        expire_minutes=1440,
    )
    payload = decode_access_token(token, secret_key=secret)

    assert payload.user_id == user_id
    assert payload.role == UserRole.PLAYER
    # Default lifetime ~24h
    remaining = payload.expires_at - datetime.now(UTC)
    assert timedelta(hours=23, minutes=55) < remaining <= timedelta(hours=24, minutes=1)


def test_jwt_rejects_expired_token() -> None:
    user_id = uuid4()
    secret = "unit-test-jwt-secret-key-32bytes!!"

    token = create_access_token(
        user_id=user_id,
        role=UserRole.MODERATOR,
        secret_key=secret,
        expire_minutes=-5,
    )
    with pytest.raises(UnauthorizedError):
        decode_access_token(token, secret_key=secret)


def test_jwt_rejects_tampered_or_wrong_secret_token() -> None:
    user_id = uuid4()
    token = create_access_token(
        user_id=user_id,
        role=UserRole.PLAYER,
        secret_key="correct-secret-key-at-least-32-bytes!",
        expire_minutes=60,
    )
    with pytest.raises(UnauthorizedError):
        decode_access_token(token, secret_key="wrong-secret-key-at-least-32-bytes!!")

    # Tamper payload segment
    parts = token.split(".")
    tampered = f"{parts[0]}.{parts[1]}x.{parts[2]}"
    with pytest.raises(UnauthorizedError):
        decode_access_token(tampered, secret_key="correct-secret-key-at-least-32-bytes!")


def test_jwt_rejects_malformed_or_invalid_claims_or_alg() -> None:
    secret = "unit-test-jwt-secret-key-64bytes-long-enough-for-hs512-algorithm!!"

    with pytest.raises(UnauthorizedError):
        decode_access_token("not.a.jwt", secret_key=secret)

    # Wrong algorithm
    hs512_token = jwt.encode(
        {
            "sub": str(uuid4()),
            "role": UserRole.PLAYER.value,
            "exp": datetime.now(UTC) + timedelta(minutes=30),
        },
        secret,
        algorithm="HS512",
    )
    with pytest.raises(UnauthorizedError):
        decode_access_token(hs512_token, secret_key=secret)

    # Missing role claim
    missing_role = jwt.encode(
        {
            "sub": str(uuid4()),
            "exp": datetime.now(UTC) + timedelta(minutes=30),
        },
        secret,
        algorithm="HS256",
    )
    with pytest.raises(UnauthorizedError):
        decode_access_token(missing_role, secret_key=secret)


def test_settings_requires_jwt_secret_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    with pytest.raises(PydanticValidationError):
        Settings(_env_file=None)

    monkeypatch.setenv("JWT_SECRET_KEY", "")
    with pytest.raises(PydanticValidationError):
        Settings(_env_file=None)
