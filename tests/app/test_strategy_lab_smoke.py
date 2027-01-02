"""Smoke tests for the Strategy Lab Streamlit page."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from marketlab.backtest.costs import CostModel
from marketlab.backtest.models import BacktestConfig, BacktestResult
from marketlab.backtest.report import BacktestReport, build_backtest_report
from marketlab.domain.execution import (
    CostBreakdown,
    EquityPoint,
    Fill,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    Trade,
)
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
from marketlab.domain.risk import RiskConfig, SizingRule
from marketlab.domain.sessions import get_calendar
from marketlab.mentor.diagnostics import review_backtest
from marketlab.ports.market_data import (
    DataUnavailableError,
    MacroSeries,
    MacroSeriesPoint,
)
from marketlab.providers.bcb import BcbSgsProvider
from marketlab.providers.router import ProviderRouter
from marketlab.providers.yahoo import YFinanceClient

PAGES = Path(__file__).resolve().parents[2] / "src/marketlab/app/pages"


def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise(*args: object, **kwargs: object) -> None:
        raise AssertionError("unexpected network call during render")

    monkeypatch.setattr(httpx.Client, "send", _raise)
    monkeypatch.setattr(YFinanceClient, "history", _raise)
    monkeypatch.setattr(YFinanceClient, "fast_info_last_price", _raise)
    monkeypatch.setattr(YFinanceClient, "search", _raise)


def _button(at: AppTest, label: str):
    return next(button for button in at.button if button.label == label)


def _stored_report() -> tuple[BacktestReport, pd.Series]:
    """Deterministic report stub mirroring tests/backtest/test_report.py."""
    ts = [datetime(2024, 1, 2 + i, 13, tzinfo=UTC) for i in range(4)]
    venue = Venue(
        code="B3",
        name="B3",
        timezone="America/Sao_Paulo",
        calendar_name="BVMF",
    )
    instrument = Instrument(
        id="B3:PETR4",
        symbol="PETR4",
        name="Petrobras PN",
        asset_class=AssetClass.STOCK,
        venue=venue,
        quote_currency="BRL",
    )
    curve = [
        EquityPoint(
            timestamp=t,
            cash=Money(Decimal(str(equity - quantity * 10)), "BRL"),
            position_quantity=Decimal(quantity),
            close=Decimal("10"),
            equity=Money(Decimal(str(equity)), "BRL"),
        )
        for t, equity, quantity in zip(
            ts, [1000, 1010, 1030, 1040], [0, 10, 10, 0], strict=True
        )
    ]
    zero = CostBreakdown(
        commission=Money(Decimal("0"), "BRL"),
        exchange_fees=Money(Decimal("0"), "BRL"),
        slippage_cost=Money(Decimal("0"), "BRL"),
        total=Money(Decimal("0"), "BRL"),
    )
    fills = [
        Fill(
            order_id="1",
            instrument_id="B3:PETR4",
            side=OrderSide.BUY,
            quantity=Decimal("10"),
            price=Decimal("12"),
            timestamp=ts[1],
            costs=zero,
        ),
        Fill(
            order_id="2",
            instrument_id="B3:PETR4",
            side=OrderSide.SELL,
            quantity=Decimal("10"),
            price=Decimal("16"),
            timestamp=ts[3],
            costs=zero,
        ),
    ]
    trade = Trade(
        instrument_id="B3:PETR4",
        side=OrderSide.BUY,
        entry_time=ts[1],
        exit_time=ts[3],
        entry_price=Decimal("12"),
        exit_price=Decimal("16"),
        quantity=Decimal("10"),
        gross_pnl=Money(Decimal("40"), "BRL"),
        costs=Money(Decimal("0"), "BRL"),
        pnl=Money(Decimal("40"), "BRL"),
        entry_reason="sma_cross_up",
        exit_reason="sma_cross_down",
    )
    rejected = Order(
        order_id="3",
        instrument_id="B3:PETR4",
        side=OrderSide.SELL,
        quantity=Decimal("5"),
        order_type=OrderType.MARKET,
        created_at=ts[1],
        status=OrderStatus.REJECTED,
        reason="short_disabled",
    )
    provenance = DataProvenance(
        provider_id="fake",
        fetched_at=ts[0],
        requested_start=ts[0],
        requested_end=ts[-1],
        actual_start=ts[0],
        actual_end=ts[-1],
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )
    result = BacktestResult(
        instrument=instrument,
        strategy_name="sma_cross",
        params={"fast_period": 20},
        bars_count=4,
        initial_cash=Money(Decimal("1000"), "BRL"),
        orders=[rejected],
        fills=fills,
        trades=[trade],
        equity_curve=curve,
        provenance=[provenance],
        cost_model=CostModel(
            model_id="assumption_zero_costs",
            source="placeholder assumption",
            effective_date=date(2024, 1, 1),
        ),
        cost_is_default=True,
    )
    benchmark = pd.Series([100.0, 105.0], index=[ts[0], ts[3]])
    report = build_backtest_report(
        result, benchmark_equity=benchmark, benchmark_name="CDI"
    )
    return report, benchmark


# Brief test (verbatim semantics)
def test_strategy_lab_page_renders_without_error():
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15).run()
    assert not at.exception


def test_strategy_lab_initial_render_does_not_fetch_and_shows_guidance(monkeypatch):
    _no_network(monkeypatch)
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15).run()
    assert not at.exception
    assert "last_backtest_report" not in at.session_state
    labels = [button.label for button in at.button]
    assert "Run backtest" in labels
    assert "Request mentor review" not in labels
    assert "Analyze robustness" not in labels
    assert any("Run backtest" in info.value for info in at.info)
    cdi = next(c for c in at.checkbox if c.label == "Compare with CDI")
    assert cdi.value is True


def test_strategy_lab_initial_form_defaults_and_timeframe(monkeypatch):
    _no_network(monkeypatch)
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15).run()
    assert not at.exception
    instrument = next(w for w in at.text_input if w.key == "sl_instrument")
    assert instrument.value == "B3:PETR4"
    cash = next(w for w in at.number_input if w.key == "sl_initial_cash")
    assert cash.value == pytest.approx(1000.0)
    start = next(w for w in at.date_input if w.key == "sl_start")
    assert start.value == date(2023, 1, 1)
    timeframe = next(w for w in at.selectbox if w.key == "sl_timeframe")
    assert timeframe.options == ["D1 (daily)"]
    assert timeframe.disabled is True
    risk = next(w for w in at.selectbox if w.key == "sl_sizing_rule")
    assert len(risk.options) == 3
    sizing_value = next(w for w in at.number_input if w.key == "sl_sizing_value")
    assert sizing_value.value == pytest.approx(0.95)
    weight = next(w for w in at.number_input if w.key == "sl_max_position_weight")
    assert weight.value == pytest.approx(0.0)
    drawdown = next(w for w in at.number_input if w.key == "sl_max_drawdown")
    assert drawdown.value == pytest.approx(0.0)
    allow_short = next(w for w in at.checkbox if w.key == "sl_allow_short")
    assert allow_short.value is False


def test_strategy_lab_generates_parameter_inputs_for_selected_strategy(monkeypatch):
    _no_network(monkeypatch)
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15).run()
    assert not at.exception
    number_keys = {widget.key for widget in at.number_input}
    checkbox_keys = {widget.key for widget in at.checkbox}
    assert "sl_param_rsi_reversion_period" in number_keys
    assert "sl_param_rsi_reversion_stop_loss_pct" in number_keys
    assert "sl_param_rsi_reversion_allow_short" in checkbox_keys

    strategy_select = next(w for w in at.selectbox if w.key == "sl_strategy")
    sma_label = next(
        option
        for option in strategy_select.options
        if "Moving Average Crossover" in option
    )
    strategy_select.set_value(sma_label).run()
    assert not at.exception
    number_keys = {widget.key for widget in at.number_input}
    for key in (
        "sl_param_sma_cross_fast_period",
        "sl_param_sma_cross_slow_period",
        "sl_param_sma_cross_atr_period",
        "sl_param_sma_cross_atr_stop_multiple",
    ):
        assert key in number_keys


def test_strategy_lab_rerun_renders_stored_report_without_fetch(monkeypatch):
    _no_network(monkeypatch)
    report, benchmark = _stored_report()
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15)
    at.session_state["last_backtest_report"] = report
    at.session_state["last_backtest_benchmark_series"] = benchmark
    at.run()
    assert not at.exception
    headers = [subheader.value for subheader in at.subheader]
    for expected in (
        "Metrics (Métricas)",
        "Equity curve (Curva de patrimônio)",
        "Trades (Operações)",
        "Rejected orders (Ordens rejeitadas)",
        "Cost model (Modelo de custos)",
        "Methodology notes (Notas metodológicas)",
        "Data provenance (Proveniência dos dados)",
    ):
        assert expected in headers
    labels = [button.label for button in at.button]
    assert "Request mentor review" in labels
    assert "Analyze robustness" in labels

    metrics_frame = at.dataframe[0].value
    assert list(metrics_frame.columns) == ["Metric", "Value"]
    metrics_map = dict(
        zip(metrics_frame["Metric"], metrics_frame["Value"], strict=True)
    )
    assert metrics_map["Total return (retorno total)"] == "4.00%"
    assert metrics_map["Trades (operações)"] == "1"
    assert metrics_map["Total costs (custos)"] == "0.00 BRL"
    assert metrics_map["Benchmark (CDI)"] == "5.00%"

    frames = [frame.value for frame in at.dataframe]
    rejected_frames = [frame for frame in frames if "Reason" in frame.columns]
    assert len(rejected_frames) == 1
    assert rejected_frames[0].iloc[0]["Reason"] == "short_disabled"

    trade_frames = [frame for frame in frames if "Net P&L" in frame.columns]
    assert len(trade_frames) == 1
    assert trade_frames[0].iloc[0]["Net P&L"] == "40.00 BRL"

    markdown_text = " ".join(markdown.value for markdown in at.markdown)
    assert "look-ahead" in markdown_text
    assert "sobreviv" in markdown_text.lower()

    cost_frames = [frame for frame in frames if "Field" in frame.columns]
    assert len(cost_frames) == 1
    cost_map = dict(zip(cost_frames[0]["Field"], cost_frames[0]["Value"], strict=True))
    assert cost_map["Model ID"] == "assumption_zero_costs"
    assert cost_map["Source"] == "placeholder assumption"
    assert cost_map["Effective date"] == "2024-01-01"
    assert any(
        "default" in warning.value or "fallback" in warning.value
        for warning in at.warning
    )
    assert len(at.get("plotly_chart")) == 1


def test_strategy_lab_review_button_stores_packet_and_renders_observations(monkeypatch):
    _no_network(monkeypatch)
    report, benchmark = _stored_report()
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15)
    at.session_state["last_backtest_report"] = report
    at.session_state["last_backtest_benchmark_series"] = benchmark
    at.run()
    _button(at, "Request mentor review").click().run()
    assert not at.exception
    packet = at.session_state["last_review_packet"]
    assert packet.subject == "backtest"
    assert packet.observations
    headers = [subheader.value for subheader in at.subheader]
    assert "Pedagogical review (Revisão pedagógica)" in headers
    review_frames = [
        frame.value for frame in at.dataframe if "Kind" in frame.value.columns
    ]
    assert len(review_frames) == 1
    assert set(review_frames[0]["Kind"]) <= {
        "Strength (Força)",
        "Risk (Risco)",
        "Question (Pergunta)",
        "Exercise (Exercício)",
    }
    assert any("Mentor" in info.value for info in at.info)


def test_strategy_lab_unknown_namespace_shows_error_and_no_report(monkeypatch):
    _no_network(monkeypatch)
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15).run()
    next(w for w in at.text_input if w.key == "sl_instrument").set_value("UNKNOWN:FOO")
    _button(at, "Run backtest").click().run()
    assert not at.exception
    assert len(at.error) >= 1
    assert "last_backtest_report" not in at.session_state


def test_strategy_lab_validates_date_range_before_fetching(monkeypatch):
    _no_network(monkeypatch)
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15).run()
    next(w for w in at.date_input if w.key == "sl_start").set_value(date(2024, 2, 1))
    next(w for w in at.date_input if w.key == "sl_end").set_value(date(2024, 1, 1))
    _button(at, "Run backtest").click().run()
    assert not at.exception
    assert any("start date" in error.value.lower() for error in at.error)
    assert "last_backtest_report" not in at.session_state


def _stored_context() -> dict[str, object]:
    calendar = get_calendar("24/7")
    venue = Venue(
        code="BINANCE", name="Binance", timezone="UTC", calendar_name="24/7"
    )
    instrument = Instrument(
        id="CRYPTO:BTCUSDT",
        symbol="BTCUSDT",
        name="Bitcoin",
        asset_class=AssetClass.CRYPTO,
        venue=venue,
        quote_currency="USDT",
    )
    t0 = datetime(2024, 1, 1, tzinfo=UTC)
    bars = []
    for index in range(20):
        price = Decimal("100") + Decimal(index % 5)
        bars.append(
            Bar(
                instrument_id="CRYPTO:BTCUSDT",
                timeframe=Timeframe.D1,
                open_time=t0 + timedelta(days=index),
                open=price,
                high=price + Decimal("1"),
                low=price - Decimal("1"),
                close=price + Decimal(str((index % 3) - 1)),
                volume=Decimal("100"),
            )
        )
    ended = t0 + timedelta(days=19)
    provenance = DataProvenance(
        provider_id="fake",
        fetched_at=t0,
        requested_start=t0,
        requested_end=ended,
        actual_start=t0,
        actual_end=ended,
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )
    series = BarSeries(
        instrument_id="CRYPTO:BTCUSDT",
        timeframe=Timeframe.D1,
        bars=tuple(bars),
        provenance=provenance,
    )
    config = BacktestConfig(
        initial_cash=Money(Decimal("1000"), "USDT"), risk=RiskConfig()
    )
    return {
        "instrument": instrument,
        "bars": series,
        "strategy_name": "sma_cross",
        "params": {
            "fast_period": 2,
            "slow_period": 4,
            "atr_period": 2,
            "atr_stop_multiple": 1.0,
        },
        "calendar": calendar,
        "config": config,
    }


def test_strategy_lab_robustness_button_stores_strategy_packet(monkeypatch):
    _no_network(monkeypatch)
    report, benchmark = _stored_report()
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15)
    at.session_state["last_backtest_report"] = report
    at.session_state["last_backtest_benchmark_series"] = benchmark
    at.session_state["last_backtest_context"] = _stored_context()
    at.run()
    _button(at, "Analyze robustness").click().run()
    assert not at.exception
    packet = at.session_state["last_review_packet"]
    assert packet.subject == "strategy"
    assert packet.subject_id == "sma_cross"
    headers = [subheader.value for subheader in at.subheader]
    assert "Pedagogical review (Revisão pedagógica)" in headers


def _fake_market_fixtures(monkeypatch: pytest.MonkeyPatch) -> None:
    calendar = get_calendar("24/7")
    instrument = Instrument(
        id="CRYPTO:BTCUSDT",
        symbol="BTCUSDT",
        name="Bitcoin",
        asset_class=AssetClass.CRYPTO,
        venue=Venue(
            code="BINANCE", name="Binance", timezone="UTC", calendar_name="24/7"
        ),
        quote_currency="USDT",
    )
    t0 = datetime(2024, 1, 1, tzinfo=UTC)
    bars = tuple(
        Bar(
            instrument_id="CRYPTO:BTCUSDT",
            timeframe=Timeframe.D1,
            open_time=t0 + timedelta(days=index),
            open=Decimal("100") + Decimal(index % 5),
            high=Decimal("101") + Decimal(index % 5),
            low=Decimal("99") + Decimal(index % 5),
            close=Decimal("100") + Decimal(index % 5),
            volume=Decimal("100"),
        )
        for index in range(20)
    )
    ended = t0 + timedelta(days=19)
    provenance = DataProvenance(
        provider_id="fake",
        fetched_at=t0,
        requested_start=t0,
        requested_end=ended,
        actual_start=t0,
        actual_end=ended,
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )
    series = BarSeries(
        instrument_id="CRYPTO:BTCUSDT",
        timeframe=Timeframe.D1,
        bars=bars,
        provenance=provenance,
    )
    monkeypatch.setattr(
        ProviderRouter, "get_instrument", lambda self, instrument_id: instrument
    )
    monkeypatch.setattr(
        ProviderRouter,
        "get_bars",
        lambda self, instrument_id, timeframe, start, end, adjustment=AdjustmentPolicy.RAW: series,
    )
    monkeypatch.setattr(
        ProviderRouter,
        "get_corporate_actions",
        lambda self, instrument_id, start, end: [],
    )
    assert calendar.name == "24/7"


def _fake_cdi_series() -> MacroSeries:
    ts = datetime(2024, 1, 1, tzinfo=UTC)
    points = [
        MacroSeriesPoint(
            date=date(2024, 1, 1) + timedelta(days=index),
            value=Decimal("0.05"),
        )
        for index in range(20)
    ]
    provenance = DataProvenance(
        provider_id="fake",
        fetched_at=ts,
        requested_start=ts,
        requested_end=ts,
        actual_start=ts,
        actual_end=ts,
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )
    return MacroSeries(
        series_id="12", name="CDI diário", points=points, provenance=provenance
    )


def test_strategy_lab_successful_run_stores_report_with_cdi_benchmark(monkeypatch):
    _no_network(monkeypatch)
    _fake_market_fixtures(monkeypatch)
    monkeypatch.setattr(
        BcbSgsProvider,
        "get_series",
        lambda self, series_id, start, end: _fake_cdi_series(),
    )
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15).run()
    next(w for w in at.text_input if w.key == "sl_instrument").set_value(
        "CRYPTO:BTCUSDT"
    )
    _button(at, "Run backtest").click().run()
    assert not at.exception
    report = at.session_state["last_backtest_report"]
    assert report.result.instrument.id == "CRYPTO:BTCUSDT"
    assert report.result.strategy_name == "rsi_reversion"
    assert report.benchmark is not None
    assert report.benchmark.name == "CDI"
    bench = at.session_state["last_backtest_benchmark_series"]
    assert len(bench) == report.result.bars_count
    context = at.session_state["last_backtest_context"]
    assert context["strategy_name"] == "rsi_reversion"
    risk = context["config"].risk
    assert risk.sizing_rule is SizingRule.FIXED_FRACTION
    assert risk.sizing_value == Decimal("0.95")
    assert risk.max_position_weight is None
    assert risk.max_drawdown is None
    assert risk.allow_short is False
    assert "last_review_packet" not in at.session_state
    headers = [subheader.value for subheader in at.subheader]
    assert "Metrics (Métricas)" in headers
    assert "Methodology notes (Notas metodológicas)" in headers


def test_strategy_lab_cdi_failure_warns_and_runs_without_benchmark(monkeypatch):
    _no_network(monkeypatch)
    _fake_market_fixtures(monkeypatch)

    def _fail(self, series_id, start, end):
        raise DataUnavailableError("CDI indisponível")

    monkeypatch.setattr(BcbSgsProvider, "get_series", _fail)
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15).run()
    next(w for w in at.text_input if w.key == "sl_instrument").set_value(
        "CRYPTO:BTCUSDT"
    )
    _button(at, "Run backtest").click().run()
    assert not at.exception
    report = at.session_state["last_backtest_report"]
    assert report.benchmark is None
    assert at.session_state["last_backtest_benchmark_series"] is None
    assert any(
        "CDI benchmark" in warning.value for warning in at.warning
    )


def test_strategy_lab_corporate_actions_unavailable_runs_with_price_return_warning(
    monkeypatch,
):
    _no_network(monkeypatch)
    _fake_market_fixtures(monkeypatch)
    monkeypatch.setattr(
        BcbSgsProvider,
        "get_series",
        lambda self, series_id, start, end: _fake_cdi_series(),
    )

    def _fail(self, instrument_id, start, end):
        raise DataUnavailableError("proventos indisponíveis")

    monkeypatch.setattr(ProviderRouter, "get_corporate_actions", _fail)
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15).run()
    next(w for w in at.text_input if w.key == "sl_instrument").set_value(
        "CRYPTO:BTCUSDT"
    )
    _button(at, "Run backtest").click().run()
    assert not at.exception
    report = at.session_state["last_backtest_report"]
    joined_notes = " ".join(report.methodology_notes)
    assert "price-return only" in joined_notes
    assert "apenas de preço" in joined_notes
    assert any("price-return" in warning.value for warning in at.warning)


def test_strategy_lab_fetches_venue_local_date_window_for_xhkg(monkeypatch):
    _no_network(monkeypatch)
    _fake_market_fixtures(monkeypatch)
    monkeypatch.setattr(
        BcbSgsProvider,
        "get_series",
        lambda self, series_id, start, end: _fake_cdi_series(),
    )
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
    t0 = datetime(2024, 1, 1, 16, 0, tzinfo=UTC)
    bars = tuple(
        Bar(
            instrument_id="XHKG:0700",
            timeframe=Timeframe.D1,
            open_time=t0 + timedelta(days=index),
            open=Decimal("100") + Decimal(index % 5),
            high=Decimal("101") + Decimal(index % 5),
            low=Decimal("99") + Decimal(index % 5),
            close=Decimal("100") + Decimal(index % 5),
            volume=Decimal("100"),
        )
        for index in range(20)
    )
    ended = t0 + timedelta(days=19)
    provenance = DataProvenance(
        provider_id="fake",
        fetched_at=t0,
        requested_start=t0,
        requested_end=ended,
        actual_start=t0,
        actual_end=ended,
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )
    series = BarSeries(
        instrument_id="XHKG:0700",
        timeframe=Timeframe.D1,
        bars=bars,
        provenance=provenance,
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
    monkeypatch.setattr(
        ProviderRouter, "get_corporate_actions", lambda self, instrument_id, start, end: []
    )
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15).run()
    next(w for w in at.text_input if w.key == "sl_instrument").set_value("XHKG:0700")
    next(w for w in at.date_input if w.key == "sl_start").set_value(date(2024, 1, 2))
    next(w for w in at.date_input if w.key == "sl_end").set_value(date(2024, 1, 20))
    _button(at, "Run backtest").click().run()
    assert not at.exception
    assert captured == [
        (
            datetime(2024, 1, 1, 16, 0, tzinfo=UTC),
            datetime(2024, 1, 20, 15, 59, 59, 999999, tzinfo=UTC),
        )
    ]


def test_strategy_lab_failed_run_clears_stale_report_and_packet(monkeypatch):
    _no_network(monkeypatch)
    report, benchmark = _stored_report()
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15)
    at.session_state["last_backtest_report"] = report
    at.session_state["last_backtest_benchmark_series"] = benchmark
    at.session_state["last_backtest_context"] = _stored_context()
    at.session_state["last_review_packet"] = review_backtest(report)
    at.run()
    headers = [subheader.value for subheader in at.subheader]
    assert "Metrics (Métricas)" in headers
    assert "Pedagogical review (Revisão pedagógica)" in headers

    next(w for w in at.date_input if w.key == "sl_start").set_value(date(2024, 2, 1))
    next(w for w in at.date_input if w.key == "sl_end").set_value(date(2024, 1, 1))
    _button(at, "Run backtest").click().run()
    assert not at.exception
    assert len(at.error) >= 1
    for key in (
        "last_backtest_report",
        "last_backtest_benchmark_series",
        "last_backtest_context",
        "last_review_packet",
    ):
        assert key not in at.session_state
    headers = [subheader.value for subheader in at.subheader]
    assert "Metrics (Métricas)" not in headers
    assert "Pedagogical review (Revisão pedagógica)" not in headers
    assert any("Run backtest" in info.value for info in at.info)


def test_strategy_lab_failed_robustness_clears_stale_packet(monkeypatch):
    _no_network(monkeypatch)
    report, benchmark = _stored_report()
    context = _stored_context()
    context["bars"] = context["bars"].model_copy(update={"bars": ()})
    at = AppTest.from_file(str(PAGES / "3_Strategy_Lab.py"), default_timeout=15)
    at.session_state["last_backtest_report"] = report
    at.session_state["last_backtest_benchmark_series"] = benchmark
    at.session_state["last_backtest_context"] = context
    at.session_state["last_review_packet"] = review_backtest(report)
    at.run()
    _button(at, "Analyze robustness").click().run()
    assert not at.exception
    assert len(at.error) >= 1
    assert "last_review_packet" not in at.session_state
    headers = [subheader.value for subheader in at.subheader]
    assert "Pedagogical review (Revisão pedagógica)" not in headers
