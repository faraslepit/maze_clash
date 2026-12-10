from collections.abc import Awaitable, Callable
from uuid import UUID, uuid4

import structlog

from app.domain.entities import Complaint, Match, User
from app.domain.enums import (
    ComplaintDecision,
    ComplaintStatus,
    MatchStatus,
    UserStatus,
)
from app.domain.exceptions import (
    ConflictError,
    ForbiddenError,
    InvalidStateTransitionError,
    NotFoundError,
    ValidationError,
)
from app.domain.repositories import (
    IComplaintRepository,
    IMatchRepository,
    IUserRepository,
)
from app.modules.moderation.dto import (
    ComplaintDTO,
    ModerationComplaintItemDTO,
    ModerationQueueDTO,
)
from app.modules.moderation.ports import (
    ILeaderboardInvalidator,
    NoopLeaderboardInvalidator,
)

logger = structlog.get_logger(__name__)

MAX_COMPLAINT_REASON_LENGTH = 1000

CommitCallback = Callable[[], Awaitable[None]]


def _to_complaint_dto(complaint: Complaint) -> ComplaintDTO:
    return ComplaintDTO(
        id=complaint.id,
        match_id=complaint.match_id,
        reporter_id=complaint.reporter_id,
        accused_id=complaint.accused_id,
        moderator_id=complaint.moderator_id,
        reason=complaint.reason,
        status=complaint.status,
        decision=complaint.decision,
        created_at=complaint.created_at,
        resolved_at=complaint.resolved_at,
    )


class ComplaintService:
    """Application service for player complaints and moderation workflow (UC-12..UC-14)."""

    def __init__(
        self,
        *,
        complaint_repo: IComplaintRepository,
        match_repo: IMatchRepository,
        user_repo: IUserRepository,
        leaderboard_cache: ILeaderboardInvalidator | None = None,
        commit: CommitCallback | None = None,
    ) -> None:
        self._complaint_repo = complaint_repo
        self._match_repo = match_repo
        self._user_repo = user_repo
        self._leaderboard_cache = leaderboard_cache or NoopLeaderboardInvalidator()
        self._commit = commit

    async def submit(
        self,
        *,
        reporter_id: UUID,
        match_id: UUID,
        reason: str,
    ) -> ComplaintDTO:
        """Submit a post-match complaint against the opponent (UC-12, СЦ-09)."""
        cleaned_reason = reason.strip()
        if not cleaned_reason:
            raise ValidationError("Причина жалобы не может быть пустой")
        if len(cleaned_reason) > MAX_COMPLAINT_REASON_LENGTH:
            raise ValidationError(
                f"Причина жалобы не должна превышать {MAX_COMPLAINT_REASON_LENGTH} символов"
            )

        match = await self._match_repo.get_by_id(match_id)
        if match is None:
            raise NotFoundError("Матч не найден")

        if reporter_id not in (match.player1_id, match.player2_id):
            raise ForbiddenError("Жалобу может подать только участник матча")

        if match.status not in (MatchStatus.FINISHED, MatchStatus.CANCELLED):
            raise InvalidStateTransitionError("Подать жалобу можно только после завершения матча")

        accused_id = match.player2_id if reporter_id == match.player1_id else match.player1_id
        complaint = Complaint(
            id=uuid4(),
            match_id=match_id,
            reporter_id=reporter_id,
            accused_id=accused_id,
            reason=cleaned_reason,
        )
        created = await self._complaint_repo.create(complaint)
        if self._commit is not None:
            await self._commit()

        logger.info(
            "complaint_submitted",
            complaint_id=str(created.id),
            match_id=str(match_id),
            reporter_id=str(reporter_id),
        )
        return _to_complaint_dto(created)

    async def _build_queue_item(
        self,
        complaint: Complaint,
        *,
        moderator_id: UUID,
        user_cache: dict[UUID, User | None],
        match_cache: dict[UUID, Match | None],
    ) -> ModerationComplaintItemDTO:
        if complaint.match_id not in match_cache:
            match_cache[complaint.match_id] = await self._match_repo.get_by_id(complaint.match_id)
        match = match_cache[complaint.match_id]

        for uid in (complaint.reporter_id, complaint.accused_id):
            if uid not in user_cache:
                user_cache[uid] = await self._user_repo.get_by_id(uid)

        reporter = user_cache[complaint.reporter_id]
        accused = user_cache[complaint.accused_id]

        is_participant = (
            match is not None and moderator_id in (match.player1_id, match.player2_id)
        ) or moderator_id in (complaint.reporter_id, complaint.accused_id)

        return ModerationComplaintItemDTO(
            id=complaint.id,
            match_id=complaint.match_id,
            reporter_id=complaint.reporter_id,
            reporter_username=reporter.username
            if reporter is not None
            else str(complaint.reporter_id),
            accused_id=complaint.accused_id,
            accused_username=accused.username if accused is not None else str(complaint.accused_id),
            moderator_id=complaint.moderator_id,
            reason=complaint.reason,
            status=complaint.status,
            decision=complaint.decision,
            match_level=match.level if match is not None else None,
            match_outcome=match.outcome if match is not None else None,
            can_claim=(complaint.status == ComplaintStatus.SUBMITTED and not is_participant),
            created_at=complaint.created_at,
            resolved_at=complaint.resolved_at,
        )

    async def list_queue(self, moderator_id: UUID) -> ModerationQueueDTO:
        """Return SUBMITTED queue and complaints currently IN_REVIEW by moderator_id."""
        submitted_rows = await self._complaint_repo.list_submitted()
        in_review_rows = await self._complaint_repo.list_in_review_by_moderator(moderator_id)

        user_cache: dict[UUID, User | None] = {}
        match_cache: dict[UUID, Match | None] = {}

        submitted_items = [
            await self._build_queue_item(
                row,
                moderator_id=moderator_id,
                user_cache=user_cache,
                match_cache=match_cache,
            )
            for row in submitted_rows
        ]
        in_review_items = [
            await self._build_queue_item(
                row,
                moderator_id=moderator_id,
                user_cache=user_cache,
                match_cache=match_cache,
            )
            for row in in_review_rows
        ]
        return ModerationQueueDTO(submitted=submitted_items, in_review=in_review_items)

    async def take_for_review(self, complaint_id: UUID, moderator_id: UUID) -> ComplaintDTO:
        """Atomically claim a SUBMITTED complaint for review by moderator_id (UC-13)."""
        complaint = await self._complaint_repo.get_by_id(complaint_id)
        if complaint is None:
            raise NotFoundError("Жалоба не найдена")

        match = await self._match_repo.get_by_id(complaint.match_id)
        is_participant = (
            match is not None and moderator_id in (match.player1_id, match.player2_id)
        ) or moderator_id in (complaint.reporter_id, complaint.accused_id)
        if is_participant:
            raise ForbiddenError("Модератор не может рассматривать жалобу по собственному матчу")

        claimed = await self._complaint_repo.claim_atomic(complaint_id, moderator_id)
        if not claimed:
            raise ConflictError("Жалоба уже взята другим модератором или рассмотрена")

        if self._commit is not None:
            await self._commit()

        updated = await self._complaint_repo.get_by_id(complaint_id)
        if updated is None:
            raise NotFoundError("Жалоба не найдена")

        logger.info(
            "complaint_claimed",
            complaint_id=str(complaint_id),
            moderator_id=str(moderator_id),
        )
        return _to_complaint_dto(updated)

    async def decide(
        self,
        complaint_id: UUID,
        moderator_id: UUID,
        decision: ComplaintDecision,
        resolution_note: str | None = None,
    ) -> ComplaintDTO:
        """Resolve an IN_REVIEW complaint with BAN or REJECT (UC-14, СЦ-10)."""
        complaint = await self._complaint_repo.get_by_id(complaint_id)
        if complaint is None:
            raise NotFoundError("Жалоба не найдена")

        match = await self._match_repo.get_by_id(complaint.match_id)
        is_participant = (
            match is not None and moderator_id in (match.player1_id, match.player2_id)
        ) or moderator_id in (complaint.reporter_id, complaint.accused_id)
        if is_participant:
            raise ForbiddenError("Модератор не может рассматривать жалобу по собственному матчу")

        if complaint.status == ComplaintStatus.RESOLVED:
            raise ConflictError("Решение по жалобе уже вынесено")
        if complaint.status != ComplaintStatus.IN_REVIEW:
            raise ConflictError("Жалоба ещё не взята на рассмотрение")
        if complaint.moderator_id != moderator_id:
            raise ForbiddenError("Жалоба назначена другому модератору")

        resolved = await self._complaint_repo.resolve(complaint_id, moderator_id, decision)

        if decision == ComplaintDecision.BAN:
            # СЦ-10 И4: even if accused is already BLOCKED, update_status succeeds cleanly.
            await self._user_repo.update_status(resolved.accused_id, UserStatus.BLOCKED)
            if self._commit is not None:
                await self._commit()
            await self._leaderboard_cache.invalidate()
        else:
            if self._commit is not None:
                await self._commit()

        logger.info(
            "complaint_resolved",
            complaint_id=str(complaint_id),
            moderator_id=str(moderator_id),
            decision=decision.value,
            has_note=bool(resolution_note and resolution_note.strip()),
        )
        return _to_complaint_dto(resolved)
