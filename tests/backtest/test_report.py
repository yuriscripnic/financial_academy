# ruff: noqa: UP017, I001, E741, E702, E401, F401, B905  # brief tests verbatim
from datetime import datetime, timezone, date
from decimal import Decimal
import pandas as pd, pytest
from pydantic import BaseModel, ValidationError
from marketlab.backtest.costs import CostModel, CostRule, CostSchedule
from marketlab.backtest.engine import run_backtest
from marketlab.backtest.models import BacktestConfig, BacktestResult
from marketlab.backtest.report import (
    BenchmarkComparison,
    PerformanceMetrics,
    build_backtest_report,
)
from marketlab.backtest.risk import RiskConfig
from marketlab.domain.execution import (CostBreakdown, EquityPoint, Fill, OrderSide, Trade)
from marketlab.domain.instruments import AssetClass, Instrument, Venue
from marketlab.domain.market_data import AdjustmentPolicy, Bar, BarSeries, DataProvenance, DelayStatus, Timeframe
from marketlab.domain.money import Money
from marketlab.domain.risk import SizingRule
from marketlab.domain.sessions import get_calendar
from marketlab.domain.signals import SignalReason, SignalType, StrategyDecision
from marketlab.strategies.base import Strategy

def _res():
    inst = Instrument(id="B3:X", symbol="X", name="X", asset_class=AssetClass.STOCK, quote_currency="BRL",
                      venue=Venue(code="B3", name="B3", timezone="America/Sao_Paulo", calendar_name="BVMF"))
    ts = [datetime(2024, 1, 2 + i, 13, tzinfo=timezone.utc) for i in range(4)]
    curve = [EquityPoint(timestamp=t, cash=Money(Decimal(str(e - q * 10)), "BRL"), position_quantity=Decimal(q),
                         close=Decimal("10"), equity=Money(Decimal(str(e)), "BRL"))
             for t, e, q in zip(ts, [1000, 1010, 1030, 1040], [0, 10, 10, 0])]
    zero = CostBreakdown(commission=Money(Decimal("0"), "BRL"), exchange_fees=Money(Decimal("0"), "BRL"),
                         slippage_cost=Money(Decimal("0"), "BRL"), total=Money(Decimal("0"), "BRL"))
    fills = [Fill(order_id="1", instrument_id="B3:X", side=OrderSide.BUY, quantity=Decimal("10"), price=Decimal("12"), timestamp=ts[1], costs=zero),
             Fill(order_id="2", instrument_id="B3:X", side=OrderSide.SELL, quantity=Decimal("10"), price=Decimal("16"), timestamp=ts[3], costs=zero)]
    trade = Trade(instrument_id="B3:X", side=OrderSide.BUY, entry_time=ts[1], exit_time=ts[3], entry_price=Decimal("12"),
                  exit_price=Decimal("16"), quantity=Decimal("10"), gross_pnl=Money(Decimal("40"), "BRL"),
                  costs=Money(Decimal("0"), "BRL"), pnl=Money(Decimal("40"), "BRL"), entry_reason="e", exit_reason="x")
    prov = DataProvenance(provider_id="fake", fetched_at=ts[0], requested_start=ts[0], requested_end=ts[-1],
                          actual_start=ts[0], actual_end=ts[-1], delay_status=DelayStatus.END_OF_DAY, adjustment=AdjustmentPolicy.RAW)
    return BacktestResult(instrument=inst, strategy_name="s", params={}, bars_count=4,
                          initial_cash=Money(Decimal("1000"), "BRL"), orders=[], fills=fills, trades=[trade],
                          equity_curve=curve, provenance=[prov],
                          cost_model=CostModel(model_id="m", source="src", effective_date=date(2024, 1, 1)), cost_is_default=True)

def test_metrics_benchmark_and_notes():
    res = _res()
    rep = build_backtest_report(res)
    m = rep.metrics
    assert m.total_return == pytest.approx(0.04) and m.max_drawdown == 0.0 and m.trades == 1
    assert m.win_rate == pytest.approx(1.0) and m.profit_factor is None and m.exposure == pytest.approx(0.5)
    assert m.turnover == pytest.approx(280 / 1020) and rep.buy_and_hold.total_return == pytest.approx(0.0)
    ts = [p.timestamp for p in res.equity_curve]
    rep2 = build_backtest_report(res, benchmark_equity=pd.Series([100.0, 105.0], index=[ts[0], ts[3]]), benchmark_name="CDI")
    assert rep2.benchmark.total_return == pytest.approx(0.05)
    assert rep2.benchmark.final_value == Money(Decimal("1050"), "BRL")
    notes = " ".join(rep.methodology_notes).lower()
    assert (
        "look-ahead" in notes
        and "survivorship" in notes
        and "sobrevivência" in notes
        and "default" in notes
        and "m" in notes
    )


# --- Additional report coverage -------------------------------------------


def test_mixed_trades_win_rate_profit_factor_and_realized_pnl():
    res = _res()
    base = res.trades[0]
    win = base.model_copy(
        update={"pnl": Money(Decimal("60"), "BRL"), "gross_pnl": Money(Decimal("60"), "BRL")}
    )
    loss = base.model_copy(
        update={"pnl": Money(Decimal("-20"), "BRL"), "gross_pnl": Money(Decimal("-20"), "BRL")}
    )
    rep = build_backtest_report(res.model_copy(update={"trades": [win, loss]}))
    assert rep.metrics.trades == 2
    assert rep.metrics.win_rate == pytest.approx(0.5)
    assert rep.metrics.profit_factor == pytest.approx(3.0)
    assert rep.metrics.realized_pnl == Money(Decimal("40"), "BRL")

    all_losses = res.model_copy(
        update={
            "trades": [
                base.model_copy(update={"pnl": Money(Decimal("-10"), "BRL")}),
                base.model_copy(update={"pnl": Money(Decimal("-5"), "BRL")}),
            ]
        }
    )
    rep_loss = build_backtest_report(all_losses)
    assert rep_loss.metrics.win_rate == 0.0
    assert rep_loss.metrics.profit_factor == 0.0
    assert rep_loss.metrics.realized_pnl == Money(Decimal("-15"), "BRL")


INST = Instrument(
    id="B3:X",
    symbol="X",
    name="X",
    asset_class=AssetClass.STOCK,
    quote_currency="BRL",
    venue=Venue(code="B3", name="B3", timezone="America/Sao_Paulo", calendar_name="BVMF"),
)
EXPLICIT_COST = CostModel(
    model_id="explicit_broker",
    commission_fixed=Decimal("1"),
    source="broker-sheet",
    effective_date=date(2024, 1, 1),
)
EXPLICIT_SCHEDULE = CostSchedule(
    rules=[CostRule(venue_code="B3", asset_class=None, model=EXPLICIT_COST)]
)


class _Params(BaseModel):
    enter_at: int = 0
    exit_at: int | None = None


class _Scripted(Strategy):
    name = "scripted"
    params_model = _Params

    def required_indicators(self):
        return ()

    def on_bar(self, ctx):
        i = len(ctx.bars) - 1
        reason = SignalReason(code="script", message="scripted")
        if i == ctx.params.enter_at and ctx.position is None:
            return StrategyDecision(signal_type=SignalType.ENTER_LONG, reason=reason)
        if ctx.params.exit_at is not None and i == ctx.params.exit_at and ctx.position is not None:
            return StrategyDecision(signal_type=SignalType.EXIT, reason=reason)
        return StrategyDecision(signal_type=SignalType.HOLD, reason=reason)


def _bars(rows):
    out = []
    for j, (o, h, l, c) in enumerate(rows):
        t = datetime(2024, 1, 2 + j, 13, tzinfo=timezone.utc)
        out.append(
            Bar(
                instrument_id="B3:X",
                timeframe=Timeframe.D1,
                open_time=t,
                open=Decimal(str(o)),
                high=Decimal(str(h)),
                low=Decimal(str(l)),
                close=Decimal(str(c)),
                volume=Decimal("100"),
            )
        )
    prov = DataProvenance(
        provider_id="fake",
        fetched_at=out[0].open_time,
        requested_start=out[0].open_time,
        requested_end=out[-1].open_time,
        actual_start=out[0].open_time,
        actual_end=out[-1].open_time,
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )
    return BarSeries(instrument_id="B3:X", timeframe=Timeframe.D1, bars=out, provenance=prov)


def test_engine_run_reports_ratios_costs_provenance_and_non_default_notes():
    rows = [(10, 11, 9.5, 11), (12, 13, 9.5, 10), (14, 15, 13.5, 15), (16, 17, 15.5, 17)]
    series = _bars(rows)
    config = BacktestConfig(
        initial_cash=Money(Decimal("1000"), "BRL"),
        risk=RiskConfig(sizing_rule=SizingRule.FIXED_CASH, sizing_value=Decimal("120")),
    )
    res = run_backtest(
        INST,
        series,
        _Scripted(_Params(enter_at=0, exit_at=2)),
        EXPLICIT_SCHEDULE,
        get_calendar("BVMF"),
        config,
    )
    rep = build_backtest_report(res)
    m = rep.metrics
    assert rep.result is res
    assert rep.result.provenance == res.provenance == [series.provenance]
    assert rep.result.cost_model == EXPLICIT_COST
    assert rep.result.cost_is_default is False
    assert m.total_return == pytest.approx(0.038)
    assert m.cagr is not None and m.cagr > 0
    assert m.volatility is not None and m.volatility > 0
    assert m.sharpe is not None
    assert m.sortino is not None
    assert m.max_drawdown == pytest.approx(21 / 1000)
    assert m.trades == 1
    assert m.win_rate == pytest.approx(1.0)
    assert m.profit_factor is None
    assert m.total_costs == Money(Decimal("2"), "BRL")
    assert m.realized_pnl == Money(Decimal("38"), "BRL")
    assert m.exposure == pytest.approx(0.5)
    mean_equity = (1000 + 979 + 1029 + 1038) / 4
    assert m.turnover == pytest.approx((10 * 12 + 10 * 16) / mean_equity)
    assert "default" not in " ".join(rep.methodology_notes).lower()
    notes = " ".join(rep.methodology_notes)
    assert "explicit_broker" in notes and "broker-sheet" in notes and "2024-01-01" in notes
    assert "look-ahead" in notes.lower() and "survivorship" in notes.lower()
    assert "sobrevivência" in notes.lower()
    assert rep.buy_and_hold.name == "Buy and hold (instrument)"
    assert rep.buy_and_hold.total_return == pytest.approx(17 / 11 - 1)


def test_total_costs_uses_cash_costs_not_slippage():
    res = _res()
    costs = CostBreakdown(
        commission=Money(Decimal("1"), "BRL"),
        exchange_fees=Money(Decimal("0.5"), "BRL"),
        slippage_cost=Money(Decimal("2"), "BRL"),
        total=Money(Decimal("3.5"), "BRL"),
    )
    fills = [f.model_copy(update={"costs": costs}) for f in res.fills]
    rep = build_backtest_report(res.model_copy(update={"fills": fills}))
    assert rep.metrics.total_costs == Money(Decimal("3.0"), "BRL")


def test_benchmark_alignment_forward_fill_leading_nan_and_min_points():
    res = _res()
    ts = [p.timestamp for p in res.equity_curve]

    rep = build_backtest_report(
        res,
        benchmark_equity=pd.Series([100.0, 105.0], index=[ts[1], ts[3]]),
    )
    assert rep.benchmark is not None
    assert rep.benchmark.name == "benchmark"
    assert rep.benchmark.total_return == pytest.approx(0.05)
    assert rep.benchmark.final_value == Money(Decimal("1050"), "BRL")

    # Leading NaN values are dropped after forward-filling onto equity timestamps.
    rep_nan = build_backtest_report(
        res,
        benchmark_equity=pd.Series([float("nan"), 100.0, 105.0], index=[ts[0], ts[1], ts[3]]),
        benchmark_name="CDI",
    )
    assert rep_nan.benchmark is not None
    assert rep_nan.benchmark.name == "CDI"
    assert rep_nan.benchmark.total_return == pytest.approx(0.05)
    assert rep_nan.benchmark.final_value == Money(Decimal("1050"), "BRL")

    # Non-UTC aware index is converted to UTC before alignment.
    local_index = pd.DatetimeIndex([ts[1], ts[3]]).tz_convert("America/Sao_Paulo")
    rep_tz = build_backtest_report(
        res,
        benchmark_equity=pd.Series([100.0, 105.0], index=local_index),
    )
    assert rep_tz.benchmark is not None
    assert rep_tz.benchmark.total_return == pytest.approx(0.05)

    # Fewer than two valid aligned points yields no benchmark.
    rep_one = build_backtest_report(
        res,
        benchmark_equity=pd.Series([100.0], index=[ts[3]]),
        benchmark_name="CDI",
    )
    assert rep_one.benchmark is None
    rep_empty = build_backtest_report(
        res,
        benchmark_equity=pd.Series([], dtype=float, index=pd.DatetimeIndex([])),
    )
    assert rep_empty.benchmark is None
    assert build_backtest_report(res).benchmark is None


def test_benchmark_non_positive_first_value_is_documented_zero_return():
    res = _res()
    ts = [p.timestamp for p in res.equity_curve]
    rep = build_backtest_report(
        res,
        benchmark_equity=pd.Series([0.0, 105.0], index=[ts[0], ts[3]]),
        benchmark_name="CDI",
    )
    assert rep.benchmark is not None
    assert rep.benchmark.total_return == 0.0
    assert rep.benchmark.final_value == Money(Decimal("1000"), "BRL")


def test_empty_result_is_handled_defensively():
    res = _res().model_copy(update={"equity_curve": [], "fills": [], "trades": []})
    rep = build_backtest_report(res)
    m = rep.metrics
    assert m.total_return == 0.0
    assert m.cagr is None and m.volatility is None and m.sharpe is None and m.sortino is None
    assert m.max_drawdown == 0.0
    assert m.trades == 0 and m.win_rate is None and m.profit_factor is None
    assert m.total_costs == Money(Decimal("0"), "BRL")
    assert m.realized_pnl == Money(Decimal("0"), "BRL")
    assert m.exposure == 0.0 and m.turnover == 0.0
    assert rep.buy_and_hold.total_return == 0.0
    assert rep.buy_and_hold.final_value == Money(Decimal("1000"), "BRL")
    assert rep.benchmark is None
    assert rep.methodology_notes


def test_corporate_actions_unavailable_adds_price_return_only_note():
    res = _res()
    default = build_backtest_report(res)
    assert "price-return only" not in " ".join(default.methodology_notes).lower()
    rep = build_backtest_report(res, corporate_actions_unavailable=True)
    joined = " ".join(rep.methodology_notes)
    assert "price-return only" in joined
    assert "retorno apenas de preço" in joined
    assert "dividends (dividendos) and splits (desdobramentos)" in joined.lower()


def test_periods_per_year_validation_and_frozen_models():
    with pytest.raises(ValueError):
        build_backtest_report(_res(), periods_per_year=0)
    with pytest.raises(ValueError):
        build_backtest_report(_res(), periods_per_year=True)
    rep = build_backtest_report(_res())
    assert isinstance(rep.metrics, PerformanceMetrics)
    assert isinstance(rep.buy_and_hold, BenchmarkComparison)
    with pytest.raises(ValidationError):
        rep.metrics.total_return = 0.0
    with pytest.raises(ValidationError):
        PerformanceMetrics(**{**rep.metrics.model_dump(), "extra": 1})
