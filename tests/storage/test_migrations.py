"""Tests for Alembic migrations against the SQLAlchemy metadata."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from marketlab.storage.models import Base

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TABLES = {
    "paper_accounts",
    "paper_orders",
    "strategy_cursors",
    "learning_profiles",
    "journal_entries",
    "mentor_reviews",
    "mentor_chat",
}


def _config(url: str) -> Config:
    cfg = Config(str(_REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_REPO_ROOT / "migrations"))
    cfg.set_main_option("prepend_sys_path", str(_REPO_ROOT / "src"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _table_names(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_metadata_declares_exactly_the_seven_tables():
    assert set(Base.metadata.tables) == _TABLES


def test_alembic_upgrade_creates_all_tables(tmp_path, monkeypatch):
    monkeypatch.delenv("MARKETLAB_DATABASE_URL", raising=False)
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    command.upgrade(_config(url), "head")
    tables = _table_names(url)
    assert _TABLES <= tables
    assert "alembic_version" in tables

    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        for table in _TABLES:
            expected_columns = set(Base.metadata.tables[table].columns.keys())
            actual_columns = {col["name"] for col in inspector.get_columns(table)}
            assert actual_columns == expected_columns, table
        pk_orders = inspector.get_pk_constraint("paper_orders")["constrained_columns"]
        assert pk_orders == ["seq"]
        pk_cursors = set(inspector.get_pk_constraint("strategy_cursors")["constrained_columns"])
        assert pk_cursors == {"account_id", "strategy_name", "instrument_id"}
        fks = inspector.get_foreign_keys("paper_orders")
        assert any(fk["constrained_columns"] == ["account_id"] for fk in fks)
        chat_fks = inspector.get_foreign_keys("mentor_chat")
        assert any(fk["constrained_columns"] == ["review_id"] for fk in chat_fks)
        order_indexes = inspector.get_indexes("paper_orders")
        assert any(
            idx["name"] == "ix_paper_orders_order_id"
            and idx["column_names"] == ["order_id"]
            and idx["unique"]
            for idx in order_indexes
        )
        order_cols = {col["name"]: col for col in inspector.get_columns("paper_orders")}
        assert order_cols["order_id"]["nullable"] is False
    finally:
        engine.dispose()


def test_alembic_downgrade_and_reupgrade(tmp_path, monkeypatch):
    monkeypatch.delenv("MARKETLAB_DATABASE_URL", raising=False)
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    cfg = _config(url)
    command.upgrade(cfg, "head")
    assert _TABLES <= _table_names(url)
    command.downgrade(cfg, "base")
    assert not (_TABLES & _table_names(url))
    command.upgrade(cfg, "head")
    assert _TABLES <= _table_names(url)


def test_env_var_overrides_config_url(tmp_path, monkeypatch):
    env_url = f"sqlite:///{tmp_path / 'env.db'}"
    cfg_url = f"sqlite:///{tmp_path / 'cfg.db'}"
    monkeypatch.setenv("MARKETLAB_DATABASE_URL", env_url)
    command.upgrade(_config(cfg_url), "head")
    monkeypatch.delenv("MARKETLAB_DATABASE_URL", raising=False)
    assert "paper_accounts" in _table_names(env_url)
    assert "paper_accounts" not in _table_names(cfg_url)
