from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import AuditLog, Complaint, Match, User
from app.domain.enums import (
    ComplaintDecision,
    ComplaintStatus,
    DifficultyLevel,
    MatchOutcome,
    MatchStatus,
    UserRole,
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
    IAuditRepository,
    IComplaintRepository,
    IMatchRepository,
    IUserRepository,
)
from app.infrastructure.db.models import AuditLogModel, ComplaintModel, MatchModel, UserModel


class SQLAlchemyUserRepository(IUserRepository):
    """PostgreSQL implementation of IUserRepository using SQLAlchemy 2.0 Async."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _to_domain(model: UserModel) -> User:
        return User(
            id=model.id,
            username=model.username,
            password_hash=model.password_hash,
            role=UserRole(model.role),
            status=UserStatus(model.status),
            total_points=model.total_points,
            created_at=model.created_at,
        )

    async def get_by_id(self, user_id: UUID) -> User | None:
        result = await self._session.execute(select(UserModel).where(UserModel.id == user_id))
        model = result.scalar_one_or_none()
        return self._to_domain(model) if model is not None else None

    async def get_by_login_ci(self, username: str) -> User | None:
        result = await self._session.execute(
            select(UserModel).where(func.lower(UserModel.username) == username.lower())
        )
        model = result.scalar_one_or_none()
        return self._to_domain(model) if model is not None else None

    async def create(self, user: User) -> User:
        model = UserModel(
            id=user.id,
            username=user.username,
            password_hash=user.password_hash,
            role=user.role.value,
            status=user.status.value,
            total_points=user.total_points,
            created_at=user.created_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("Username already exists") from exc
        return self._to_domain(model)

    async def update_status(self, user_id: UUID, status: UserStatus) -> User:
        stmt = (
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(status=status.value)
            .returning(UserModel)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        if model is None:
            raise NotFoundError(f"User {user_id} not found")
        return self._to_domain(model)

    async def update_role(self, user_id: UUID, role: UserRole) -> User:
        stmt = (
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(role=role.value)
            .returning(UserModel)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        if model is None:
            raise NotFoundError(f"User {user_id} not found")
        return self._to_domain(model)

    async def list_users(self, query: str | None = None) -> list[User]:
        stmt = select(
            UserModel.id,
            UserModel.username,
            UserModel.role,
            UserModel.status,
            UserModel.total_points,
            UserModel.created_at,
        )
        cleaned = query.strip() if query is not None else ""
        if cleaned:
            escaped = cleaned.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            stmt = stmt.where(UserModel.username.ilike(f"%{escaped}%", escape="\\"))
        stmt = stmt.order_by(UserModel.created_at.desc(), UserModel.username.asc())
        rows = (await self._session.execute(stmt)).all()
        return [
            User(
                id=row.id,
                username=row.username,
                password_hash="",
                role=UserRole(row.role),
                status=UserStatus(row.status),
                total_points=row.total_points,
                created_at=row.created_at,
            )
            for row in rows
        ]

    async def list_leaderboard(self, page: int, page_size: int) -> tuple[list[User], int]:
        eligible = (
            UserModel.status == UserStatus.ACTIVE.value,
            UserModel.role.in_([UserRole.PLAYER.value, UserRole.MODERATOR.value]),
        )
        total_stmt = select(func.count(UserModel.id)).where(*eligible)
        total_items = int((await self._session.execute(total_stmt)).scalar_one())

        offset = (page - 1) * page_size
        rows_stmt = (
            select(
                UserModel.id,
                UserModel.username,
                UserModel.role,
                UserModel.status,
                UserModel.total_points,
                UserModel.created_at,
            )
            .where(*eligible)
            .order_by(UserModel.total_points.desc(), UserModel.username.asc())
            .limit(page_size)
            .offset(offset)
        )
        rows = (await self._session.execute(rows_stmt)).all()
        users = [
            User(
                id=row.id,
                username=row.username,
                password_hash="",
                role=UserRole(row.role),
                status=UserStatus(row.status),
                total_points=row.total_points,
                created_at=row.created_at,
            )
            for row in rows
        ]
        return users, total_items

    async def get_leaderboard_rank(self, user_id: UUID) -> tuple[User, int] | None:
        eligible = (
            UserModel.status == UserStatus.ACTIVE.value,
            UserModel.role.in_([UserRole.PLAYER.value, UserRole.MODERATOR.value]),
        )
        user_stmt = select(
            UserModel.id,
            UserModel.username,
            UserModel.role,
            UserModel.status,
            UserModel.total_points,
            UserModel.created_at,
        ).where(*eligible, UserModel.id == user_id)
        row = (await self._session.execute(user_stmt)).one_or_none()
        if row is None:
            return None

        ahead_stmt = select(func.count(UserModel.id)).where(
            *eligible,
            or_(
                UserModel.total_points > row.total_points,
                and_(
                    UserModel.total_points == row.total_points,
                    UserModel.username < row.username,
                ),
            ),
        )
        ahead_count = int((await self._session.execute(ahead_stmt)).scalar_one())
        user = User(
            id=row.id,
            username=row.username,
            password_hash="",
            role=UserRole(row.role),
            status=UserStatus(row.status),
            total_points=row.total_points,
            created_at=row.created_at,
        )
        return user, ahead_count + 1

    async def add_points(self, user_id: UUID, delta: int) -> int:
        """Atomically add delta points to user's total_points and return new total."""
        stmt = (
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(total_points=UserModel.total_points + delta)
            .returning(UserModel.total_points)
        )
        try:
            result = await self._session.execute(stmt)
        except IntegrityError as exc:
            raise ValidationError("Resulting total_points cannot be negative") from exc
        new_total = result.scalar_one_or_none()
        if new_total is None:
            raise NotFoundError(f"User {user_id} not found")
        return int(new_total)


class SQLAlchemyMatchRepository(IMatchRepository):
    """PostgreSQL implementation of IMatchRepository using SQLAlchemy 2.0 Async."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _to_domain(model: MatchModel) -> Match:
        return Match(
            id=model.id,
            player1_id=model.player1_id,
            player2_id=model.player2_id,
            level=DifficultyLevel(model.level),
            status=MatchStatus(model.status),
            seed=model.seed,
            outcome=MatchOutcome(model.outcome) if model.outcome is not None else None,
            winner_id=model.winner_id,
            p1_points=model.p1_points,
            p2_points=model.p2_points,
            cancelled_by=model.cancelled_by,
            cancel_reason=model.cancel_reason,
            created_at=model.created_at,
            finished_at=model.finished_at,
        )

    async def get_by_id(self, match_id: UUID) -> Match | None:
        result = await self._session.execute(select(MatchModel).where(MatchModel.id == match_id))
        model = result.scalar_one_or_none()
        return self._to_domain(model) if model is not None else None

    async def create_match(self, match: Match) -> Match:
        model = MatchModel(
            id=match.id,
            player1_id=match.player1_id,
            player2_id=match.player2_id,
            level=match.level.value,
            status=match.status.value,
            outcome=match.outcome.value if match.outcome is not None else None,
            winner_id=match.winner_id,
            seed=match.seed,
            p1_points=match.p1_points,
            p2_points=match.p2_points,
            cancelled_by=match.cancelled_by,
            cancel_reason=match.cancel_reason,
            created_at=match.created_at,
            finished_at=match.finished_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("Match could not be persisted") from exc
        return self._to_domain(model)

    async def update_status(self, match_id: UUID, status: MatchStatus) -> None:
        if status not in (MatchStatus.RUNNING, MatchStatus.PAUSED):
            raise InvalidStateTransitionError(
                f"update_status supports only RUNNING/PAUSED, got {status.value}"
            )
        stmt = (
            update(MatchModel)
            .where(
                MatchModel.id == match_id,
                MatchModel.status.in_([MatchStatus.RUNNING.value, MatchStatus.PAUSED.value]),
            )
            .values(status=status.value)
        )
        await self._session.execute(stmt)

    async def abort_unfinished_matches(self) -> int:
        """Mark stale RUNNING/PAUSED matches as FINISHED with outcome ABORTED on startup."""
        stmt = (
            update(MatchModel)
            .where(MatchModel.status.in_([MatchStatus.RUNNING.value, MatchStatus.PAUSED.value]))
            .values(
                status=MatchStatus.FINISHED.value,
                outcome=MatchOutcome.ABORTED.value,
                winner_id=None,
                p1_points=0,
                p2_points=0,
                finished_at=datetime.now(UTC),
            )
        )
        result = await self._session.execute(stmt)
        return int(result.rowcount or 0)

    async def save_with_points(
        self,
        match_id: UUID,
        outcome: MatchOutcome,
        winner_id: UUID | None,
        p1_points: int,
        p2_points: int,
    ) -> Match:
        """Atomically finalize match and add rating points to both players."""
        if p1_points < 0 or p2_points < 0:
            raise ValidationError("Awarded points cannot be negative")

        try:
            stmt = (
                select(MatchModel)
                .where(MatchModel.id == match_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            model = (await self._session.execute(stmt)).scalar_one_or_none()
            if model is None:
                raise NotFoundError(f"Match {match_id} not found")

            if model.status in (MatchStatus.FINISHED.value, MatchStatus.CANCELLED.value):
                return self._to_domain(model)

            if model.status not in (MatchStatus.RUNNING.value, MatchStatus.PAUSED.value):
                raise InvalidStateTransitionError(f"Cannot finish match from status {model.status}")

            if outcome in (MatchOutcome.WIN, MatchOutcome.TECH_WIN):
                if winner_id not in (model.player1_id, model.player2_id):
                    raise ValidationError("winner_id must belong to match participants")
            elif winner_id is not None:
                raise ValidationError(f"winner_id must be None for outcome {outcome.value}")

            model.status = MatchStatus.FINISHED.value
            model.outcome = outcome.value
            model.winner_id = winner_id
            model.p1_points = p1_points
            model.p2_points = p2_points
            model.finished_at = datetime.now(UTC)
            await self._session.flush()

            user_repo = SQLAlchemyUserRepository(self._session)
            point_updates = sorted(
                [(model.player1_id, p1_points), (model.player2_id, p2_points)],
                key=lambda item: item[0],
            )
            for user_id, delta in point_updates:
                if delta != 0:
                    await user_repo.add_points(user_id, delta)

            return self._to_domain(model)
        except Exception:
            await self._session.rollback()
            raise

    async def cancel_and_revert_points(
        self,
        match_id: UUID,
        admin_id: UUID,
        reason: str,
    ) -> Match:
        """Atomically cancel a FINISHED match, subtract awarded points, and append AuditLog."""
        cleaned_reason = reason.strip()
        if not cleaned_reason:
            raise ValidationError("Причина отмены результата матча обязательна")

        try:
            lock_stmt = (
                select(MatchModel)
                .where(MatchModel.id == match_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            model = (await self._session.execute(lock_stmt)).scalar_one_or_none()
            if model is None:
                raise NotFoundError("Матч не найден")
            if model.status != MatchStatus.FINISHED.value:
                raise ConflictError(
                    f"Отменить результат можно только для завершённого матча (статус: {model.status})"
                )

            model.status = MatchStatus.CANCELLED.value
            model.cancelled_by = admin_id
            model.cancel_reason = cleaned_reason
            await self._session.flush()

            point_reverts = sorted(
                [(model.player1_id, model.p1_points), (model.player2_id, model.p2_points)],
                key=lambda item: item[0],
            )
            for uid, pts in point_reverts:
                if pts > 0:
                    await self._session.execute(
                        update(UserModel)
                        .where(UserModel.id == uid)
                        .values(total_points=func.greatest(UserModel.total_points - pts, 0))
                    )

            audit_repo = SQLAlchemyAuditRepository(self._session)
            await audit_repo.append(
                AuditLog(
                    id=uuid4(),
                    actor_id=admin_id,
                    action="CANCEL_MATCH",
                    target_id=match_id,
                    reason=cleaned_reason,
                )
            )
            return self._to_domain(model)
        except Exception:
            await self._session.rollback()
            raise

    async def list_matches(self, status_filter: MatchStatus | None = None) -> list[Match]:
        stmt = select(
            MatchModel.id,
            MatchModel.player1_id,
            MatchModel.player2_id,
            MatchModel.level,
            MatchModel.status,
            MatchModel.outcome,
            MatchModel.winner_id,
            MatchModel.p1_points,
            MatchModel.p2_points,
            MatchModel.cancelled_by,
            MatchModel.cancel_reason,
            MatchModel.created_at,
            MatchModel.finished_at,
        )
        if status_filter is not None:
            stmt = stmt.where(MatchModel.status == status_filter.value)
        stmt = stmt.order_by(MatchModel.created_at.desc())
        rows = (await self._session.execute(stmt)).all()
        return [
            Match(
                id=row.id,
                player1_id=row.player1_id,
                player2_id=row.player2_id,
                level=DifficultyLevel(row.level),
                status=MatchStatus(row.status),
                seed=0,
                outcome=MatchOutcome(row.outcome) if row.outcome is not None else None,
                winner_id=row.winner_id,
                p1_points=row.p1_points,
                p2_points=row.p2_points,
                cancelled_by=row.cancelled_by,
                cancel_reason=row.cancel_reason,
                created_at=row.created_at,
                finished_at=row.finished_at,
            )
            for row in rows
        ]

    async def get_user_history(self, user_id: UUID) -> list[Match]:
        stmt = (
            select(
                MatchModel.id,
                MatchModel.player1_id,
                MatchModel.player2_id,
                MatchModel.level,
                MatchModel.status,
                MatchModel.outcome,
                MatchModel.winner_id,
                MatchModel.p1_points,
                MatchModel.p2_points,
                MatchModel.cancelled_by,
                MatchModel.cancel_reason,
                MatchModel.created_at,
                MatchModel.finished_at,
            )
            .where(
                or_(MatchModel.player1_id == user_id, MatchModel.player2_id == user_id),
                MatchModel.status.in_([MatchStatus.FINISHED.value, MatchStatus.CANCELLED.value]),
            )
            .order_by(MatchModel.finished_at.desc().nulls_last(), MatchModel.created_at.desc())
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            Match(
                id=row.id,
                player1_id=row.player1_id,
                player2_id=row.player2_id,
                level=DifficultyLevel(row.level),
                status=MatchStatus(row.status),
                seed=0,
                outcome=MatchOutcome(row.outcome) if row.outcome is not None else None,
                winner_id=row.winner_id,
                p1_points=row.p1_points,
                p2_points=row.p2_points,
                cancelled_by=row.cancelled_by,
                cancel_reason=row.cancel_reason,
                created_at=row.created_at,
                finished_at=row.finished_at,
            )
            for row in rows
        ]


class SQLAlchemyComplaintRepository(IComplaintRepository):
    """PostgreSQL implementation of IComplaintRepository using SQLAlchemy 2.0 Async."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _to_domain(model: ComplaintModel) -> Complaint:
        return Complaint(
            id=model.id,
            match_id=model.match_id,
            reporter_id=model.reporter_id,
            accused_id=model.accused_id,
            reason=model.reason,
            status=ComplaintStatus(model.status),
            moderator_id=model.moderator_id,
            decision=ComplaintDecision(model.decision) if model.decision is not None else None,
            created_at=model.created_at,
            resolved_at=model.resolved_at,
        )

    async def create(self, complaint: Complaint) -> Complaint:
        model = ComplaintModel(
            id=complaint.id,
            match_id=complaint.match_id,
            reporter_id=complaint.reporter_id,
            accused_id=complaint.accused_id,
            moderator_id=complaint.moderator_id,
            reason=complaint.reason,
            status=complaint.status.value,
            decision=complaint.decision.value if complaint.decision is not None else None,
            created_at=complaint.created_at,
            resolved_at=complaint.resolved_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("Жалоба на этот матч уже подана") from exc
        return self._to_domain(model)

    async def get_by_id(self, complaint_id: UUID) -> Complaint | None:
        result = await self._session.execute(
            select(ComplaintModel).where(ComplaintModel.id == complaint_id)
        )
        model = result.scalar_one_or_none()
        return self._to_domain(model) if model is not None else None

    async def list_submitted(self) -> list[Complaint]:
        stmt = (
            select(ComplaintModel)
            .where(ComplaintModel.status == ComplaintStatus.SUBMITTED.value)
            .order_by(ComplaintModel.created_at.asc())
        )
        models = (await self._session.execute(stmt)).scalars().all()
        return [self._to_domain(m) for m in models]

    async def list_in_review_by_moderator(self, mod_id: UUID) -> list[Complaint]:
        stmt = (
            select(ComplaintModel)
            .where(
                ComplaintModel.status == ComplaintStatus.IN_REVIEW.value,
                ComplaintModel.moderator_id == mod_id,
            )
            .order_by(ComplaintModel.created_at.asc())
        )
        models = (await self._session.execute(stmt)).scalars().all()
        return [self._to_domain(m) for m in models]

    async def claim_atomic(self, complaint_id: UUID, mod_id: UUID) -> bool:
        """Atomically claim a SUBMITTED complaint via single conditional UPDATE."""
        stmt = (
            update(ComplaintModel)
            .where(
                ComplaintModel.id == complaint_id,
                ComplaintModel.status == ComplaintStatus.SUBMITTED.value,
            )
            .values(
                status=ComplaintStatus.IN_REVIEW.value,
                moderator_id=mod_id,
            )
            .returning(ComplaintModel.id)
        )
        claimed_id = (await self._session.execute(stmt)).scalar_one_or_none()
        return claimed_id is not None

    async def resolve(
        self,
        complaint_id: UUID,
        mod_id: UUID,
        decision: ComplaintDecision,
    ) -> Complaint:
        """Persist final decision (and block accused user atomically on BAN)."""
        lock_stmt = (
            select(ComplaintModel)
            .where(ComplaintModel.id == complaint_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(lock_stmt)).scalar_one_or_none()
        if model is None:
            raise NotFoundError("Жалоба не найдена")
        if model.status == ComplaintStatus.RESOLVED.value:
            raise ConflictError("Решение по жалобе уже вынесено")
        if model.status != ComplaintStatus.IN_REVIEW.value:
            raise ConflictError("Жалоба не находится на рассмотрении")
        if model.moderator_id != mod_id:
            raise ForbiddenError("Жалоба назначена другому модератору")

        upd = (
            update(ComplaintModel)
            .where(
                ComplaintModel.id == complaint_id,
                ComplaintModel.status == ComplaintStatus.IN_REVIEW.value,
                ComplaintModel.moderator_id == mod_id,
            )
            .values(
                status=ComplaintStatus.RESOLVED.value,
                decision=decision.value,
                resolved_at=datetime.now(UTC),
            )
            .returning(ComplaintModel)
            .execution_options(populate_existing=True)
        )
        updated_model = (await self._session.execute(upd)).scalar_one_or_none()
        if updated_model is None:
            raise ConflictError("Не удалось сохранить решение по жалобе")

        if decision == ComplaintDecision.BAN:
            await SQLAlchemyUserRepository(self._session).update_status(
                updated_model.accused_id,
                UserStatus.BLOCKED,
            )

        return self._to_domain(updated_model)

    async def release_by_moderator(self, mod_id: UUID) -> int:
        stmt = (
            update(ComplaintModel)
            .where(
                ComplaintModel.moderator_id == mod_id,
                ComplaintModel.status == ComplaintStatus.IN_REVIEW.value,
            )
            .values(
                status=ComplaintStatus.SUBMITTED.value,
                moderator_id=None,
            )
        )
        result = await self._session.execute(stmt)
        return int(result.rowcount or 0)

    async def list_reported_match_ids(self, reporter_id: UUID) -> set[UUID]:
        stmt = select(ComplaintModel.match_id).where(ComplaintModel.reporter_id == reporter_id)
        return set((await self._session.execute(stmt)).scalars().all())


class SQLAlchemyAuditRepository(IAuditRepository):
    """Append-only PostgreSQL implementation of IAuditRepository (no update/delete)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append(self, log: AuditLog) -> AuditLog:
        model = AuditLogModel(
            id=log.id,
            actor_id=log.actor_id,
            action=log.action,
            target_id=log.target_id,
            reason=log.reason,
            created_at=log.created_at,
        )
        self._session.add(model)
        await self._session.flush()
        return AuditLog(
            id=model.id,
            actor_id=model.actor_id,
            action=model.action,
            target_id=model.target_id,
            reason=model.reason,
            created_at=model.created_at,
        )
