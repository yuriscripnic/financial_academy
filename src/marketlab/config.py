"""Application configuration loaded from MARKETLAB_* environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for Financial Market Lab.

    Values are read from ``MARKETLAB_*`` environment variables and an optional
    ``.env`` file in the working directory. Secrets are never hardcoded here.
    """

    model_config = SettingsConfigDict(
        env_prefix="MARKETLAB_",
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    reporting_currency: str = "BRL"
    data_dir: Path = Path("data")
    database_url: str = "sqlite:///./marketlab.db"
    anthropic_api_key: SecretStr | None = None
    mentor_model: str = "claude-sonnet-5-6"


@lru_cache
def get_settings() -> Settings:
    """Return a process-wide cached ``Settings`` instance."""

    return Settings()
