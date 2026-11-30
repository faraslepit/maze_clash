from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://maze:maze@localhost:5432/maze_clash"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret_key: str = Field(..., min_length=1)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440

    admin_username: str = "admin"
    admin_password: str = "ChangeMeAdmin123!"

    match_turn_timeout_sec: int = 15
    match_reconnect_timeout_sec: int = 30
    match_vision_radius: int = 2
    match_loop_factor: float = 0.10
    match_max_consecutive_skips: int = 10


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
