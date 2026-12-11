from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    app_version: str = "dev"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://maze:maze@localhost:5432/maze_clash"
    redis_url: str = "redis://localhost:6379/0"
    redis_key_prefix: str = "maze_clash"
    redis_queue_index_ttl_sec: int = Field(default=3600, gt=0)
    redis_leaderboard_ttl_sec: int = Field(default=60, gt=0)
    redis_test_db: int = Field(default=1, ge=0)

    jwt_secret_key: str = Field(..., min_length=1)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440

    admin_username: str | None = None
    admin_password: str | None = None

    match_turn_timeout_sec: float = 15.0
    match_reconnect_timeout_sec: float = 30.0
    match_vision_radius: int = 2
    match_loop_factor: float = 0.10
    match_max_consecutive_skips: int = 10
    match_easy_size: int = 14
    match_medium_size: int = 19
    match_hard_size: int = 24

    ws_heartbeat_interval_sec: float = Field(default=2.0, gt=0)
    ws_heartbeat_timeout_sec: float = Field(default=2.0, gt=0)
    ws_send_timeout_sec: float = Field(default=2.0, gt=0)
    ws_max_message_bytes: int = Field(default=1024, gt=0)
    ws_rate_limit_max_messages: int = Field(default=20, gt=0)
    ws_rate_limit_window_sec: float = Field(default=1.0, gt=0)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
