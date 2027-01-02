"""Application configuration loaded from MARKETLAB_* environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for Financial Market Lab.

    Values are read from ``MARKETLAB_*`` environment variables and an optional
    ``.env`` file in the working directory. The OpenCode Go key also accepts
    the standard unprefixed ``OPENCODE_API_KEY`` variable. Secrets are never
    hardcoded here.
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
    opencode_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("OPENCODE_API_KEY", "MARKETLAB_OPENCODE_API_KEY"),
    )
    opencode_model: str = "deepseek-v4.1-flash"
    opencode_base_url: str = "https://opencode.ai/inference/go/openai/v1"
    opencode_session: str = "financial-academy-mentor"


@lru_cache
def get_settings() -> Settings:
    """Return a process-wide cached ``Settings`` instance."""

    return Settings()
