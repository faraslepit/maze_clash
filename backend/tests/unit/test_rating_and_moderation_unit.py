import ast
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.domain.entities import Match, User
from app.domain.enums import DifficultyLevel, MatchOutcome, MatchStatus, UserRole, UserStatus
from app.domain.exceptions import NotFoundError, ValidationError
from app.domain.repositories import IMatchRepository, IUserRepository
from app.modules.rating.dto import LeaderboardPageCacheDTO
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
        raise NotImplementedError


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
