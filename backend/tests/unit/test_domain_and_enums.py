import ast
from pathlib import Path
from uuid import uuid4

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
    ForbiddenError,
    InvalidStateTransitionError,
    ValidationError,
)


def _make_user(role: UserRole = UserRole.PLAYER, status: UserStatus = UserStatus.ACTIVE) -> User:
    return User(
        id=uuid4(),
        username="player_1",
        password_hash="argon2id$hash",
        role=role,
        status=status,
    )


def _make_match(status: MatchStatus = MatchStatus.RUNNING) -> Match:
    return Match(
        id=uuid4(),
        player1_id=uuid4(),
        player2_id=uuid4(),
        level=DifficultyLevel.EASY,
        status=status,
        seed=42,
    )


def test_user_can_login_and_can_play_rules() -> None:
    active_player = _make_user(UserRole.PLAYER, UserStatus.ACTIVE)
    active_mod = _make_user(UserRole.MODERATOR, UserStatus.ACTIVE)
    active_admin = _make_user(UserRole.ADMIN, UserStatus.ACTIVE)
    blocked_player = _make_user(UserRole.PLAYER, UserStatus.BLOCKED)

    assert active_player.can_login() is True
    assert active_player.can_play() is True

    assert active_mod.can_login() is True
    assert active_mod.can_play() is True

    assert active_admin.can_login() is True
    assert active_admin.can_play() is False

    assert blocked_player.can_login() is False
    assert blocked_player.can_play() is False


def test_match_lifecycle_transitions_ds1() -> None:
    match = _make_match(MatchStatus.RUNNING)
    match.finish(MatchOutcome.WIN, match.player1_id, p1_points=3, p2_points=0)
    assert match.status == MatchStatus.FINISHED
    assert match.winner_id == match.player1_id
    assert match.finished_at is not None

    with pytest.raises(InvalidStateTransitionError):
        match.finish(MatchOutcome.DRAW, None, p1_points=1, p2_points=1)

    admin_id = uuid4()
    with pytest.raises(ValidationError):
        match.cancel_result(admin_id, "   ")

    match.cancel_result(admin_id, "Detected exploit")
    assert match.status == MatchStatus.CANCELLED
    assert match.cancelled_by == admin_id
    assert match.cancel_reason == "Detected exploit"

    with pytest.raises(InvalidStateTransitionError):
        match.cancel_result(admin_id, "Second cancel")

    running_match = _make_match(MatchStatus.RUNNING)
    with pytest.raises(InvalidStateTransitionError):
        running_match.cancel_result(admin_id, "Cannot cancel active match")


def test_complaint_lifecycle_transitions_ds2() -> None:
    mod_id = uuid4()
    other_mod = uuid4()
    complaint = Complaint(
        id=uuid4(),
        match_id=uuid4(),
        reporter_id=uuid4(),
        accused_id=uuid4(),
        reason="Suspicious behaviour",
    )
    assert complaint.status == ComplaintStatus.SUBMITTED

    with pytest.raises(InvalidStateTransitionError):
        complaint.resolve(ComplaintDecision.REJECT, mod_id)

    complaint.assign(mod_id)
    assert complaint.status == ComplaintStatus.IN_REVIEW
    assert complaint.moderator_id == mod_id

    with pytest.raises(InvalidStateTransitionError):
        complaint.assign(other_mod)

    with pytest.raises(ForbiddenError):
        complaint.resolve(ComplaintDecision.BAN, other_mod)

    complaint.return_to_queue()
    assert complaint.status == ComplaintStatus.SUBMITTED
    assert complaint.moderator_id is None

    complaint.assign(other_mod)
    complaint.resolve(ComplaintDecision.BAN, other_mod)
    assert complaint.status == ComplaintStatus.RESOLVED
    assert complaint.decision == ComplaintDecision.BAN
    assert complaint.resolved_at is not None

    with pytest.raises(InvalidStateTransitionError):
        complaint.return_to_queue()


def test_audit_log_is_immutable() -> None:
    log = AuditLog(id=uuid4(), actor_id=uuid4(), action="CANCEL_MATCH", target_id=uuid4(), reason="Bug")
    with pytest.raises(AttributeError):
        log.action = "OTHER"  # type: ignore[misc]


def test_domain_layer_has_no_framework_or_db_imports() -> None:
    forbidden = {"sqlalchemy", "fastapi", "redis", "pydantic", "asyncpg", "alembic"}
    domain_dir = Path(__file__).resolve().parents[2] / "app" / "domain"

    for py_file in domain_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden, f"{py_file}: {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden, f"{py_file}: {node.module}"
