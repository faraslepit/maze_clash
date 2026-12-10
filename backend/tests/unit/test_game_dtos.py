import ast
import inspect
import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.domain.enums import DifficultyLevel, Direction, MatchOutcome, MatchStatus
from app.modules.game_engine import dto as game_dto_module
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.dto import (
    CellDTO,
    MatchStateDTO,
    MoveCommandDTO,
    PlayerOutcome,
    Position,
    TurnResult,
    to_player_outcome,
)
from app.modules.game_engine.ports import IMatchLifecycleHandler, IMatchNotifier

FORBIDDEN_DTO_FIELDS = {"seed", "walls", "maze", "grid", "exit_position"}


def test_match_config_defaults_and_sizes() -> None:
    cfg = MatchConfig()
    assert cfg.turn_timeout_sec == 15
    assert cfg.reconnect_timeout_sec == 30
    assert cfg.vision_radius == 2
    assert cfg.loop_factor == pytest.approx(0.10)
    assert cfg.max_consecutive_skips == 10
    assert cfg.sizes_by_level == {
        DifficultyLevel.EASY: (14, 14),
        DifficultyLevel.MEDIUM: (19, 19),
        DifficultyLevel.HARD: (24, 24),
    }
    assert cfg.size_for(DifficultyLevel.EASY) == (14, 14)
    assert cfg.size_for(DifficultyLevel.MEDIUM) == (19, 19)
    assert cfg.size_for(DifficultyLevel.HARD) == (24, 24)


def test_match_config_from_settings_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-for-config")
    monkeypatch.setenv("MATCH_TURN_TIMEOUT_SEC", "20")
    monkeypatch.setenv("MATCH_RECONNECT_TIMEOUT_SEC", "45")
    monkeypatch.setenv("MATCH_VISION_RADIUS", "3")
    monkeypatch.setenv("MATCH_LOOP_FACTOR", "0.25")
    monkeypatch.setenv("MATCH_MAX_CONSECUTIVE_SKIPS", "5")
    monkeypatch.setenv("MATCH_EASY_SIZE", "10")
    monkeypatch.setenv("MATCH_MEDIUM_SIZE", "14")
    monkeypatch.setenv("MATCH_HARD_SIZE", "18")

    settings = Settings(_env_file=None)
    cfg = MatchConfig.from_settings(settings)

    assert cfg.turn_timeout_sec == 20
    assert cfg.reconnect_timeout_sec == 45
    assert cfg.vision_radius == 3
    assert cfg.loop_factor == pytest.approx(0.25)
    assert cfg.max_consecutive_skips == 5
    assert cfg.size_for(DifficultyLevel.EASY) == (10, 10)
    assert cfg.size_for(DifficultyLevel.MEDIUM) == (14, 14)
    assert cfg.size_for(DifficultyLevel.HARD) == (18, 18)


def test_match_config_rejects_invalid_values() -> None:
    with pytest.raises(ValidationError):
        MatchConfig(turn_timeout_sec=0)
    with pytest.raises(ValidationError):
        MatchConfig(reconnect_timeout_sec=-5)
    with pytest.raises(ValidationError):
        MatchConfig(vision_radius=0)
    with pytest.raises(ValidationError):
        MatchConfig(loop_factor=-0.01)
    with pytest.raises(ValidationError):
        MatchConfig(loop_factor=1.01)
    with pytest.raises(ValidationError):
        MatchConfig(max_consecutive_skips=0)
    with pytest.raises(ValidationError):
        MatchConfig(
            sizes_by_level={
                DifficultyLevel.EASY: (0, 12),
                DifficultyLevel.MEDIUM: (16, 16),
                DifficultyLevel.HARD: (20, 20),
            }
        )
    with pytest.raises(ValidationError):
        MatchConfig(
            sizes_by_level={
                DifficultyLevel.EASY: (12, 12),
                DifficultyLevel.MEDIUM: (16, 16),
            }
        )


def test_match_config_is_immutable(fast_match_config: MatchConfig) -> None:
    cfg = MatchConfig()
    with pytest.raises(ValidationError):
        cfg.turn_timeout_sec = 99  # type: ignore[misc]
    with pytest.raises(ValidationError):
        cfg.vision_radius = 4  # type: ignore[misc]

    assert 0 < fast_match_config.turn_timeout_sec < cfg.turn_timeout_sec
    assert 0 < fast_match_config.reconnect_timeout_sec < cfg.reconnect_timeout_sec


@pytest.mark.parametrize("direction", list(Direction))
def test_move_command_dto_accepts_all_valid_directions(direction: Direction) -> None:
    cmd = MoveCommandDTO(direction=direction)
    assert cmd.direction == direction


@pytest.mark.parametrize(
    "payload",
    [
        {"direction": "SKIP"},
        {"direction": "up"},
        {"direction": ""},
        {"direction": None},
        {},
        {"direction": "UP", "extra": "field"},
    ],
)
def test_move_command_dto_rejects_invalid_and_extra(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        MoveCommandDTO.model_validate(payload)


def test_match_state_dto_serialization_and_utc_datetime() -> None:
    cell = CellDTO(
        x=1,
        y=2,
        wall_up=True,
        wall_down=False,
        wall_left=False,
        wall_right=True,
        is_exit=False,
    )
    offset_tz = timezone(timedelta(hours=3))
    deadline_non_utc = datetime(2026, 12, 2, 15, 0, 0, tzinfo=offset_tz)

    state = MatchStateDTO(
        match_id=uuid4(),
        position=Position(x=1, y=2),
        opponent_pos=None,
        visible_cells=[cell],
        discovered_cells=None,
        maze_width=12,
        maze_height=12,
        vision_radius=2,
        turn_number=1,
        turn_deadline_utc=deadline_non_utc,
        waiting_for_opponent=False,
        status=MatchStatus.RUNNING,
    )

    assert state.opponent_pos is None
    assert state.turn_deadline_utc.tzinfo == UTC
    assert state.turn_deadline_utc.hour == 12

    dumped = state.model_dump()
    dumped_json = state.model_dump_json()
    schema = MatchStateDTO.model_json_schema()

    assert "position" in dumped
    assert "opponent_pos" in dumped

    for forbidden_key in FORBIDDEN_DTO_FIELDS:
        assert forbidden_key not in dumped
        assert forbidden_key not in json.loads(dumped_json)
        assert forbidden_key not in schema.get("properties", {})

    with pytest.raises(ValidationError):
        MatchStateDTO(
            match_id=uuid4(),
            position=Position(x=0, y=0),
            visible_cells=[],
            maze_width=12,
            maze_height=12,
            vision_radius=2,
            turn_number=0,
            turn_deadline_utc=datetime(2026, 12, 2, 12, 0, 0),
            status=MatchStatus.RUNNING,
        )


def test_reflective_all_game_dtos_exclude_forbidden_fields() -> None:
    dto_classes = [
        obj
        for _, obj in inspect.getmembers(game_dto_module, inspect.isclass)
        if issubclass(obj, BaseModel) and obj.__module__ == game_dto_module.__name__
    ]
    assert TurnResult in dto_classes
    assert len(dto_classes) >= 5

    for dto_cls in dto_classes:
        field_names = set(dto_cls.model_fields.keys())
        schema_props = set(dto_cls.model_json_schema().get("properties", {}).keys())
        assert field_names.isdisjoint(FORBIDDEN_DTO_FIELDS), (
            f"{dto_cls.__name__} exposes forbidden fields: {field_names & FORBIDDEN_DTO_FIELDS}"
        )
        assert schema_props.isdisjoint(FORBIDDEN_DTO_FIELDS), (
            f"{dto_cls.__name__} schema exposes forbidden fields: "
            f"{schema_props & FORBIDDEN_DTO_FIELDS}"
        )


def test_game_engine_has_no_framework_or_db_imports() -> None:
    forbidden = {"fastapi", "sqlalchemy", "redis"}
    engine_dir = Path(__file__).resolve().parents[2] / "app" / "modules" / "game_engine"
    py_files = list(engine_dir.glob("*.py"))
    assert py_files

    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden, f"{py_file}: {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden, f"{py_file}: {node.module}"


class _FakeMatchNotifier:
    def __init__(self) -> None:
        self.events: list[str] = []

    async def send_match_started(self, user_id, state: MatchStateDTO) -> None:
        self.events.append("match.started")

    async def send_turn_accepted(self, user_id, match_id) -> None:
        self.events.append("turn.accepted")

    async def send_turn_state(self, user_id, state: MatchStateDTO) -> None:
        self.events.append("turn.state")

    async def send_player_disconnected(
        self,
        user_id,
        match_id,
        reconnect_deadline_utc: datetime,
    ) -> None:
        self.events.append("player.disconnected")

    async def send_player_reconnected(self, user_id, state: MatchStateDTO) -> None:
        self.events.append("player.reconnected")

    async def send_match_finished(
        self,
        user_id,
        match_id,
        outcome: PlayerOutcome,
        points_delta: int,
    ) -> None:
        self.events.append("match.finished")

    async def send_error(self, user_id, code: str, message: str) -> None:
        self.events.append("error")


class _FakeLifecycleHandler:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def on_match_started(
        self,
        match_id,
        player1_id,
        player2_id,
        level: DifficultyLevel,
        seed: int,
    ) -> None:
        self.calls.append("started")

    async def on_match_status_changed(self, match_id, status: MatchStatus) -> None:
        self.calls.append(f"status:{status.value}")

    async def on_match_finished(
        self,
        match_id,
        outcome: MatchOutcome,
        winner_id,
    ) -> dict:
        self.calls.append(f"finished:{outcome.value}")
        return {}


async def test_ports_protocols_with_fake_implementations() -> None:
    notifier = _FakeMatchNotifier()
    lifecycle = _FakeLifecycleHandler()

    assert isinstance(notifier, IMatchNotifier)
    assert isinstance(lifecycle, IMatchLifecycleHandler)

    uid = uuid4()
    mid = uuid4()
    state = MatchStateDTO(
        match_id=mid,
        position=Position(x=0, y=0),
        visible_cells=[],
        maze_width=12,
        maze_height=12,
        vision_radius=2,
        turn_number=0,
        turn_deadline_utc=datetime.now(UTC),
        status=MatchStatus.RUNNING,
    )

    await notifier.send_match_started(uid, state)
    await notifier.send_turn_accepted(uid, mid)
    await notifier.send_turn_state(uid, state)
    await notifier.send_player_disconnected(uid, mid, datetime.now(UTC))
    await notifier.send_player_reconnected(uid, state)
    await notifier.send_match_finished(uid, mid, PlayerOutcome.WIN, 3)
    await notifier.send_error(uid, "INVALID_DIRECTION", "Bad direction")

    await lifecycle.on_match_started(mid, uid, uuid4(), DifficultyLevel.EASY, 123)
    await lifecycle.on_match_status_changed(mid, MatchStatus.PAUSED)
    await lifecycle.on_match_finished(mid, MatchOutcome.WIN, uid)

    assert notifier.events == [
        "match.started",
        "turn.accepted",
        "turn.state",
        "player.disconnected",
        "player.reconnected",
        "match.finished",
        "error",
    ]
    assert lifecycle.calls == ["started", "status:PAUSED", "finished:WIN"]


def test_to_player_outcome_for_all_outcomes_and_both_players() -> None:
    p1 = uuid4()
    p2 = uuid4()

    assert to_player_outcome(MatchOutcome.WIN, p1, p1) == PlayerOutcome.WIN
    assert to_player_outcome(MatchOutcome.WIN, p2, p1) == PlayerOutcome.LOSS

    assert to_player_outcome(MatchOutcome.TECH_WIN, p2, p2) == PlayerOutcome.TECH_WIN
    assert to_player_outcome(MatchOutcome.TECH_WIN, p1, p2) == PlayerOutcome.TECH_LOSS

    assert to_player_outcome(MatchOutcome.DRAW, p1, None) == PlayerOutcome.DRAW
    assert to_player_outcome(MatchOutcome.DRAW, p2, None) == PlayerOutcome.DRAW

    assert to_player_outcome(MatchOutcome.ABORTED, p1, None) == PlayerOutcome.ABORTED
    assert to_player_outcome(MatchOutcome.ABORTED, p2, None) == PlayerOutcome.ABORTED

    with pytest.raises(ValueError):
        to_player_outcome(MatchOutcome.WIN, p1, None)
    with pytest.raises(ValueError):
        to_player_outcome(MatchOutcome.TECH_WIN, p1, None)


def test_ws_manager_fast_match_state_serializer_matches_pydantic() -> None:
    from app.gateway.ws_manager import _serialize_match_state

    cell_a = CellDTO(
        x=0,
        y=0,
        wall_up=True,
        wall_down=False,
        wall_left=True,
        wall_right=False,
        is_exit=False,
    )
    cell_b = CellDTO(
        x=1,
        y=1,
        wall_up=False,
        wall_down=True,
        wall_left=False,
        wall_right=True,
        is_exit=True,
    )

    samples = [
        MatchStateDTO(
            match_id=uuid4(),
            position=Position(x=0, y=0),
            opponent_pos=None,
            visible_cells=[cell_a],
            discovered_cells=None,
            maze_width=14,
            maze_height=14,
            vision_radius=2,
            turn_number=1,
            turn_deadline_utc=datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC),
            waiting_for_opponent=False,
            status=MatchStatus.RUNNING,
        ),
        MatchStateDTO(
            match_id=uuid4(),
            position=Position(x=1, y=1),
            opponent_pos=Position(x=2, y=3),
            visible_cells=[cell_a, cell_b],
            discovered_cells=[cell_a],
            maze_width=24,
            maze_height=24,
            vision_radius=2,
            turn_number=7,
            turn_deadline_utc=datetime(
                2026, 6, 15, 8, 30, 45, 654321, tzinfo=timezone(timedelta(hours=3))
            ),
            waiting_for_opponent=True,
            status=MatchStatus.PAUSED,
        ),
    ]

    for dto in samples:
        assert _serialize_match_state(dto) == dto.model_dump(mode="json")
