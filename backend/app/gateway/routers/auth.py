from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.domain.entities import User
from app.gateway.dependencies import get_auth_service, get_current_user
from app.modules.auth.dto import AuthResultDTO, LoginDTO, RegisterDTO, UserDTO
from app.modules.auth.service import AuthService

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=UserDTO, status_code=status.HTTP_201_CREATED)
async def register(
    dto: RegisterDTO,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> UserDTO:
    """Register a new player account (UC-01)."""
    return await auth_service.register(dto)


@router.post("/login", response_model=AuthResultDTO, status_code=status.HTTP_200_OK)
async def login(
    dto: LoginDTO,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> AuthResultDTO:
    """Authenticate user credentials and issue a Bearer JWT (UC-02)."""
    return await auth_service.login(dto)


@router.get("/me", response_model=UserDTO, status_code=status.HTTP_200_OK)
async def me(current_user: Annotated[User, Depends(get_current_user)]) -> UserDTO:
    """Return the authenticated user's profile (Assumption 12)."""
    return UserDTO(
        id=current_user.id,
        username=current_user.username,
        role=current_user.role,
        status=current_user.status,
    )
