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


import ast
from pathlib import Path
from uuid import UUID

import structlog
from sqlalchemy.exc import IntegrityError

from app.domain.entities import User
from app.domain.enums import UserStatus
from app.domain.exceptions import (
    AccountBlockedError,
    AuthenticationError,
    ConflictError,
    ValidationError,
)
from app.domain.repositories import IUserRepository
from app.modules.auth.dto import AuthResultDTO, LoginDTO, RegisterDTO, UserDTO
from app.modules.auth.service import AuthService


class _InMemoryUserRepo(IUserRepository):
    """Minimal mock/fake IUserRepository for AuthService unit tests."""

    def __init__(self, users: list[User] | None = None) -> None:
        self._users: dict[UUID, User] = {u.id: u for u in (users or [])}
        self.raise_integrity_on_create: bool = False

    async def get_by_id(self, user_id: UUID) -> User | None:
        return self._users.get(user_id)

    async def get_by_login_ci(self, username: str) -> User | None:
        target = username.lower()
        for user in self._users.values():
            if user.username.lower() == target:
                return user
        return None

    async def create(self, user: User) -> User:
        if self.raise_integrity_on_create:
            raise IntegrityError("INSERT INTO users ...", {}, Exception("uq_users_username_lower"))
        self._users[user.id] = user
        return user

    async def update_status(self, user_id: UUID, status: UserStatus) -> User:
        raise NotImplementedError

    async def update_role(self, user_id: UUID, role: UserRole) -> User:
        raise NotImplementedError

    async def list_users(self, query: str | None = None) -> list[User]:
        raise NotImplementedError

    async def list_leaderboard(self, page: int, page_size: int) -> tuple[list[User], int]:
        raise NotImplementedError

    async def get_leaderboard_rank(self, user_id: UUID) -> tuple[User, int] | None:
        raise NotImplementedError


async def test_sc01_register_success_and_ignores_extra_role_fields() -> None:
    repo = _InMemoryUserRepo()
    service = AuthService(repo)

    # Extra role/status fields in input payload must be ignored
    dto = RegisterDTO.model_validate(
        {
            "username": "Player_One",
            "password": "ValidPassword123!",
            "password_confirm": "ValidPassword123!",
            "role": "ADMIN",
            "status": "BLOCKED",
        }
    )
    assert not hasattr(dto, "role")

    result = await service.register(dto)
    assert result.username == "Player_One"
    assert result.role == UserRole.PLAYER
    assert result.status == UserStatus.ACTIVE

    persisted = await repo.get_by_login_ci("player_one")
    assert persisted is not None
    assert persisted.role == UserRole.PLAYER
    assert persisted.status == UserStatus.ACTIVE
    assert persisted.password_hash.startswith("$argon2id$")
    assert persisted.password_hash != "ValidPassword123!"


@pytest.mark.parametrize(
    "bad_username",
    ["ab", "a" * 33, "bad-name", "bad name", "игрок1", "user!"],
)
async def test_sc01_i1_register_invalid_username_raises_validation_error(bad_username: str) -> None:
    service = AuthService(_InMemoryUserRepo())
    dto = RegisterDTO(
        username=bad_username,
        password="ValidPassword123!",
        password_confirm="ValidPassword123!",
    )
    with pytest.raises(ValidationError):
        await service.register(dto)


@pytest.mark.parametrize("bad_password", ["short7", "x" * 129])
async def test_sc01_i1_register_invalid_password_length_raises_validation_error(
    bad_password: str,
) -> None:
    service = AuthService(_InMemoryUserRepo())
    dto = RegisterDTO(
        username="ValidUser_1",
        password=bad_password,
        password_confirm=bad_password,
    )
    with pytest.raises(ValidationError):
        await service.register(dto)


async def test_sc01_i1_register_password_mismatch_raises_validation_error() -> None:
    service = AuthService(_InMemoryUserRepo())
    dto = RegisterDTO(
        username="ValidUser_1",
        password="ValidPassword123!",
        password_confirm="DifferentPassword123!",
    )
    with pytest.raises(ValidationError):
        await service.register(dto)


async def test_sc01_i2_register_duplicate_case_insensitive_and_race_integrity_error() -> None:
    existing = User(
        id=uuid4(),
        username="PlayerOne",
        password_hash=await hash_password("ValidPassword123!"),
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
    )
    repo = _InMemoryUserRepo([existing])
    service = AuthService(repo)

    with pytest.raises(ConflictError):
        await service.register(
            RegisterDTO(
                username="playerone",
                password="ValidPassword123!",
                password_confirm="ValidPassword123!",
            )
        )

    # Race condition: get_by_login_ci returns None, create() raises IntegrityError
    race_repo = _InMemoryUserRepo()
    race_repo.raise_integrity_on_create = True
    race_service = AuthService(race_repo)
    with pytest.raises(ConflictError):
        await race_service.register(
            RegisterDTO(
                username="RaceUser",
                password="ValidPassword123!",
                password_confirm="ValidPassword123!",
            )
        )


async def test_sc02_login_success_and_error_branches() -> None:
    active_user = User(
        id=uuid4(),
        username="ActivePlayer",
        password_hash=await hash_password("SecretPass123!"),
        role=UserRole.MODERATOR,
        status=UserStatus.ACTIVE,
    )
    blocked_user = User(
        id=uuid4(),
        username="BlockedPlayer",
        password_hash=await hash_password("BlockedPass123!"),
        role=UserRole.PLAYER,
        status=UserStatus.BLOCKED,
    )
    service = AuthService(_InMemoryUserRepo([active_user, blocked_user]))

    # Success
    res = await service.login(LoginDTO(username="activeplayer", password="SecretPass123!"))
    assert res.token_type == "bearer"
    assert res.user.id == active_user.id
    assert res.user.role == UserRole.MODERATOR
    decoded = decode_access_token(res.access_token)
    assert decoded.user_id == active_user.id
    assert decoded.role == UserRole.MODERATOR

    # Nonexistent user -> AuthenticationError
    with pytest.raises(AuthenticationError) as exc_missing:
        await service.login(LoginDTO(username="NoSuchUser", password="SecretPass123!"))

    # Wrong password for active user -> same AuthenticationError and message
    with pytest.raises(AuthenticationError) as exc_wrong_pw:
        await service.login(LoginDTO(username="ActivePlayer", password="WrongPassword!"))

    # СЦ-02 И1: blocked user + wrong password -> same AuthenticationError and message (no leak)
    with pytest.raises(AuthenticationError) as exc_blocked_wrong_pw:
        await service.login(LoginDTO(username="BlockedPlayer", password="WrongPassword!"))

    assert str(exc_missing.value) == str(exc_wrong_pw.value) == str(exc_blocked_wrong_pw.value)

    # СЦ-02 И2: blocked user + valid password -> AccountBlockedError
    with pytest.raises(AccountBlockedError):
        await service.login(LoginDTO(username="BlockedPlayer", password="BlockedPass123!"))


async def test_login_uses_dummy_hash_once_for_nonexistent_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.modules.auth.service as service_mod

    active_user = User(
        id=uuid4(),
        username="RealPlayer",
        password_hash=await hash_password("SecretPass123!"),
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
    )
    service = AuthService(_InMemoryUserRepo([active_user]))

    calls_missing: list[tuple[str, str]] = []
    calls_wrong_pw: list[tuple[str, str]] = []
    real_verify = verify_password

    async def spy_missing(pw: str, pw_hash: str) -> bool:
        calls_missing.append((pw, pw_hash))
        return await real_verify(pw, pw_hash)

    monkeypatch.setattr(service_mod, "verify_password", spy_missing)
    with pytest.raises(AuthenticationError):
        await service.login(LoginDTO(username="GhostUser", password="AnyPassword123!"))

    assert len(calls_missing) == 1
    assert calls_missing[0][1].startswith("$argon2id$")

    async def spy_wrong(pw: str, pw_hash: str) -> bool:
        calls_wrong_pw.append((pw, pw_hash))
        return await real_verify(pw, pw_hash)

    monkeypatch.setattr(service_mod, "verify_password", spy_wrong)
    with pytest.raises(AuthenticationError):
        await service.login(LoginDTO(username="RealPlayer", password="WrongPassword123!"))

    assert len(calls_wrong_pw) == len(calls_missing) == 1


async def test_auth_dtos_hide_secrets_from_repr_and_str_and_logs() -> None:
    secret_pw = "UltraSecretPass99!"
    reg = RegisterDTO(
        username="SecretTester",
        password=secret_pw,
        password_confirm=secret_pw,
    )
    login_dto = LoginDTO(username="SecretTester", password=secret_pw)
    auth_res = AuthResultDTO(
        access_token="eyJhbGciOiJIUzI1NiJ9.secret-token-value",
        user=UserDTO(
            id=uuid4(),
            username="SecretTester",
            role=UserRole.PLAYER,
            status=UserStatus.ACTIVE,
        ),
    )

    assert secret_pw not in repr(reg)
    assert secret_pw not in str(reg)
    assert secret_pw not in repr(login_dto)
    assert secret_pw not in str(login_dto)
    assert "secret-token-value" not in repr(auth_res)
    assert "secret-token-value" not in str(auth_res)

    service = AuthService(_InMemoryUserRepo())
    with structlog.testing.capture_logs() as cap_logs:
        await service.register(reg)
        result = await service.login(login_dto)

    serialized_logs = str(cap_logs)
    assert secret_pw not in serialized_logs
    assert result.access_token not in serialized_logs
    assert "$argon2id$" not in serialized_logs


def test_domain_and_auth_module_do_not_import_fastapi() -> None:
    backend_app = Path(__file__).resolve().parents[2] / "app"
    for target_dir in (backend_app / "domain", backend_app / "modules" / "auth"):
        for py_file in target_dir.glob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert alias.name.split(".")[0] != "fastapi", f"{py_file}: {alias.name}"
                elif isinstance(node, ast.ImportFrom) and node.module:
                    assert node.module.split(".")[0] != "fastapi", f"{py_file}: {node.module}"
