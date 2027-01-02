"""Smoke tests for Streamlit pages and application container wiring."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from marketlab.app.container import AppServices, build_services
from marketlab.case_study.service import CaseStudyRequest, CaseStudyResult
from marketlab.config import Settings
from marketlab.domain.instruments import AssetClass, Instrument, Venue
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    Bar,
    BarSeries,
    DataProvenance,
    DelayStatus,
    Timeframe,
)
from marketlab.domain.money import Money
from marketlab.ports.market_data import UnsupportedInstrumentError
from marketlab.providers.bcb import BcbFxRateProvider, BcbSgsProvider
from marketlab.providers.cached import CachedMarketDataProvider
from marketlab.providers.router import ProviderRouter
from marketlab.providers.yahoo import YFinanceClient

APP_DIR = Path(__file__).resolve().parents[2] / "src/marketlab/app"
PAGES = APP_DIR / "pages"


def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise(*args: object, **kwargs: object) -> None:
        raise AssertionError("unexpected network call during render")

    monkeypatch.setattr(httpx.Client, "send", _raise)
    monkeypatch.setattr(YFinanceClient, "history", _raise)
    monkeypatch.setattr(YFinanceClient, "fast_info_last_price", _raise)
    monkeypatch.setattr(YFinanceClient, "search", _raise)


def _button(at: AppTest, label: str):
    return next(button for button in at.button if button.label == label)


def _text_input(at: AppTest, key: str):
    return next(widget for widget in at.text_input if widget.key == key)


# Brief test (verbatim)
def test_case_study_page_renders_without_error():
    at = AppTest.from_file(str(PAGES / "2_Case_Study.py"), default_timeout=15).run()
    assert not at.exception


def test_explorer_page_renders_without_error_and_no_network(monkeypatch):
    _no_network(monkeypatch)
    at = AppTest.from_file(str(PAGES / "1_Explorer.py"), default_timeout=15).run()
    assert not at.exception
    assert "last_explorer_series" not in at.session_state


def test_case_study_page_initial_render_does_not_fetch(monkeypatch):
    _no_network(monkeypatch)
    at = AppTest.from_file(str(PAGES / "2_Case_Study.py"), default_timeout=15).run()
    assert not at.exception
    assert "last_case_study" not in at.session_state


def test_landing_page_renders_without_error():
    at = AppTest.from_file(str(APP_DIR / "streamlit_app.py"), default_timeout=15).run()
    assert not at.exception


def test_explorer_button_unknown_namespace_shows_error():
    at = AppTest.from_file(str(PAGES / "1_Explorer.py"), default_timeout=15).run()
    _text_input(at, "explorer_instrument").set_value("UNKNOWN:FOO")
    _button(at, "Fetch data").click().run()
    assert not at.exception
    assert len(at.error) >= 1
    assert "last_explorer_series" not in at.session_state


def test_case_study_button_unknown_namespace_shows_error():
    at = AppTest.from_file(str(PAGES / "2_Case_Study.py"), default_timeout=15).run()
    _text_input(at, "case_study_instrument").set_value("UNKNOWN:FOO")
    _button(at, "Run case study").click().run()
    assert not at.exception
    assert len(at.error) >= 1
    assert "last_case_study" not in at.session_state


def test_build_services_wires_router_without_network(tmp_path, monkeypatch):
    def _fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("unexpected network call during build_services")

    monkeypatch.setattr(httpx.Client, "send", _fail)

    services = build_services(Settings(data_dir=tmp_path / "data"))
    assert isinstance(services, AppServices)
    assert services.store.root == tmp_path / "data" / "bars"
    assert not (tmp_path / "data").exists()
    assert isinstance(services.macro, BcbSgsProvider)
    assert isinstance(services.fx, BcbFxRateProvider)
    assert services.education.root == Path("docs")
    assert services.costs.fallback is not None

    assert services.router.provider_id == "router"
    for namespace in ("B3", "NASDAQ", "NYSE", "XETR", "XPAR", "XLON", "XTKS", "XHKG"):
        provider = services.router._provider_for(f"{namespace}:TEST")
        assert isinstance(provider, CachedMarketDataProvider)
        assert provider.provider_id == "yahoo"
    crypto = services.router._provider_for("CRYPTO:BTCUSDT")
    assert isinstance(crypto, CachedMarketDataProvider)
    assert crypto.provider_id == "binance"
    with pytest.raises(UnsupportedInstrumentError):
        services.router._provider_for("BINANCE:BTCUSDT")


def _stored_case_study() -> CaseStudyResult:
    now = datetime(2024, 1, 2, 13, tzinfo=UTC)
    provenance = DataProvenance(
        provider_id="yahoo",
        fetched_at=now,
        requested_start=now,
        requested_end=now,
        actual_start=now,
        actual_end=now,
        timezone="America/Sao_Paulo",
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )
    request = CaseStudyRequest(
        instrument_id="B3:PETR4",
        amount=Money(Decimal("1000"), "BRL"),
        start=date(2024, 1, 2),
        end=date(2024, 1, 3),
        benchmark_series_id=None,
        reporting_currency="BRL",
    )
    venue = Venue(code="B3", name="B3", timezone="America/Sao_Paulo", calendar_name="B3")
    instrument = Instrument(
        id="B3:PETR4",
        symbol="PETR4",
        name="Petrobras PN",
        asset_class=AssetClass.STOCK,
        venue=venue,
        quote_currency="BRL",
        providers=("yahoo",),
    )
    return CaseStudyResult(
        request=request,
        instrument=instrument,
        entry_date=date(2024, 1, 2),
        entry_price=Decimal("10"),
        exit_date=date(2024, 1, 3),
        exit_price=Decimal("10.5"),
        units=Decimal("99.5"),
        dividends=[],
        splits=[],
        cash_dividends=Money(Decimal("0"), "BRL"),
        costs=Money(Decimal("0"), "BRL"),
        final_value_native=Money(Decimal("1044.75"), "BRL"),
        final_value_reporting=Money(Decimal("1044.75"), "BRL"),
        fx_conversions=[],
        total_return=0.04475,
        annualized_return=None,
        max_drawdown=0.0,
        benchmark=None,
        methodology_notes=["nota metodológica de teste"],
        provenance=[provenance],
    )


def test_case_study_rerun_renders_stored_result_without_fetch(monkeypatch):
    _no_network(monkeypatch)
    at = AppTest.from_file(str(PAGES / "2_Case_Study.py"), default_timeout=15)
    at.session_state["last_case_study"] = _stored_case_study()
    at.run()
    assert not at.exception
    text = " ".join(markdown.value for markdown in at.markdown)
    assert "nota metodológica de teste" in text
    headers = [subheader.value for subheader in at.subheader]
    for expected in (
        "Summary (Resumo)",
        "Dividends (Dividendos)",
        "Splits (Desdobramentos)",
        "FX conversions (Conversões de câmbio)",
        "Benchmark comparison (Comparação com benchmark)",
        "Costs (Custos)",
        "Methodology notes (Notas metodológicas)",
        "Data provenance (Proveniência dos dados)",
    ):
        assert expected in headers
    assert len(at.dataframe) == 2
    assert len(at.info) >= 4


def _stored_explorer_series() -> BarSeries:
    now = datetime(2024, 1, 2, 13, tzinfo=UTC)
    provenance = DataProvenance(
        provider_id="yahoo",
        fetched_at=now,
        requested_start=now,
        requested_end=now,
        actual_start=now,
        actual_end=now,
        timezone="America/Sao_Paulo",
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )
    bars = tuple(
        Bar(
            instrument_id="B3:PETR4",
            timeframe=Timeframe.D1,
            open_time=now.replace(day=day),
            open=Decimal("10"),
            high=Decimal("11"),
            low=Decimal("9"),
            close=Decimal("10.5"),
            volume=Decimal("100"),
        )
        for day in (2, 3)
    )
    return BarSeries(
        instrument_id="B3:PETR4",
        timeframe=Timeframe.D1,
        bars=bars,
        provenance=provenance,
    )


def test_explorer_fetches_venue_local_date_window_for_xhkg(monkeypatch):
    _no_network(monkeypatch)
    venue = Venue(
        code="XHKG", name="HKEX", timezone="Asia/Hong_Kong", calendar_name="XHKG"
    )
    instrument = Instrument(
        id="XHKG:0700",
        symbol="0700",
        name="Tencent",
        asset_class=AssetClass.STOCK,
        venue=venue,
        quote_currency="HKD",
    )
    series = _stored_explorer_series().model_copy(
        update={"instrument_id": "XHKG:0700", "bars": ()}
    )
    captured: list[tuple[datetime, datetime]] = []

    def _fake_get_bars(
        self, instrument_id, timeframe, start, end, adjustment=AdjustmentPolicy.RAW
    ):
        captured.append((start, end))
        return series

    monkeypatch.setattr(
        ProviderRouter,
        "get_instrument",
        lambda self, instrument_id: instrument if instrument_id == "XHKG:0700" else None,
    )
    monkeypatch.setattr(ProviderRouter, "get_bars", _fake_get_bars)

    at = AppTest.from_file(str(PAGES / "1_Explorer.py"), default_timeout=15).run()
    _text_input(at, "explorer_instrument").set_value("XHKG:0700")
    next(w for w in at.date_input if w.key == "explorer_start").set_value(date(2024, 1, 2))
    next(w for w in at.date_input if w.key == "explorer_end").set_value(date(2024, 1, 2))
    _button(at, "Fetch data").click().run()
    assert not at.exception
    assert captured == [
        (
            datetime(2024, 1, 1, 16, 0, tzinfo=UTC),
            datetime(2024, 1, 2, 15, 59, 59, 999999, tzinfo=UTC),
        )
    ]


def test_explorer_rerun_renders_stored_series_without_fetch(monkeypatch):
    _no_network(monkeypatch)
    at = AppTest.from_file(str(PAGES / "1_Explorer.py"), default_timeout=15)
    series = _stored_explorer_series()
    at.session_state["last_explorer_series"] = series
    at.run()
    assert not at.exception
    headers = [subheader.value for subheader in at.subheader]
    assert "Data provenance (Proveniência dos dados)" in headers
    assert "Bars (Barras)" in headers
    assert len(at.dataframe) >= 2
    assert at.session_state["last_explorer_series"] is series
