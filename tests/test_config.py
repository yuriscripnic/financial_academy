import os
from pathlib import Path

import pytest

from marketlab.config import Settings, get_settings


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch):
    """Clear MARKETLAB_* variables so tests do not depend on developer shell config."""
    for key in list(os.environ):
        if key.startswith("MARKETLAB_"):
            monkeypatch.delenv(key, raising=False)


def test_defaults_and_env_override(monkeypatch):
    s = Settings(_env_file=None)
    assert s.reporting_currency == "BRL" and s.database_url.startswith("sqlite")
    monkeypatch.setenv("MARKETLAB_REPORTING_CURRENCY", "USD")
    assert Settings(_env_file=None).reporting_currency == "USD"


def test_default_values():
    s = Settings(_env_file=None)
    assert s.reporting_currency == "BRL"
    assert s.data_dir == Path("data")
    assert s.database_url == "sqlite:///./marketlab.db"
    assert s.anthropic_api_key is None
    assert s.mentor_model == "claude-sonnet-5-6"


def test_api_key_is_secret(monkeypatch):
    monkeypatch.setenv("MARKETLAB_ANTHROPIC_API_KEY", "test-key")
    s = Settings(_env_file=None)
    assert s.anthropic_api_key is not None
    assert s.anthropic_api_key.get_secret_value() == "test-key"
    assert "test-key" not in repr(s)


def test_empty_env_values_use_defaults(monkeypatch):
    monkeypatch.setenv("MARKETLAB_ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("MARKETLAB_MENTOR_MODEL", "")
    s = Settings(_env_file=None)
    assert s.anthropic_api_key is None
    assert s.mentor_model == "claude-sonnet-5-6"


def test_unknown_env_vars_are_ignored(monkeypatch):
    monkeypatch.setenv("MARKETLAB_UNKNOWN_SETTING", "x")
    assert Settings(_env_file=None).reporting_currency == "BRL"


def test_env_file_is_loaded(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("MARKETLAB_REPORTING_CURRENCY=USD\n")
    monkeypatch.chdir(tmp_path)
    assert Settings().reporting_currency == "USD"


def test_env_file_empty_values_fall_back_to_defaults(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("MARKETLAB_DATA_DIR=\nMARKETLAB_REPORTING_CURRENCY=USD\n")
    monkeypatch.chdir(tmp_path)
    s = Settings()
    assert s.data_dir == Path("data")
    assert s.reporting_currency == "USD"


def test_get_settings_is_cached(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    try:
        first = get_settings()
        monkeypatch.setenv("MARKETLAB_REPORTING_CURRENCY", "EUR")
        assert get_settings() is first
    finally:
        get_settings.cache_clear()
