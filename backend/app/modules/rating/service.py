from collections.abc import Awaitable, Callable, Mapping
from uuid import UUID

import structlog

from app.domain.enums import MatchOutcome, MatchStatus
from app.domain.exceptions import NotFoundError, ValidationError
from app.domain.repositories import IMatchRepository, IUserRepository
from app.modules.rating.dto import (
    CurrentUserRankDTO,
    LeaderboardEntryDTO,
    LeaderboardPageCacheDTO,
    LeaderboardResponseDTO,
    MatchFinalizationResultDTO,
)
from app.modules.rating.ports import ILeaderboardCache, NoopLeaderboardCache

logger = structlog.get_logger(__name__)

CommitCallback = Callable[[], Awaitable[None]]


class RatingService:
    """Application service for match finalization, points awarding, and rating queries (UC-10)."""

    def __init__(
        self,
        match_repo: IMatchRepository,
        user_repo: IUserRepository | None = None,
        leaderboard_cache: ILeaderboardCache | None = None,
        commit: CommitCallback | None = None,
    ) -> None:
        self._match_repo = match_repo
        self._user_repo = user_repo
        self._leaderboard_cache = leaderboard_cache or NoopLeaderboardCache()
        self._commit = commit

    @staticmethod
    def _calculate_points(
        *,
        outcome: MatchOutcome,
        winner_id: UUID | None,
        player1_id: UUID,
        player2_id: UUID,
    ) -> tuple[int, int]:
        if outcome in (MatchOutcome.WIN, MatchOutcome.TECH_WIN):
            if winner_id is None:
                raise ValidationError(f"winner_id is required for outcome {outcome.value}")
            if winner_id == player1_id:
                return 3, 0
            if winner_id == player2_id:
                return 0, 3
            raise ValidationError("winner_id must be one of the match participants")

        if outcome == MatchOutcome.DRAW:
            if winner_id is not None:
                raise ValidationError("winner_id must be None for DRAW outcome")
            return 1, 1

        if outcome == MatchOutcome.ABORTED:
            if winner_id is not None:
                raise ValidationError("winner_id must be None for ABORTED outcome")
            return 0, 0

        raise ValidationError(f"Unsupported match outcome: {outcome}")

    async def finalize_match_details(
        self,
        match_id: UUID,
        outcome: MatchOutcome,
        winner_id: UUID | None,
    ) -> MatchFinalizationResultDTO:
        """Validate outcome, atomically persist points, commit, and return finalization DTO."""
        match = await self._match_repo.get_by_id(match_id)
        if match is None:
            raise NotFoundError(f"Match {match_id} not found")

        p1_points, p2_points = self._calculate_points(
            outcome=outcome,
            winner_id=winner_id,
            player1_id=match.player1_id,
            player2_id=match.player2_id,
        )

        if match.status in (MatchStatus.FINISHED, MatchStatus.CANCELLED):
            return MatchFinalizationResultDTO(
                match_id=match.id,
                status=match.status,
                outcome=match.outcome,
                winner_id=match.winner_id,
                player1_id=match.player1_id,
                player2_id=match.player2_id,
                p1_points=match.p1_points,
                p2_points=match.p2_points,
                finished_at=match.finished_at,
                already_finalized=True,
            )

        saved = await self._match_repo.save_with_points(
            match_id=match_id,
            outcome=outcome,
            winner_id=winner_id,
            p1_points=p1_points,
            p2_points=p2_points,
        )
        if self._commit is not None:
            await self._commit()

        await self._leaderboard_cache.invalidate()

        logger.info(
            "match_finalized",
            match_id=str(saved.id),
            outcome=saved.outcome.value if saved.outcome is not None else outcome.value,
            p1_points=saved.p1_points,
            p2_points=saved.p2_points,
        )
        return MatchFinalizationResultDTO(
            match_id=saved.id,
            status=saved.status,
            outcome=saved.outcome,
            winner_id=saved.winner_id,
            player1_id=saved.player1_id,
            player2_id=saved.player2_id,
            p1_points=saved.p1_points,
            p2_points=saved.p2_points,
            finished_at=saved.finished_at,
            already_finalized=False,
        )

    async def finalize_match(
        self,
        match_id: UUID,
        outcome: MatchOutcome,
        winner_id: UUID | None,
    ) -> Mapping[UUID, int]:
        """Finalize match outcome, award points atomically, and return {user_id: delta}."""
        result = await self.finalize_match_details(match_id, outcome, winner_id)
        return result.to_points_map()

    async def get_leaderboard(
        self,
        current_user_id: UUID,
        page: int = 1,
        page_size: int = 20,
    ) -> LeaderboardResponseDTO:
        """Return paginated unified leaderboard (cached) and current player's exact rank."""
        if page < 1:
            raise ValidationError("Номер страницы должен быть >= 1")
        if not (1 <= page_size <= 100):
            raise ValidationError("Размер страницы должен быть от 1 до 100")
        if self._user_repo is None:
            raise RuntimeError("user_repo is required for leaderboard queries")

        cached_page = await self._leaderboard_cache.get_page(page, page_size)
        if cached_page is None:
            users, total_items = await self._user_repo.list_leaderboard(page, page_size)
            total_pages = max(1, (total_items + page_size - 1) // page_size)
            start_rank = (page - 1) * page_size + 1
            entries = [
                LeaderboardEntryDTO(
                    rank=start_rank + idx,
                    user_id=user.id,
                    username=user.username,
                    total_points=user.total_points,
                )
                for idx, user in enumerate(users)
            ]
            cached_page = LeaderboardPageCacheDTO(
                page=page,
                page_size=page_size,
                total_items=total_items,
                total_pages=total_pages,
                items=entries,
            )
            await self._leaderboard_cache.set_page(cached_page)

        rank_entry = await self._user_repo.get_leaderboard_rank(current_user_id)
        current_user: CurrentUserRankDTO | None = None
        if rank_entry is not None:
            ranked_user, rank = rank_entry
            current_user = CurrentUserRankDTO(
                user_id=ranked_user.id,
                username=ranked_user.username,
                total_points=ranked_user.total_points,
                rank=rank,
            )

        return LeaderboardResponseDTO(
            page=cached_page.page,
            page_size=cached_page.page_size,
            total_items=cached_page.total_items,
            total_pages=cached_page.total_pages,
            items=cached_page.items,
            current_user=current_user,
        )
