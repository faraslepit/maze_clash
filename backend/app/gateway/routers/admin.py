from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.domain.entities import User
from app.domain.enums import MatchStatus, UserRole
from app.gateway.dependencies import get_admin_service, require_roles
from app.modules.moderation.admin_service import AdminService
from app.modules.moderation.dto import (
    AdminMatchesResponseDTO,
    AdminMatchItemDTO,
    AdminUserItemDTO,
    AdminUsersResponseDTO,
    CancelMatchDTO,
    SetModeratorDTO,
    SetUserBlockDTO,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/users", response_model=AdminUsersResponseDTO, status_code=status.HTTP_200_OK)
async def list_users(
    _admin: Annotated[User, Depends(require_roles(UserRole.ADMIN))],
    admin_service: Annotated[AdminService, Depends(get_admin_service)],
    q: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 50,
) -> AdminUsersResponseDTO:
    """List users with optional case-insensitive username filter (UC-15)."""
    return await admin_service.list_users(query=q, page=page, page_size=page_size)


@router.patch(
    "/users/{user_id}/status",
    response_model=AdminUserItemDTO,
    status_code=status.HTTP_200_OK,
)
async def set_user_block_status(
    user_id: UUID,
    dto: SetUserBlockDTO,
    admin: Annotated[User, Depends(require_roles(UserRole.ADMIN))],
    admin_service: Annotated[AdminService, Depends(get_admin_service)],
) -> AdminUserItemDTO:
    """Block or unblock a user account (UC-16)."""
    return await admin_service.set_block(
        admin_id=admin.id,
        target_user_id=user_id,
        blocked=dto.blocked,
        reason=dto.reason,
    )


@router.patch(
    "/users/{user_id}/role",
    response_model=AdminUserItemDTO,
    status_code=status.HTTP_200_OK,
)
async def set_moderator_role(
    user_id: UUID,
    dto: SetModeratorDTO,
    admin: Annotated[User, Depends(require_roles(UserRole.ADMIN))],
    admin_service: Annotated[AdminService, Depends(get_admin_service)],
) -> AdminUserItemDTO:
    """Grant or revoke the MODERATOR role for an account (UC-19)."""
    return await admin_service.set_moderator(
        admin_id=admin.id,
        target_user_id=user_id,
        is_moderator=dto.is_moderator,
    )


@router.get("/matches", response_model=AdminMatchesResponseDTO, status_code=status.HTTP_200_OK)
async def list_matches(
    _admin: Annotated[User, Depends(require_roles(UserRole.ADMIN))],
    admin_service: Annotated[AdminService, Depends(get_admin_service)],
    status_filter: Annotated[MatchStatus | None, Query(alias="status")] = None,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 50,
) -> AdminMatchesResponseDTO:
    """List matches with optional status filter without seed or gameplay state (UC-17)."""
    return await admin_service.list_matches(
        status_filter=status_filter,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/matches/{match_id}/cancel",
    response_model=AdminMatchItemDTO,
    status_code=status.HTTP_200_OK,
)
async def cancel_match_result(
    match_id: UUID,
    dto: CancelMatchDTO,
    admin: Annotated[User, Depends(require_roles(UserRole.ADMIN))],
    admin_service: Annotated[AdminService, Depends(get_admin_service)],
) -> AdminMatchItemDTO:
    """Cancel a finished match result, revert points, and write an audit log (UC-18)."""
    return await admin_service.cancel_match(
        admin_id=admin.id,
        match_id=match_id,
        reason=dto.reason,
    )
