from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.domain.entities import User
from app.domain.enums import UserRole
from app.gateway.dependencies import get_rating_service, require_roles
from app.modules.rating.dto import LeaderboardResponseDTO
from app.modules.rating.service import RatingService

router = APIRouter(prefix="/api/leaderboard", tags=["leaderboard"])


@router.get("", response_model=LeaderboardResponseDTO, status_code=status.HTTP_200_OK)
async def get_leaderboard(
    current_user: Annotated[User, Depends(require_roles(UserRole.PLAYER, UserRole.MODERATOR))],
    rating_service: Annotated[RatingService, Depends(get_rating_service)],
    page: int = Query(default=1),
    page_size: int = Query(default=20),
) -> LeaderboardResponseDTO:
    """Return paginated unified leaderboard and current player's rank (UC-11)."""
    return await rating_service.get_leaderboard(
        current_user_id=current_user.id,
        page=page,
        page_size=page_size,
    )
