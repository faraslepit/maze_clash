import ast
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest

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
    NotFoundError,
    ValidationError,
)
from app.domain.repositories import (
    IAuditRepository,
    IComplaintRepository,
    IMatchRepository,
    IUserRepository,
)
from app.modules.moderation.admin_service import AdminService
from app.modules.moderation.dto import AdminMatchItemDTO, AdminUserItemDTO


class _FakeUserRepo(IUserRepository):
    def __init__(self, users: list[User]) -> None:
        self._users: dict[UUID, User] = {u.id: u for u in users}

    async def get_by_id(self, user_id: UUID) -> User | None:
        return self._users.get(user_id)

    async def get_by_login_ci(self, username: str) -> User | None:
        raise NotImplementedError

    async def create(self, user: User) -> User:
        self._users[user.id] = user
        return user

    async def update_status(self, user_id: UUID, status: UserStatus) -> User:
        user = self._users[user_id]
        user.status = status
        return user

    async def update_role(self, user_id: UUID, role: UserRole) -> User:
        user = self._users[user_id]
        user.role = role
        return user

    async def list_users(self, query: str | None = None) -> list[User]:
        items = list(self._users.values())
        if query and query.strip():
            q = query.strip().lower()
            items = [u for u in items if q in u.username.lower()]
        return items

    async def list_leaderboard(self, page: int, page_size: int) -> tuple[list[User], int]:
        raise NotImplementedError

    async def get_leaderboard_rank(self, user_id: UUID) -> tuple[User, int] | None:
        raise NotImplementedError


class _FakeMatchRepo(IMatchRepository):
    def __init__(self, matches: list[Match], user_repo: _FakeUserRepo) -> None:
        self._matches: dict[UUID, Match] = {m.id: m for m in matches}
        self._user_repo = user_repo

    async def get_by_id(self, match_id: UUID) -> Match | None:
        return self._matches.get(match_id)

    async def create_match(self, match: Match) -> Match:
        raise NotImplementedError

    async def update_status(self, match_id: UUID, status: MatchStatus) -> None:
        raise NotImplementedError

    async def save_with_points(
        self,
        match_id: UUID,
        outcome: MatchOutcome,
        winner_id: UUID | None,
        p1_points: int,
        p2_points: int,
    ) -> Match:
        raise NotImplementedError

    async def cancel_and_revert_points(self, match_id: UUID, admin_id: UUID, reason: str) -> Match:
        match = self._matches.get(match_id)
        if match is None:
            raise NotFoundError("Матч не найден")
        if match.status != MatchStatus.FINISHED:
            raise ConflictError("Отменить можно только завершённый матч")
        match.cancel_result(admin_id, reason)
        p1 = await self._user_repo.get_by_id(match.player1_id)
        p2 = await self._user_repo.get_by_id(match.player2_id)
        if p1 is not None:
            p1.total_points = max(0, p1.total_points - match.p1_points)
        if p2 is not None:
            p2.total_points = max(0, p2.total_points - match.p2_points)
        return match

    async def list_matches(self, status_filter: MatchStatus | None = None) -> list[Match]:
        items = list(self._matches.values())
        if status_filter is not None:
            items = [m for m in items if m.status == status_filter]
        return items

    async def get_user_history(self, user_id: UUID) -> list[Match]:
        raise NotImplementedError


class _FakeComplaintRepo(IComplaintRepository):
    def __init__(self, complaints: list[Complaint]) -> None:
        self._items = complaints
        self.released_for: list[UUID] = []

    async def create(self, complaint: Complaint) -> Complaint:
        raise NotImplementedError

    async def get_by_id(self, complaint_id: UUID) -> Complaint | None:
        raise NotImplementedError

    async def list_submitted(self) -> list[Complaint]:
        raise NotImplementedError

    async def list_in_review_by_moderator(self, mod_id: UUID) -> list[Complaint]:
        raise NotImplementedError

    async def claim_atomic(self, complaint_id: UUID, mod_id: UUID) -> bool:
        raise NotImplementedError

    async def resolve(
        self, complaint_id: UUID, mod_id: UUID, decision: ComplaintDecision
    ) -> Complaint:
        raise NotImplementedError

    async def release_by_moderator(self, mod_id: UUID) -> int:
        self.released_for.append(mod_id)
        count = 0
        for c in self._items:
            if c.status == ComplaintStatus.IN_REVIEW and c.moderator_id == mod_id:
                c.return_to_queue()
                count += 1
        return count

    async def list_reported_match_ids(self, reporter_id: UUID) -> set[UUID]:
        return set()


class _FakeAuditRepo(IAuditRepository):
    def __init__(self) -> None:
        self.logs: list[AuditLog] = []

    async def append(self, log: AuditLog) -> AuditLog:
        self.logs.append(log)
        return log


class _SpyInvalidator:
    def __init__(self) -> None:
        self.calls: int = 0

    async def invalidate(self) -> None:
        self.calls += 1


async def test_admin_set_block_and_set_moderator_rules() -> None:
    admin = User(
        id=uuid4(),
        username="root_admin",
        password_hash="secret",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    other_admin = User(
        id=uuid4(),
        username="second_admin",
        password_hash="secret",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    player = User(
        id=uuid4(),
        username="alice_player",
        password_hash="secret",
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
        total_points=9,
    )
    blocked_player = User(
        id=uuid4(),
        username="bob_blocked",
        password_hash="secret",
        role=UserRole.PLAYER,
        status=UserStatus.BLOCKED,
    )

    c_in_review = Complaint(
        id=uuid4(),
        match_id=uuid4(),
        reporter_id=player.id,
        accused_id=blocked_player.id,
        reason="Test",
        status=ComplaintStatus.IN_REVIEW,
        moderator_id=player.id,
    )

    user_repo = _FakeUserRepo([admin, other_admin, player, blocked_player])
    match_repo = _FakeMatchRepo([], user_repo)
    complaint_repo = _FakeComplaintRepo([c_in_review])
    audit_repo = _FakeAuditRepo()
    cache = _SpyInvalidator()
    service = AdminService(
        user_repo=user_repo,
        match_repo=match_repo,
        complaint_repo=complaint_repo,
        audit_repo=audit_repo,
        leaderboard_cache=cache,
    )

    # DTO excludes password_hash
    users_resp = await service.list_users(query="alice")
    assert len(users_resp.items) == 1
    assert "password_hash" not in AdminUserItemDTO.model_fields

    # Self-block and blocking another ADMIN forbidden
    with pytest.raises(ForbiddenError):
        await service.set_block(admin_id=admin.id, target_user_id=admin.id, blocked=True)
    with pytest.raises(ForbiddenError):
        await service.set_block(admin_id=admin.id, target_user_id=other_admin.id, blocked=True)

    # Same-status transition rejected with ConflictError
    with pytest.raises(ConflictError):
        await service.set_block(admin_id=admin.id, target_user_id=blocked_player.id, blocked=True)

    # Valid unblock -> appends audit log and invalidates leaderboard
    unblocked = await service.set_block(
        admin_id=admin.id, target_user_id=blocked_player.id, blocked=False, reason="Appeal"
    )
    assert unblocked.status == UserStatus.ACTIVE
    assert cache.calls == 1
    assert audit_repo.logs[-1].action == "UNBLOCK_USER"
    assert audit_repo.logs[-1].reason == "Appeal"

    # Block again -> invalidates cache
    await service.set_block(admin_id=admin.id, target_user_id=blocked_player.id, blocked=True)
    assert cache.calls == 2
    assert audit_repo.logs[-1].action == "BLOCK_USER"

    # Cannot grant moderator to BLOCKED player
    with pytest.raises(ConflictError):
        await service.set_moderator(
            admin_id=admin.id, target_user_id=blocked_player.id, is_moderator=True
        )

    # Grant moderator to ACTIVE player
    promoted = await service.set_moderator(
        admin_id=admin.id, target_user_id=player.id, is_moderator=True
    )
    assert promoted.role == UserRole.MODERATOR
    assert audit_repo.logs[-1].action == "GRANT_MODERATOR"

    # Revoke moderator -> releases IN_REVIEW complaints and writes audit log
    demoted = await service.set_moderator(
        admin_id=admin.id, target_user_id=player.id, is_moderator=False
    )
    assert demoted.role == UserRole.PLAYER
    assert complaint_repo.released_for == [player.id]
    assert c_in_review.status == ComplaintStatus.SUBMITTED
    assert c_in_review.moderator_id is None
    assert audit_repo.logs[-1].action == "REVOKE_MODERATOR"


async def test_admin_list_matches_and_cancel_match_rules() -> None:
    admin_id = uuid4()
    p1 = User(
        id=uuid4(),
        username="p1",
        password_hash="",
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
        total_points=10,
    )
    p2 = User(
        id=uuid4(),
        username="p2",
        password_hash="",
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
        total_points=5,
    )
    m_running = Match(
        id=uuid4(),
        player1_id=p1.id,
        player2_id=p2.id,
        level=DifficultyLevel.EASY,
        status=MatchStatus.RUNNING,
        seed=777,
    )
    m_finished = Match(
        id=uuid4(),
        player1_id=p1.id,
        player2_id=p2.id,
        level=DifficultyLevel.HARD,
        status=MatchStatus.FINISHED,
        seed=888,
        outcome=MatchOutcome.WIN,
        winner_id=p1.id,
        p1_points=3,
        p2_points=0,
        finished_at=datetime.now(UTC),
    )

    user_repo = _FakeUserRepo([p1, p2])
    match_repo = _FakeMatchRepo([m_running, m_finished], user_repo)
    cache = _SpyInvalidator()
    service = AdminService(
        user_repo=user_repo,
        match_repo=match_repo,
        complaint_repo=_FakeComplaintRepo([]),
        audit_repo=_FakeAuditRepo(),
        leaderboard_cache=cache,
    )

    assert "seed" not in AdminMatchItemDTO.model_fields
    running_list = await service.list_matches(status_filter=MatchStatus.RUNNING)
    assert [m.id for m in running_list.items] == [m_running.id]

    with pytest.raises(ValidationError):
        await service.cancel_match(admin_id=admin_id, match_id=m_finished.id, reason="   ")

    with pytest.raises(ConflictError):
        await service.cancel_match(admin_id=admin_id, match_id=m_running.id, reason="Active")

    cancelled = await service.cancel_match(
        admin_id=admin_id, match_id=m_finished.id, reason="Confirmed exploit"
    )
    assert cancelled.status == MatchStatus.CANCELLED
    assert cancelled.cancel_reason == "Confirmed exploit"
    assert p1.total_points == 7
    assert p2.total_points == 5
    assert cache.calls == 1


def test_moderation_package_still_has_no_framework_or_db_imports() -> None:
    forbidden = {"sqlalchemy", "fastapi", "redis", "asyncpg", "alembic"}
    mod_dir = Path(__file__).resolve().parents[2] / "app" / "modules" / "moderation"

    for py_file in mod_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden, f"{py_file}: {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden, f"{py_file}: {node.module}"
