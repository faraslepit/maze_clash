from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import Settings, get_settings
from app.domain.enums import DifficultyLevel

DEFAULT_SIZES_BY_LEVEL: dict[DifficultyLevel, tuple[int, int]] = {
    DifficultyLevel.EASY: (12, 12),
    DifficultyLevel.MEDIUM: (16, 16),
    DifficultyLevel.HARD: (20, 20),
}


def _default_sizes_by_level() -> dict[DifficultyLevel, tuple[int, int]]:
    return dict(DEFAULT_SIZES_BY_LEVEL)


class MatchConfig(BaseModel):
    """Immutable match configuration shared across the game engine."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    turn_timeout_sec: float = Field(default=15.0, gt=0)
    reconnect_timeout_sec: float = Field(default=30.0, gt=0)
    sizes_by_level: dict[DifficultyLevel, tuple[int, int]] = Field(
        default_factory=_default_sizes_by_level,
    )
    vision_radius: int = Field(default=2, ge=1)
    loop_factor: float = Field(default=0.10, ge=0.0, le=1.0)
    max_consecutive_skips: int = Field(default=10, ge=1)

    @field_validator("sizes_by_level")
    @classmethod
    def _validate_sizes_by_level(
        cls,
        value: dict[DifficultyLevel, tuple[int, int]],
    ) -> dict[DifficultyLevel, tuple[int, int]]:
        missing = [lvl for lvl in DifficultyLevel if lvl not in value]
        if missing:
            missing_names = ", ".join(lvl.value for lvl in missing)
            raise ValueError(f"sizes_by_level is missing difficulty levels: {missing_names}")

        for level, (width, height) in value.items():
            if width <= 0 or height <= 0:
                raise ValueError(
                    f"Maze dimensions for {level.value} must be positive, got ({width}, {height})"
                )
        return value

    def size_for(self, level: DifficultyLevel) -> tuple[int, int]:
        """Return (width, height) in cells for the given difficulty level."""
        return self.sizes_by_level[level]

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> "MatchConfig":
        """Build MatchConfig from application Settings (environment variables)."""
        cfg = settings or get_settings()
        return cls(
            turn_timeout_sec=cfg.match_turn_timeout_sec,
            reconnect_timeout_sec=cfg.match_reconnect_timeout_sec,
            sizes_by_level={
                DifficultyLevel.EASY: (cfg.match_easy_size, cfg.match_easy_size),
                DifficultyLevel.MEDIUM: (cfg.match_medium_size, cfg.match_medium_size),
                DifficultyLevel.HARD: (cfg.match_hard_size, cfg.match_hard_size),
            },
            vision_radius=cfg.match_vision_radius,
            loop_factor=cfg.match_loop_factor,
            max_consecutive_skips=cfg.match_max_consecutive_skips,
        )

    @classmethod
    def with_fast_timers(
        cls,
        turn_timeout_sec: float = 0.05,
        reconnect_timeout_sec: float = 0.1,
    ) -> "MatchConfig":
        """Return a MatchConfig with accelerated timers for unit and integration tests."""
        return cls(
            turn_timeout_sec=turn_timeout_sec,
            reconnect_timeout_sec=reconnect_timeout_sec,
        )
