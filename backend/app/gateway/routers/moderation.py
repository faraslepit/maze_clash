from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.domain.entities import User
from app.domain.enums import UserRole
from app.gateway.dependencies import get_complaint_service, require_roles
from app.modules.moderation.complaint_service import ComplaintService
from app.modules.moderation.dto import (
    ComplaintDTO,
    ModerationQueueDTO,
    ResolveComplaintDTO,
)

router = APIRouter(prefix="/api/moderation/complaints", tags=["moderation"])


@router.get("", response_model=ModerationQueueDTO, status_code=status.HTTP_200_OK)
async def list_moderation_complaints(
    current_user: Annotated[User, Depends(require_roles(UserRole.MODERATOR))],
    complaint_service: Annotated[ComplaintService, Depends(get_complaint_service)],
) -> ModerationQueueDTO:
    """List submitted complaints queue and complaints currently claimed by moderator."""
    return await complaint_service.list_queue(current_user.id)


@router.post(
    "/{complaint_id}/claim",
    response_model=ComplaintDTO,
    status_code=status.HTTP_200_OK,
)
async def claim_complaint(
    complaint_id: UUID,
    current_user: Annotated[User, Depends(require_roles(UserRole.MODERATOR))],
    complaint_service: Annotated[ComplaintService, Depends(get_complaint_service)],
) -> ComplaintDTO:
    """Atomically claim a SUBMITTED complaint for review by the current moderator (UC-13)."""
    return await complaint_service.take_for_review(complaint_id, current_user.id)


@router.post(
    "/{complaint_id}/resolve",
    response_model=ComplaintDTO,
    status_code=status.HTTP_200_OK,
)
async def resolve_complaint(
    complaint_id: UUID,
    dto: ResolveComplaintDTO,
    current_user: Annotated[User, Depends(require_roles(UserRole.MODERATOR))],
    complaint_service: Annotated[ComplaintService, Depends(get_complaint_service)],
) -> ComplaintDTO:
    """Resolve an IN_REVIEW complaint with BAN or REJECT (UC-14)."""
    return await complaint_service.decide(
        complaint_id=complaint_id,
        moderator_id=current_user.id,
        decision=dto.decision,
        resolution_note=dto.resolution_note,
    )
