from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.domain.entities import User
from app.domain.enums import UserRole
from app.gateway.dependencies import get_complaint_service, require_roles
from app.modules.moderation.complaint_service import ComplaintService
from app.modules.moderation.dto import ComplaintDTO, SubmitComplaintDTO

router = APIRouter(prefix="/api/complaints", tags=["complaints"])


@router.post("", response_model=ComplaintDTO, status_code=status.HTTP_201_CREATED)
async def submit_complaint(
    dto: SubmitComplaintDTO,
    current_user: Annotated[User, Depends(require_roles(UserRole.PLAYER, UserRole.MODERATOR))],
    complaint_service: Annotated[ComplaintService, Depends(get_complaint_service)],
) -> ComplaintDTO:
    """Submit a post-match complaint against an opponent (UC-12)."""
    return await complaint_service.submit(
        reporter_id=current_user.id,
        match_id=dto.match_id,
        reason=dto.reason,
    )
