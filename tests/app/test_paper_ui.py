"""Tests for the Paper Trading page, view-model frames and container wiring."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from marketlab import config
from marketlab.app.container import AppServices, build_services
from marketlab.app.viewmodels import orders_frame, trades_frame
from marketlab.domain.execution import Order, OrderSide, OrderStatus, OrderType, Trade
from marketlab.domain.market_data import DelayStatus, Quote
from marketlab.domain.money import Money
from marketlab.paper import PaperPosition, PaperSnapshot
from marketlab.providers.yahoo import YFinanceClient
from marketlab.storage.db import init_db, make_engine, make_session_factory
from marketlab.storage.repositories import (
    MentorRepository,
    PaperAccount,
    PaperRepository,
)

PAGE = (
    Path(__file__).resolve().parents[2]
    / "src/marketlab/app/pages/4_Paper_Trading.py"
)
_TS = datetime(2024, 1, 2, 13, tzinfo=UTC)


def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise(*args: object, **kwargs: object) -> None:
        raise AssertionError("unexpected network call during render")

    monkeypatch.setattr(httpx.Client, "send", _raise)
    monkeypatch.setattr(YFinanceClient, "history", _raise)
    monkeypatch.setattr(YFinanceClient, "fast_info_last_price", _raise)
    monkeypatch.setattr(YFinanceClient, "search", _raise)


def _configure_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    import streamlit as st

    url = f"sqlite:///{tmp_path / 'ui.db'}"
    monkeypatch.setenv("MARKETLAB_DATABASE_URL", url)
    config.get_settings.cache_clear()
    st.cache_resource.clear()
    return url


def _seed_account(url: str) -> PaperAccount:
    engine = make_engine(url)
    init_db(engine)
    repository = PaperRepository(make_session_factory(engine))
    return repository.create_account(
        "Conta Teste", "B3:PETR4", "BRL", Money(Decimal("1000"), "BRL")
    )


def _snapshot(account_id: str) -> PaperSnapshot:
    quote = Quote(
        instrument_id="B3:PETR4",
        price=Decimal("12.5"),
        timestamp=_TS,
        provider_id="yahoo",
        delay_status=DelayStatus.END_OF_DAY,
    )
    filled = Order(
        order_id="o1",
        instrument_id="B3:PETR4",
        side=OrderSide.BUY,
        quantity=Decimal("10"),
        order_type=OrderType.MARKET,
        created_at=_TS,
        status=OrderStatus.FILLED,
        filled_quantity=Decimal("10"),
        avg_fill_price=Decimal("10"),
        reason="manual",
    )
    trade = Trade(
        instrument_id="B3:PETR4",
        side=OrderSide.BUY,
        entry_time=_TS,
        exit_time=_TS,
        entry_price=Decimal("10"),
        exit_price=Decimal("10"),
        quantity=Decimal("10"),
        gross_pnl=Money(Decimal("0"), "BRL"),
        costs=Money(Decimal("0"), "BRL"),
        pnl=Money(Decimal("0"), "BRL"),
        entry_reason="manual",
        exit_reason="manual",
    )
    return PaperSnapshot(
        account_id=account_id,
        base_currency="BRL",
        initial_cash=Money(Decimal("1000"), "BRL"),
        cash=Money(Decimal("875"), "BRL"),
        positions=[
            PaperPosition(
                instrument_id="B3:PETR4",
                quantity=Decimal("10"),
                avg_price=Decimal("10"),
                market_price=Decimal("12.5"),
                market_value=Money(Decimal("125"), "BRL"),
                unrealized_pnl=Money(Decimal("25"), "BRL"),
            )
        ],
        orders=[filled],
        trades=[trade],
        equity=Money(Decimal("1000"), "BRL"),
        realized_pnl=Money(Decimal("0"), "BRL"),
        unrealized_pnl=Money(Decimal("25"), "BRL"),
        quote=quote,
    )


# Brief test (verbatim semantics; timezone.utc -> UTC for ruff UP017)
def test_orders_frame_columns():
    o = Order(
        order_id="1",
        instrument_id="X",
        side=OrderSide.BUY,
        quantity=Decimal("1"),
        order_type=OrderType.MARKET,
        created_at=datetime(2024, 1, 2, tzinfo=UTC),
        status=OrderStatus.REJECTED,
        reason="insufficient_cash",
    )
    df = orders_frame([o])
    assert list(df.columns)[:6] == [
        "status",
        "side",
        "type",
        "quantity",
        "filled_quantity",
        "avg_fill_price",
    ]
    assert df["reason"].iloc[0] == "insufficient_cash"


def test_orders_frame_empty_has_columns():
    df = orders_frame([])
    assert list(df.columns) == [
        "status",
        "side",
        "type",
        "quantity",
        "filled_quantity",
        "avg_fill_price",
        "limit_price",
        "reason",
        "created_at",
        "client_tag",
    ]
    assert len(df) == 0


def test_trades_frame_columns_and_values():
    trade = Trade(
        instrument_id="B3:PETR4",
        side=OrderSide.BUY,
        entry_time=_TS,
        exit_time=_TS,
        entry_price=Decimal("12"),
        exit_price=Decimal("16"),
        quantity=Decimal("10"),
        gross_pnl=Money(Decimal("40"), "BRL"),
        costs=Money(Decimal("1"), "BRL"),
        pnl=Money(Decimal("39"), "BRL"),
        entry_reason="sma_cross_up",
        exit_reason="sma_cross_down",
    )
    df = trades_frame([trade])
    assert list(df.columns) == [
        "instrument_id",
        "side",
        "entry_time",
        "exit_time",
        "entry_price",
        "exit_price",
        "quantity",
        "gross_pnl",
        "costs",
        "pnl",
        "entry_reason",
        "exit_reason",
    ]
    assert len(df) == 1
    row = df.iloc[0]
    assert row["instrument_id"] == "B3:PETR4"
    assert row["side"] == "buy"
    assert row["entry_time"] == _TS.isoformat()
    assert row["exit_time"] == _TS.isoformat()
    assert row["entry_price"] == "12"
    assert row["exit_price"] == "16"
    assert row["quantity"] == "10"
    assert row["gross_pnl"] == "40.00 BRL"
    assert row["costs"] == "1.00 BRL"
    assert row["pnl"] == "39.00 BRL"
    assert row["entry_reason"] == "sma_cross_up"
    assert row["exit_reason"] == "sma_cross_down"


def test_trades_frame_empty_has_columns():
    df = trades_frame([])
    assert list(df.columns) == [
        "instrument_id",
        "side",
        "entry_time",
        "exit_time",
        "entry_price",
        "exit_price",
        "quantity",
        "gross_pnl",
        "costs",
        "pnl",
        "entry_reason",
        "exit_reason",
    ]
    assert len(df) == 0


def test_paper_page_renders_empty_state(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    from marketlab import config

    monkeypatch.setenv("MARKETLAB_DATABASE_URL", f"sqlite:///{tmp_path / 'ui.db'}")
    config.get_settings.cache_clear()
    page = (
        Path(__file__).resolve().parents[2]
        / "src/marketlab/app/pages/4_Paper_Trading.py"
    )
    at = AppTest.from_file(str(page), default_timeout=15).run()
    assert not at.exception
    config.get_settings.cache_clear()


def test_paper_page_empty_state_sections_and_create_form(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    _configure_db(tmp_path, monkeypatch)
    at = AppTest.from_file(str(PAGE), default_timeout=15).run()
    assert not at.exception
    headers = [subheader.value for subheader in at.subheader]
    assert "Contas" in headers
    name = next(w for w in at.text_input if w.key == "pt_account_name")
    instrument = next(w for w in at.text_input if w.key == "pt_new_instrument")
    assert instrument.value == "B3:PETR4"
    assert "NASDAQ:AAPL" in (instrument.help or "")
    assert "CRYPTO:BTCUSDT" in (instrument.help or "")
    cash = next(w for w in at.number_input if w.key == "pt_new_cash")
    assert cash.value == pytest.approx(1000.0)
    currency = next(w for w in at.selectbox if w.key == "pt_new_currency")
    assert currency.options == ["BRL", "USD", "USDT"]
    assert name.label
    labels = [button.label for button in at.button]
    assert "Criar conta" in labels
    assert any(
        "moeda de cotação do instrumento" in str(caption.value)
        for caption in at.caption
    )
    assert any("Nenhuma conta" in info.value for info in at.info)


def test_paper_page_renders_stored_snapshot_without_network(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    url = _configure_db(tmp_path, monkeypatch)
    account = _seed_account(url)
    at = AppTest.from_file(str(PAGE), default_timeout=15)
    at.session_state["last_paper_snapshot"] = _snapshot(account.id)
    at.run()
    assert not at.exception
    assert len(at.error) == 0
    account_select = next(w for w in at.selectbox if w.key == "pt_account")
    assert account_select.options == ["Conta Teste — B3:PETR4 (BRL)"]
    headers = [subheader.value for subheader in at.subheader]
    for expected in (
        "Contas",
        "Cotações e posições",
        "Ordens manuais",
        "Ordens abertas",
        "Estratégia",
        "Mentor",
    ):
        assert expected in headers
    text = " ".join(markdown.value for markdown in at.markdown)
    assert "12.50 BRL" in text
    assert "yahoo" in text
    assert "fim de dia" in text
    # positions + orders + trades tables rendered from the stored snapshot
    assert len(at.dataframe) >= 4
    # the snapshot is display-only; render never persists or creates orders
    engine = make_engine(url)
    repository = PaperRepository(make_session_factory(engine))
    assert repository.list_orders(account.id) == []


def test_paper_page_mentor_review_uses_stored_snapshot_without_network(
    tmp_path, monkeypatch
):
    _no_network(monkeypatch)
    url = _configure_db(tmp_path, monkeypatch)
    account = _seed_account(url)
    at = AppTest.from_file(str(PAGE), default_timeout=15)
    at.session_state["last_paper_snapshot"] = _snapshot(account.id)
    at.run()
    assert not at.exception
    button = next(
        b for b in at.button if b.label == "Revisar minha carteira com o mentor"
    )
    button.click().run()
    assert not at.exception
    assert "last_review_packet" in at.session_state
    packet = at.session_state["last_review_packet"]
    assert packet.subject == "paper_trading"
    assert packet.subject_id == account.id
    assert len(at.dataframe) >= 5
    assert any("página Mentor" in info.value for info in at.info)


def test_paper_page_strategy_invalid_json_shows_error_without_network(
    tmp_path, monkeypatch
):
    _no_network(monkeypatch)
    url = _configure_db(tmp_path, monkeypatch)
    _seed_account(url)
    at = AppTest.from_file(str(PAGE), default_timeout=15).run()
    assert not at.exception
    params = next(w for w in at.text_area if w.key == "pt_strategy_params")
    params.set_value("[]")
    button = next(b for b in at.button if b.label == "Avaliar agora")
    button.click().run()
    assert not at.exception
    assert len(at.error) >= 1
    assert any("objeto JSON" in error.value for error in at.error)


def test_paper_page_cancel_pending_order_updates_repository(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    url = _configure_db(tmp_path, monkeypatch)
    account = _seed_account(url)
    engine = make_engine(url)
    repository = PaperRepository(make_session_factory(engine))
    pending = Order(
        order_id="pending-1",
        instrument_id="B3:PETR4",
        side=OrderSide.BUY,
        quantity=Decimal("1"),
        limit_price=Decimal("9"),
        order_type=OrderType.LIMIT,
        created_at=_TS,
        status=OrderStatus.PENDING,
        reason="manual",
    )
    repository.add_order(account.id, pending, None, source="manual")
    at = AppTest.from_file(str(PAGE), default_timeout=15).run()
    assert not at.exception
    cancel = next(b for b in at.button if b.key == "pt_cancel_pending-1")
    cancel.click().run()
    assert not at.exception
    orders = repository.list_orders(account.id)
    assert orders[0].order_id == "pending-1"
    assert orders[0].status is OrderStatus.CANCELLED


def test_build_services_initializes_db_and_repositories(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'services.db'}"
    monkeypatch.setenv("MARKETLAB_DATABASE_URL", url)
    config.get_settings.cache_clear()
    try:
        services = build_services()
        assert isinstance(services, AppServices)
        assert isinstance(services.paper_repository, PaperRepository)
        assert isinstance(services.mentor_repository, MentorRepository)
        assert services.session_factory is not None
        account = services.paper_repository.create_account(
            "Conta", "B3:PETR4", "BRL", Money(Decimal("1000"), "BRL")
        )
        assert services.paper_repository.list_accounts() == [account]
    finally:
        config.get_settings.cache_clear()
