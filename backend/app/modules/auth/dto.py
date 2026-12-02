from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import UserRole, UserStatus


class RegisterDTO(BaseModel):
    """Input DTO for user registration (UC-01). Extra fields (e.g. role) are ignored."""

    model_config = ConfigDict(extra="ignore")

    username: str
    password: str = Field(repr=False)
    password_confirm: str = Field(repr=False)


class LoginDTO(BaseModel):
    """Input DTO for user authentication (UC-02)."""

    model_config = ConfigDict(extra="ignore")

    username: str
    password: str = Field(repr=False)


class UserDTO(BaseModel):
    """Public user profile DTO returned after auth operations."""

    id: UUID
    username: str
    role: UserRole
    status: UserStatus


class AuthResultDTO(BaseModel):
    """Authentication response DTO with JWT and user profile (Assumption 12)."""

    access_token: str = Field(repr=False)
    token_type: str = "bearer"
    user: UserDTO
