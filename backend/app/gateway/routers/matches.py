from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.domain.entities import User
from app.domain.enums import UserRole
from app.gateway.dependencies import get_rating_service, require_roles
from app.modules.rating.dto import MatchHistoryResponseDTO
from app.modules.rating.service import RatingService

router = APIRouter(prefix="/api/matches", tags=["matches"])


@router.get("/history", response_model=MatchHistoryResponseDTO, status_code=status.HTTP_200_OK)
async def get_match_history(
    current_user: Annotated[User, Depends(require_roles(UserRole.PLAYER, UserRole.MODERATOR))],
    rating_service: Annotated[RatingService, Depends(get_rating_service)],
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 20,
) -> MatchHistoryResponseDTO:
    """Return paginated finished/cancelled match history for the authenticated player (UC-20)."""
    return await rating_service.get_history(
        user_id=current_user.id,
        page=page,
        page_size=page_size,
    )
