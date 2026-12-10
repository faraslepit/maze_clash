import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.domain.entities import Complaint, Match, User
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
from app.domain.repositories import IComplaintRepository, IMatchRepository, IUserRepository
from app.modules.moderation.complaint_service import ComplaintService
from app.modules.rating.dto import LeaderboardPageCacheDTO, PersonalMatchOutcome
from app.modules.rating.ports import ILeaderboardCache, NoopLeaderboardCache
from app.modules.rating.service import RatingService


class _FakeMatchRepository(IMatchRepository):
    def __init__(self, matches: list[Match] | None = None) -> None:
        self._matches: dict[UUID, Match] = {m.id: m for m in (matches or [])}
        self.save_calls: int = 0
        self.events: list[str] = []

    async def get_by_id(self, match_id: UUID) -> Match | None:
        return self._matches.get(match_id)

    async def create_match(self, match: Match) -> Match:
        self._matches[match.id] = match
        return match

    async def update_status(self, match_id: UUID, status: MatchStatus) -> None:
        match = self._matches[match_id]
        match.status = status

    async def save_with_points(
        self,
        match_id: UUID,
        outcome: MatchOutcome,
        winner_id: UUID | None,
        p1_points: int,
        p2_points: int,
    ) -> Match:
        self.save_calls += 1
        self.events.append("save_with_points")
        match = self._matches[match_id]
        if match.status in (MatchStatus.FINISHED, MatchStatus.CANCELLED):
            return match
        match.finish(
            outcome=outcome,
            winner_id=winner_id,
            p1_points=p1_points,
            p2_points=p2_points,
            finished_at=datetime.now(UTC),
        )
        return match

    async def cancel_and_revert_points(self, match_id: UUID, admin_id: UUID, reason: str) -> Match:
        raise NotImplementedError

    async def list_matches(self, status_filter: MatchStatus | None = None) -> list[Match]:
        raise NotImplementedError

    async def get_user_history(self, user_id: UUID) -> list[Match]:
        items = [
            m
            for m in self._matches.values()
            if (m.player1_id == user_id or m.player2_id == user_id)
            and m.status in (MatchStatus.FINISHED, MatchStatus.CANCELLED)
        ]
        return sorted(
            items,
            key=lambda m: m.finished_at or m.created_at,
            reverse=True,
        )


class _SpyLeaderboardCache:
    def __init__(self, event_log: list[str] | None = None) -> None:
        self.invalidate_calls: int = 0
        self.get_calls: int = 0
        self.set_calls: int = 0
        self._pages: dict[tuple[int, int], LeaderboardPageCacheDTO] = {}
        self._event_log = event_log

    async def get_page(self, page: int, page_size: int) -> LeaderboardPageCacheDTO | None:
        self.get_calls += 1
        return self._pages.get((page, page_size))

    async def set_page(self, page_dto: LeaderboardPageCacheDTO) -> None:
        self.set_calls += 1
        self._pages[(page_dto.page, page_dto.page_size)] = page_dto

    async def invalidate(self) -> None:
        self.invalidate_calls += 1
        self._pages.clear()
        if self._event_log is not None:
            self._event_log.append("invalidate")


class _FakeUserLeaderboardRepo(IUserRepository):
    def __init__(self, users: list[User]) -> None:
        self._users = users
        self.list_calls: int = 0
        self.rank_calls: int = 0

    async def get_by_id(self, user_id: UUID) -> User | None:
        return next((u for u in self._users if u.id == user_id), None)

    async def get_by_login_ci(self, username: str) -> User | None:
        raise NotImplementedError

    async def create(self, user: User) -> User:
        raise NotImplementedError

    async def update_status(self, user_id: UUID, status: UserStatus) -> User:
        raise NotImplementedError

    async def update_role(self, user_id: UUID, role: UserRole) -> User:
        raise NotImplementedError

    async def list_users(self, query: str | None = None) -> list[User]:
        raise NotImplementedError

    async def list_leaderboard(self, page: int, page_size: int) -> tuple[list[User], int]:
        self.list_calls += 1
        ordered = sorted(
            [
                u
                for u in self._users
                if u.status == UserStatus.ACTIVE and u.role in (UserRole.PLAYER, UserRole.MODERATOR)
            ],
            key=lambda u: (-u.total_points, u.username),
        )
        offset = (page - 1) * page_size
        return ordered[offset : offset + page_size], len(ordered)

    async def get_leaderboard_rank(self, user_id: UUID) -> tuple[User, int] | None:
        self.rank_calls += 1
        ordered = sorted(
            [
                u
                for u in self._users
                if u.status == UserStatus.ACTIVE and u.role in (UserRole.PLAYER, UserRole.MODERATOR)
            ],
            key=lambda u: (-u.total_points, u.username),
        )
        for idx, user in enumerate(ordered, start=1):
            if user.id == user_id:
                return user, idx
        return None


def _make_running_match(status: MatchStatus = MatchStatus.RUNNING) -> Match:
    return Match(
        id=uuid4(),
        player1_id=uuid4(),
        player2_id=uuid4(),
        level=DifficultyLevel.MEDIUM,
        status=status,
        seed=12345,
    )


async def test_rating_finalize_match_awards_points_for_all_four_outcomes() -> None:
    # 1. WIN -> +3 to winner (player1), 0 to loser (player2)
    m_win_p1 = _make_running_match()
    # 2. WIN -> +3 to winner (player2), 0 to loser (player1)
    m_win_p2 = _make_running_match()
    # 3. DRAW -> +1 / +1
    m_draw = _make_running_match()
    # 4. TECH_WIN -> +3 / 0 (from PAUSED)
    m_tech = _make_running_match(status=MatchStatus.PAUSED)
    # 5. ABORTED -> 0 / 0
    m_abort = _make_running_match()

    repo = _FakeMatchRepository([m_win_p1, m_win_p2, m_draw, m_tech, m_abort])
    cache = _SpyLeaderboardCache()
    service = RatingService(match_repo=repo, leaderboard_cache=cache)

    assert isinstance(cache, ILeaderboardCache)
    assert isinstance(NoopLeaderboardCache(), ILeaderboardCache)

    res_win_p1 = await service.finalize_match(m_win_p1.id, MatchOutcome.WIN, m_win_p1.player1_id)
    assert res_win_p1 == {m_win_p1.player1_id: 3, m_win_p1.player2_id: 0}

    res_win_p2 = await service.finalize_match(m_win_p2.id, MatchOutcome.WIN, m_win_p2.player2_id)
    assert res_win_p2 == {m_win_p2.player1_id: 0, m_win_p2.player2_id: 3}

    res_draw = await service.finalize_match(m_draw.id, MatchOutcome.DRAW, None)
    assert res_draw == {m_draw.player1_id: 1, m_draw.player2_id: 1}

    res_tech = await service.finalize_match(m_tech.id, MatchOutcome.TECH_WIN, m_tech.player2_id)
    assert res_tech == {m_tech.player1_id: 0, m_tech.player2_id: 3}

    res_abort = await service.finalize_match(m_abort.id, MatchOutcome.ABORTED, None)
    assert res_abort == {m_abort.player1_id: 0, m_abort.player2_id: 0}

    assert cache.invalidate_calls == 5
    assert repo.save_calls == 5


async def test_rating_finalize_match_validates_winner_and_missing_match() -> None:
    match = _make_running_match()
    repo = _FakeMatchRepository([match])
    cache = _SpyLeaderboardCache()
    service = RatingService(match_repo=repo, leaderboard_cache=cache)

    with pytest.raises(NotFoundError):
        await service.finalize_match(uuid4(), MatchOutcome.ABORTED, None)

    # WIN / TECH_WIN require a valid participant as winner_id
    with pytest.raises(ValidationError):
        await service.finalize_match(match.id, MatchOutcome.WIN, None)

    with pytest.raises(ValidationError):
        await service.finalize_match(match.id, MatchOutcome.TECH_WIN, None)

    with pytest.raises(ValidationError):
        await service.finalize_match(match.id, MatchOutcome.WIN, uuid4())

    with pytest.raises(ValidationError):
        await service.finalize_match(match.id, MatchOutcome.TECH_WIN, uuid4())

    # DRAW / ABORTED forbid winner_id
    with pytest.raises(ValidationError):
        await service.finalize_match(match.id, MatchOutcome.DRAW, match.player1_id)

    with pytest.raises(ValidationError):
        await service.finalize_match(match.id, MatchOutcome.ABORTED, match.player2_id)

    assert repo.save_calls == 0
    assert cache.invalidate_calls == 0


async def test_rating_finalize_match_idempotency_and_post_commit_invalidation() -> None:
    match = _make_running_match()
    repo = _FakeMatchRepository([match])
    cache = _SpyLeaderboardCache(event_log=repo.events)

    async def _commit() -> None:
        repo.events.append("commit")

    service = RatingService(match_repo=repo, leaderboard_cache=cache, commit=_commit)

    first = await service.finalize_match(match.id, MatchOutcome.WIN, match.player1_id)
    assert first == {match.player1_id: 3, match.player2_id: 0}
    assert repo.events == ["save_with_points", "commit", "invalidate"]

    # Repeated call for already FINISHED match does not re-save or re-invalidate
    second = await service.finalize_match(match.id, MatchOutcome.WIN, match.player1_id)
    assert second == {match.player1_id: 3, match.player2_id: 0}
    assert repo.save_calls == 1
    assert cache.invalidate_calls == 1

    # CANCELLED match returns 0/0 without side effects
    cancelled = _make_running_match()
    cancelled.finish(MatchOutcome.WIN, cancelled.player1_id, 3, 0)
    cancelled.cancel_result(uuid4(), "Cheating")
    await repo.create_match(cancelled)

    cancelled_deltas = await service.finalize_match(
        cancelled.id, MatchOutcome.WIN, cancelled.player1_id
    )
    assert cancelled_deltas == {cancelled.player1_id: 0, cancelled.player2_id: 0}
    assert repo.save_calls == 1
    assert cache.invalidate_calls == 1


async def test_rating_noop_cache_default_works() -> None:
    match = _make_running_match()
    repo = _FakeMatchRepository([match])
    service = RatingService(match_repo=repo)

    deltas = await service.finalize_match(match.id, MatchOutcome.DRAW, None)
    assert deltas == {match.player1_id: 1, match.player2_id: 1}


def test_rating_module_has_no_framework_or_db_imports() -> None:
    forbidden = {"sqlalchemy", "fastapi", "redis", "asyncpg", "alembic"}
    rating_dir = Path(__file__).resolve().parents[2] / "app" / "modules" / "rating"

    for py_file in rating_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden, f"{py_file}: {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden, f"{py_file}: {node.module}"


async def test_rating_get_history_outcomes_cancelled_and_pagination() -> None:
    now = datetime.now(UTC)
    p1 = User(
        id=uuid4(),
        username="hero_p1",
        password_hash="",
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
    )
    p2 = User(
        id=uuid4(),
        username="rival_p2",
        password_hash="",
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
    )
    m_win = Match(
        id=uuid4(),
        player1_id=p1.id,
        player2_id=p2.id,
        level=DifficultyLevel.EASY,
        status=MatchStatus.FINISHED,
        seed=1,
        outcome=MatchOutcome.WIN,
        winner_id=p1.id,
        p1_points=3,
        p2_points=0,
        finished_at=now - timedelta(minutes=1),
    )
    m_tech_loss = Match(
        id=uuid4(),
        player1_id=p2.id,
        player2_id=p1.id,
        level=DifficultyLevel.MEDIUM,
        status=MatchStatus.FINISHED,
        seed=2,
        outcome=MatchOutcome.TECH_WIN,
        winner_id=p2.id,
        p1_points=3,
        p2_points=0,
        finished_at=now - timedelta(minutes=2),
    )
    m_cancelled = Match(
        id=uuid4(),
        player1_id=p1.id,
        player2_id=p2.id,
        level=DifficultyLevel.HARD,
        status=MatchStatus.CANCELLED,
        seed=3,
        outcome=MatchOutcome.DRAW,
        p1_points=1,
        p2_points=1,
        cancelled_by=uuid4(),
        cancel_reason="Exploit",
        finished_at=now - timedelta(minutes=3),
    )
    m_running = Match(
        id=uuid4(),
        player1_id=p1.id,
        player2_id=p2.id,
        level=DifficultyLevel.EASY,
        status=MatchStatus.RUNNING,
        seed=4,
    )

    complaint_repo = _FakeComplaintRepo()
    await complaint_repo.create(
        Complaint(
            id=uuid4(),
            match_id=m_win.id,
            reporter_id=p1.id,
            accused_id=p2.id,
            reason="Test",
        )
    )
    service = RatingService(
        match_repo=_FakeMatchRepository([m_win, m_tech_loss, m_cancelled, m_running]),
        user_repo=_FakeModerationUserRepo([p1, p2]),
        complaint_repo=complaint_repo,
    )

    with pytest.raises(ValidationError):
        await service.get_history(p1.id, page=0)
    with pytest.raises(ValidationError):
        await service.get_history(p1.id, page=1, page_size=101)

    p1_page1 = await service.get_history(p1.id, page=1, page_size=2)
    assert p1_page1.total_items == 3
    assert p1_page1.total_pages == 2
    assert [i.match_id for i in p1_page1.items] == [m_win.id, m_tech_loss.id]
    assert p1_page1.items[0].outcome == PersonalMatchOutcome.WIN
    assert p1_page1.items[0].points_delta == 3
    assert p1_page1.items[0].has_complaint is True
    assert p1_page1.items[1].outcome == PersonalMatchOutcome.TECH_LOSS
    assert p1_page1.items[1].points_delta == 0
    assert p1_page1.items[1].has_complaint is False

    p1_page2 = await service.get_history(p1.id, page=2, page_size=2)
    assert len(p1_page2.items) == 1
    assert p1_page2.items[0].is_cancelled is True
    assert p1_page2.items[0].outcome == PersonalMatchOutcome.DRAW
    assert p1_page2.items[0].points_delta == 0
    assert p1_page2.items[0].cancel_reason == "Exploit"

    # Perspective of p2 on m_win (LOSS) and m_tech_loss (TECH_WIN)
    p2_hist = await service.get_history(p2.id, page=1, page_size=10)
    assert [i.outcome for i in p2_hist.items] == [
        PersonalMatchOutcome.LOSS,
        PersonalMatchOutcome.TECH_WIN,
        PersonalMatchOutcome.DRAW,
    ]


async def test_rating_get_leaderboard_cache_miss_then_hit_and_validation() -> None:
    u1 = User(
        id=uuid4(),
        username="alice",
        password_hash="",
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
        total_points=12,
    )
    u2 = User(
        id=uuid4(),
        username="bob",
        password_hash="",
        role=UserRole.MODERATOR,
        status=UserStatus.ACTIVE,
        total_points=5,
    )
    u3 = User(
        id=uuid4(),
        username="newbie",
        password_hash="",
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
        total_points=0,
    )
    user_repo = _FakeUserLeaderboardRepo([u1, u2, u3])
    match_repo = _FakeMatchRepository()
    cache = _SpyLeaderboardCache()
    service = RatingService(
        match_repo=match_repo,
        user_repo=user_repo,
        leaderboard_cache=cache,
    )

    with pytest.raises(ValidationError):
        await service.get_leaderboard(u1.id, page=0, page_size=20)
    with pytest.raises(ValidationError):
        await service.get_leaderboard(u1.id, page=1, page_size=0)
    with pytest.raises(ValidationError):
        await service.get_leaderboard(u1.id, page=1, page_size=101)

    # First call -> cache miss -> loads from repo and writes to cache
    first = await service.get_leaderboard(u3.id, page=1, page_size=2)
    assert user_repo.list_calls == 1
    assert cache.set_calls == 1
    assert first.total_items == 3
    assert first.total_pages == 2
    assert [e.username for e in first.items] == ["alice", "bob"]
    assert first.current_user is not None
    assert first.current_user.user_id == u3.id
    assert first.current_user.rank == 3
    assert first.current_user.total_points == 0

    # Second call -> cache hit -> no additional list_leaderboard call
    second = await service.get_leaderboard(u2.id, page=1, page_size=2)
    assert user_repo.list_calls == 1
    assert cache.get_calls == 2
    assert cache.set_calls == 1
    assert second.current_user is not None
    assert second.current_user.user_id == u2.id
    assert second.current_user.rank == 2


class _FakeComplaintRepo(IComplaintRepository):
    def __init__(self) -> None:
        self._items: dict[UUID, Complaint] = {}

    async def create(self, complaint: Complaint) -> Complaint:
        for existing in self._items.values():
            if (
                existing.match_id == complaint.match_id
                and existing.reporter_id == complaint.reporter_id
            ):
                raise ConflictError("Жалоба на этот матч уже подана")
        self._items[complaint.id] = complaint
        return complaint

    async def get_by_id(self, complaint_id: UUID) -> Complaint | None:
        return self._items.get(complaint_id)

    async def list_submitted(self) -> list[Complaint]:
        return [c for c in self._items.values() if c.status == ComplaintStatus.SUBMITTED]

    async def list_in_review_by_moderator(self, mod_id: UUID) -> list[Complaint]:
        return [
            c
            for c in self._items.values()
            if c.status == ComplaintStatus.IN_REVIEW and c.moderator_id == mod_id
        ]

    async def claim_atomic(self, complaint_id: UUID, mod_id: UUID) -> bool:
        c = self._items.get(complaint_id)
        if c is None or c.status != ComplaintStatus.SUBMITTED:
            return False
        c.assign(mod_id)
        return True

    async def resolve(
        self, complaint_id: UUID, mod_id: UUID, decision: ComplaintDecision
    ) -> Complaint:
        c = self._items[complaint_id]
        c.resolve(decision, mod_id)
        return c

    async def release_by_moderator(self, mod_id: UUID) -> int:
        count = 0
        for c in self._items.values():
            if c.status == ComplaintStatus.IN_REVIEW and c.moderator_id == mod_id:
                c.return_to_queue()
                count += 1
        return count

    async def list_reported_match_ids(self, reporter_id: UUID) -> set[UUID]:
        return {c.match_id for c in self._items.values() if c.reporter_id == reporter_id}


class _FakeModerationUserRepo(_FakeUserLeaderboardRepo):
    async def update_status(self, user_id: UUID, status: UserStatus) -> User:
        for user in self._users:
            if user.id == user_id:
                user.status = status
                return user
        raise NotFoundError("User not found")


async def test_moderation_complaint_submit_claim_and_decide_rules() -> None:
    p1 = User(
        id=uuid4(),
        username="p1",
        password_hash="",
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
    )
    p2 = User(
        id=uuid4(),
        username="p2",
        password_hash="",
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
    )
    mod1 = User(
        id=uuid4(),
        username="mod1",
        password_hash="",
        role=UserRole.MODERATOR,
        status=UserStatus.ACTIVE,
    )
    mod2 = User(
        id=uuid4(),
        username="mod2",
        password_hash="",
        role=UserRole.MODERATOR,
        status=UserStatus.ACTIVE,
    )
    outsider = User(
        id=uuid4(),
        username="outsider",
        password_hash="",
        role=UserRole.PLAYER,
        status=UserStatus.ACTIVE,
    )

    running_match = Match(
        id=uuid4(),
        player1_id=p1.id,
        player2_id=p2.id,
        level=DifficultyLevel.EASY,
        status=MatchStatus.RUNNING,
        seed=1,
    )
    finished_match = Match(
        id=uuid4(),
        player1_id=p1.id,
        player2_id=p2.id,
        level=DifficultyLevel.EASY,
        status=MatchStatus.FINISHED,
        seed=2,
        outcome=MatchOutcome.WIN,
        winner_id=p1.id,
    )
    mod_match = Match(
        id=uuid4(),
        player1_id=mod1.id,
        player2_id=p2.id,
        level=DifficultyLevel.EASY,
        status=MatchStatus.FINISHED,
        seed=3,
        outcome=MatchOutcome.WIN,
        winner_id=mod1.id,
    )

    complaint_repo = _FakeComplaintRepo()
    match_repo = _FakeMatchRepository([running_match, finished_match, mod_match])
    user_repo = _FakeModerationUserRepo([p1, p2, mod1, mod2, outsider])
    cache = _SpyLeaderboardCache()
    service = ComplaintService(
        complaint_repo=complaint_repo,
        match_repo=match_repo,
        user_repo=user_repo,
        leaderboard_cache=cache,
    )

    # Validation & participant/status checks on submit
    with pytest.raises(ValidationError):
        await service.submit(reporter_id=p1.id, match_id=finished_match.id, reason="   ")
    with pytest.raises(ForbiddenError):
        await service.submit(reporter_id=outsider.id, match_id=finished_match.id, reason="Cheat")
    with pytest.raises(InvalidStateTransitionError):
        await service.submit(reporter_id=p1.id, match_id=running_match.id, reason="Early")

    created = await service.submit(
        reporter_id=p1.id, match_id=finished_match.id, reason="Suspicious moves"
    )
    assert created.accused_id == p2.id
    assert created.status == ComplaintStatus.SUBMITTED

    # Duplicate submit rejected
    with pytest.raises(ConflictError):
        await service.submit(reporter_id=p1.id, match_id=finished_match.id, reason="Again")

    # Moderator cannot claim complaint on own match (Д-14 / Д-16)
    own_c = await service.submit(reporter_id=p2.id, match_id=mod_match.id, reason="Self match")
    queue_for_mod1 = await service.list_queue(mod1.id)
    own_item = next(i for i in queue_for_mod1.submitted if i.id == own_c.id)
    assert own_item.can_claim is False
    with pytest.raises(ForbiddenError):
        await service.take_for_review(own_c.id, mod1.id)

    # Claim by mod1 succeeds; second claim by mod2 fails with ConflictError
    claimed = await service.take_for_review(created.id, mod1.id)
    assert claimed.status == ComplaintStatus.IN_REVIEW
    with pytest.raises(ConflictError):
        await service.take_for_review(created.id, mod2.id)

    # Decide by another moderator rejected; REJECT by mod1 does NOT ban or invalidate cache
    with pytest.raises(ForbiddenError):
        await service.decide(created.id, mod2.id, ComplaintDecision.REJECT)

    rejected = await service.decide(created.id, mod1.id, ComplaintDecision.REJECT)
    assert rejected.status == ComplaintStatus.RESOLVED
    assert rejected.decision == ComplaintDecision.REJECT
    assert p2.status == UserStatus.ACTIVE
    assert cache.invalidate_calls == 0

    # Re-deciding resolved complaint fails
    with pytest.raises(ConflictError):
        await service.decide(created.id, mod1.id, ComplaintDecision.BAN)

    # BAN blocks accused & invalidates leaderboard cache; already-BLOCKED succeeds cleanly (СЦ-10 И4)
    await service.take_for_review(own_c.id, mod2.id)
    banned = await service.decide(own_c.id, mod2.id, ComplaintDecision.BAN)
    assert banned.decision == ComplaintDecision.BAN
    assert mod1.status == UserStatus.BLOCKED
    assert cache.invalidate_calls == 1

    # Already blocked accused (mod1) in another match -> BAN still succeeds cleanly
    m3 = Match(
        id=uuid4(),
        player1_id=p1.id,
        player2_id=mod1.id,
        level=DifficultyLevel.MEDIUM,
        status=MatchStatus.FINISHED,
        seed=4,
        outcome=MatchOutcome.DRAW,
    )
    await match_repo.create_match(m3)
    c3 = await service.submit(reporter_id=p1.id, match_id=m3.id, reason="Second match")
    await service.take_for_review(c3.id, mod2.id)
    c3_res = await service.decide(c3.id, mod2.id, ComplaintDecision.BAN)
    assert c3_res.status == ComplaintStatus.RESOLVED
    assert mod1.status == UserStatus.BLOCKED
    assert cache.invalidate_calls == 2


def test_moderation_module_has_no_framework_or_db_imports() -> None:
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
