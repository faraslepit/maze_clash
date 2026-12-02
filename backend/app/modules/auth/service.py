import re
from uuid import uuid4

import structlog

from app.core.security import create_access_token, hash_password, verify_password
from app.domain.entities import User
from app.domain.enums import UserRole, UserStatus
from app.domain.exceptions import (
    AccountBlockedError,
    AuthenticationError,
    ConflictError,
    ValidationError,
)
from app.domain.repositories import IUserRepository
from app.modules.auth.dto import AuthResultDTO, LoginDTO, RegisterDTO, UserDTO

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_]{3,32}$")
_INVALID_CREDENTIALS_MSG = "Неверный логин или пароль"

logger = structlog.get_logger(__name__)


def validate_username(username: str) -> None:
    """Validate username format (3..32 ASCII letters, digits, underscore)."""
    if not _USERNAME_RE.fullmatch(username):
        raise ValidationError(
            "Логин должен содержать от 3 до 32 символов: "
            "латинские буквы, цифры и знак подчёркивания"
        )


def validate_password(password: str) -> None:
    """Validate password length (8..128 characters)."""
    if not (8 <= len(password) <= 128):
        raise ValidationError("Пароль должен содержать от 8 до 128 символов")


class AuthService:
    """Application service for user registration and authentication (UC-01, UC-02)."""

    def __init__(self, user_repo: IUserRepository) -> None:
        self._user_repo = user_repo
        self._dummy_hash: str | None = None

    async def _get_dummy_hash(self) -> str:
        if self._dummy_hash is None:
            self._dummy_hash = await hash_password("dummy-timing-equalizer-password")
        return self._dummy_hash

    async def register(self, dto: RegisterDTO) -> UserDTO:
        """Validate input, enforce PLAYER/ACTIVE, hash password with Argon2id and persist."""
        validate_username(dto.username)
        validate_password(dto.password)
        if dto.password != dto.password_confirm:
            raise ValidationError("Пароль и повтор пароля не совпадают")

        existing = await self._user_repo.get_by_login_ci(dto.username)
        if existing is not None:
            raise ConflictError("Логин уже занят")

        password_hash = await hash_password(dto.password)
        user = User(
            id=uuid4(),
            username=dto.username,
            password_hash=password_hash,
            role=UserRole.PLAYER,
            status=UserStatus.ACTIVE,
            total_points=0,
        )
        try:
            created = await self._user_repo.create(user)
        except Exception as exc:
            if exc.__class__.__name__ == "IntegrityError":
                raise ConflictError("Логин уже занят") from exc
            raise

        logger.info("user_registered", user_id=str(created.id))
        return UserDTO(
            id=created.id,
            username=created.username,
            role=created.role,
            status=created.status,
        )

    async def login(self, dto: LoginDTO) -> AuthResultDTO:
        """Authenticate user, verify password before checking BLOCKED, and issue JWT."""
        user = await self._user_repo.get_by_login_ci(dto.username)
        if user is None:
            dummy_hash = await self._get_dummy_hash()
            await verify_password(dto.password, dummy_hash)
            logger.info("user_login_failed", reason="invalid_credentials")
            raise AuthenticationError(_INVALID_CREDENTIALS_MSG)

        is_valid = await verify_password(dto.password, user.password_hash)
        if not is_valid:
            logger.info("user_login_failed", user_id=str(user.id), reason="invalid_credentials")
            raise AuthenticationError(_INVALID_CREDENTIALS_MSG)

        if not user.can_login():
            logger.info("user_login_blocked", user_id=str(user.id))
            raise AccountBlockedError("Учётная запись заблокирована")

        token = create_access_token(user_id=user.id, role=user.role)
        logger.info("user_login_succeeded", user_id=str(user.id))
        return AuthResultDTO(
            access_token=token,
            token_type="bearer",
            user=UserDTO(
                id=user.id,
                username=user.username,
                role=user.role,
                status=user.status,
            ),
        )
