from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from marketlab.backtest.costs import CostModel, CostSchedule
from marketlab.backtest.models import BacktestResult
from marketlab.backtest.report import BacktestReport, BenchmarkComparison, PerformanceMetrics
from marketlab.domain.errors import InsufficientDataError
from marketlab.domain.execution import EquityPoint, OrderSide, Trade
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
from marketlab.mentor import diagnostics as d
from marketlab.mentor.diagnostics import (
    COMMON_LIMITATIONS,
    review_backtest,
    review_case_study,
    review_strategy_robustness,
)
from marketlab.mentor.models import ObservationKind


def _report(total_return=0.10, dd=0.25, trades=5, win_rate=0.7, pf=0.8, costs=Decimal("0"), gross=Decimal("0"), sell=Decimal("0"), bench=0.05):
    ts = datetime(2024, 1, 2, 13, tzinfo=UTC)
    inst = Instrument(id="B3:X", symbol="X", name="X", asset_class=AssetClass.STOCK, quote_currency="BRL",
                      venue=Venue(code="B3", name="B3", timezone="UTC", calendar_name="24/7"))
    res = BacktestResult(instrument=inst, strategy_name="sma_cross", params={"fast": 2}, bars_count=2,
        initial_cash=Money(Decimal("1000"), "BRL"), orders=[], fills=[], trades=[],
        equity_curve=[EquityPoint(timestamp=ts, cash=Money(Decimal("1000"), "BRL"), position_quantity=Decimal("0"), close=Decimal("10"), equity=Money(Decimal("1000"), "BRL"))],
        provenance=[DataProvenance(provider_id="p", fetched_at=ts, requested_start=ts, requested_end=ts, actual_start=ts, actual_end=ts, delay_status=DelayStatus.END_OF_DAY, adjustment=AdjustmentPolicy.RAW)],
        cost_model=CostModel(model_id="m1", source="src", effective_date=datetime(2024,1,1).date()), cost_is_default=True)
    metrics = PerformanceMetrics(total_return=total_return, cagr=None, volatility=None, sharpe=None, sortino=None,
        max_drawdown=dd, trades=trades, win_rate=win_rate, profit_factor=pf,
        total_costs=Money(costs, "BRL"), realized_pnl=Money(Decimal("0"), "BRL"), exposure=0.5, turnover=0.1)
    return BacktestReport(result=res, metrics=metrics, buy_and_hold=BenchmarkComparison(name="Buy and hold", total_return=bench, final_value=Money(Decimal("1000"), "BRL")),
                          benchmark=None, methodology_notes=[])

def test_backtest_review_observations():
    codes = {o.code: o for o in review_backtest(_report()).observations}
    assert {"high_drawdown", "small_sample", "big_losses_hidden", "beats_benchmark", "journal_prompt"} <= set(codes)
    assert codes["high_drawdown"].kind is ObservationKind.RISK
    assert codes["beats_benchmark"].kind is ObservationKind.STRENGTH
    pkt_codes = {o.code for o in review_backtest(_report(total_return=0.02, dd=0.05, trades=40, win_rate=0.3, pf=2.0)).observations}
    assert {"underperforms_benchmark", "asymmetric_payoff"} <= pkt_codes
    assert "high_drawdown" not in pkt_codes and "small_sample" not in pkt_codes

def test_robustness_flags_divergence_and_sensitivity(monkeypatch):
    inst = Instrument(id="B3:X", symbol="X", name="X", asset_class=AssetClass.STOCK, quote_currency="BRL",
                      venue=Venue(code="B3", name="B3", timezone="UTC", calendar_name="24/7"))
    ts = datetime(2024, 1, 2, 13, tzinfo=UTC)
    bars = BarSeries(instrument_id="B3:X", timeframe=Timeframe.D1, provenance=DataProvenance(provider_id="p", fetched_at=ts, requested_start=ts, requested_end=ts, actual_start=ts, actual_end=ts, delay_status=DelayStatus.END_OF_DAY, adjustment=AdjustmentPolicy.RAW),
        bars=[Bar(instrument_id="B3:X", timeframe=Timeframe.D1, open_time=ts, open=Decimal("10"), high=Decimal("11"), low=Decimal("9"), close=Decimal("10"), volume=Decimal("1")) for _ in range(10)])
    def fake_run(instrument, bars, strategy_name, params, cost_schedule, calendar, config):
        if len(bars.bars) < 10:  # in-sample vs out-of-sample calls
            return _report(total_return=0.20 if len(bars.bars) == 7 else -0.05)
        return _report(total_return={4: 0.10, 3: 0.02, 5: -0.10}.get(params["fast"], 0.05))
    monkeypatch.setattr(d, "_run_backtest", fake_run)
    codes = {o.code for o in review_strategy_robustness(inst, bars, "sma_cross", {"fast": 4}, CostSchedule(rules=[]), None, None).observations}
    assert {"oos_divergence", "parameter_sensitivity", "robustness_exercise"} <= codes

def test_case_study_review():
    res = SimpleNamespace(request=SimpleNamespace(instrument_id="B3:X"), total_return=0.05, annualized_return=0.03,
                          max_drawdown=0.30, dividends=[SimpleNamespace(total=Money(Decimal("10"), "BRL"))],
                          fx_conversions=[object()], benchmark=SimpleNamespace(name="CDI", total_return=0.10),
                          costs=Money(Decimal("5"), "BRL"))
    codes = {o.code for o in review_case_study(res).observations}
    assert {"high_drawdown", "underperforms_benchmark", "income_contributed", "fx_effect", "journal_prompt"} <= codes


# ---------------------------------------------------------------------------
# Additional coverage beyond the brief's pinned tests.
# ---------------------------------------------------------------------------


def _trade(gross: str, costs: str) -> Trade:
    ts = datetime(2024, 1, 2, 13, tzinfo=UTC)
    gross_amount = Decimal(gross)
    costs_amount = Decimal(costs)
    return Trade(
        instrument_id="B3:X",
        side=OrderSide.BUY,
        entry_time=ts,
        exit_time=ts,
        entry_price=Decimal("10"),
        exit_price=Decimal("11"),
        quantity=Decimal("1"),
        gross_pnl=Money(gross_amount, "BRL"),
        costs=Money(costs_amount, "BRL"),
        pnl=Money(gross_amount - costs_amount, "BRL"),
    )


def _with_trades(report: BacktestReport, trades: list[Trade]) -> BacktestReport:
    result = report.result.model_copy(update={"trades": trades})
    return report.model_copy(update={"result": result})


def _instrument() -> Instrument:
    return Instrument(
        id="B3:X",
        symbol="X",
        name="X",
        asset_class=AssetClass.STOCK,
        quote_currency="BRL",
        venue=Venue(code="B3", name="B3", timezone="UTC", calendar_name="24/7"),
    )


def _bars(n: int) -> BarSeries:
    ts = datetime(2024, 1, 2, 13, tzinfo=UTC)
    return BarSeries(
        instrument_id="B3:X",
        timeframe=Timeframe.D1,
        provenance=DataProvenance(
            provider_id="p",
            fetched_at=ts,
            requested_start=ts,
            requested_end=ts,
            actual_start=ts,
            actual_end=ts,
            delay_status=DelayStatus.END_OF_DAY,
            adjustment=AdjustmentPolicy.RAW,
        ),
        bars=[
            Bar(
                instrument_id="B3:X",
                timeframe=Timeframe.D1,
                open_time=ts,
                open=Decimal("10"),
                high=Decimal("11"),
                low=Decimal("9"),
                close=Decimal("10"),
                volume=Decimal("1"),
            )
            for _ in range(n)
        ],
    )


def test_cost_impact_flag_and_no_flag():
    flagged = _with_trades(_report(), [_trade("100", "30"), _trade("-50", "30")])
    obs = {o.code: o for o in review_backtest(flagged).observations}
    assert "cost_impact" in obs
    assert obs["cost_impact"].kind is ObservationKind.RISK
    assert obs["cost_impact"].evidence["costs_total"] == pytest.approx(60.0)
    assert obs["cost_impact"].evidence["gross_profit"] == pytest.approx(100.0)
    assert obs["cost_impact"].evidence["share"] == pytest.approx(0.6)

    # Exactly at the 0.5 threshold still flags.
    boundary = _with_trades(_report(), [_trade("100", "50")])
    assert "cost_impact" in {o.code for o in review_backtest(boundary).observations}

    # Below threshold: no flag.
    below = _with_trades(_report(), [_trade("100", "10")])
    assert "cost_impact" not in {o.code for o in review_backtest(below).observations}

    # No positive gross profit: undefined share, no flag and no ZeroDivisionError.
    no_profit = _with_trades(_report(), [_trade("-10", "5")])
    assert "cost_impact" not in {o.code for o in review_backtest(no_profit).observations}


def test_benchmark_prefers_explicit_benchmark_over_buy_and_hold():
    report = _report(total_return=0.10, bench=0.01, dd=0.05, trades=40, win_rate=0.5, pf=1.0)
    report = report.model_copy(
        update={
            "benchmark": BenchmarkComparison(
                name="CDI",
                total_return=0.20,
                final_value=Money(Decimal("1000"), "BRL"),
            )
        }
    )
    obs = {o.code: o for o in review_backtest(report).observations}
    assert "underperforms_benchmark" in obs
    assert "beats_benchmark" not in obs
    assert obs["underperforms_benchmark"].kind is ObservationKind.QUESTION
    evidence = obs["underperforms_benchmark"].evidence
    assert evidence["benchmark_name"] == "CDI"
    assert evidence["benchmark_return"] == pytest.approx(0.20)
    assert evidence["strategy_return"] == pytest.approx(0.10)

    packet = review_backtest(report)
    assert packet.facts["benchmark_name"] == "CDI"
    assert packet.facts["benchmark_return"] == pytest.approx(0.20)

    # Equal return yields neither comparison observation.
    equal = _report(total_return=0.05, bench=0.05, dd=0.05, trades=40, win_rate=0.5, pf=1.0)
    equal_codes = {o.code for o in review_backtest(equal).observations}
    assert "beats_benchmark" not in equal_codes
    assert "underperforms_benchmark" not in equal_codes


def test_threshold_boundaries():
    # Drawdown at exactly 0.20 flags; just below does not.
    assert "high_drawdown" in {
        o.code for o in review_backtest(_report(dd=0.20)).observations
    }
    assert "high_drawdown" not in {
        o.code for o in review_backtest(_report(dd=0.1999)).observations
    }

    # Trade count at exactly 30 does not flag; 29 does.
    assert "small_sample" not in {
        o.code for o in review_backtest(_report(trades=30)).observations
    }
    assert "small_sample" in {
        o.code for o in review_backtest(_report(trades=29)).observations
    }

    # win_rate > 0.6 and pf < 1.0; equalities do not flag.
    assert "big_losses_hidden" in {
        o.code for o in review_backtest(_report(win_rate=0.61, pf=0.99)).observations
    }
    assert "big_losses_hidden" not in {
        o.code for o in review_backtest(_report(win_rate=0.6, pf=0.99)).observations
    }
    assert "big_losses_hidden" not in {
        o.code for o in review_backtest(_report(win_rate=0.61, pf=1.0)).observations
    }
    # win_rate < 0.4 and pf > 1.5.
    assert "asymmetric_payoff" in {
        o.code for o in review_backtest(_report(win_rate=0.39, pf=1.51)).observations
    }
    assert "asymmetric_payoff" not in {
        o.code for o in review_backtest(_report(win_rate=0.4, pf=2.0)).observations
    }
    # None metrics never crash and never flag ratio-based observations.
    no_ratio_codes = {
        o.code for o in review_backtest(_report(win_rate=None, pf=None)).observations
    }
    assert "asymmetric_payoff" not in no_ratio_codes
    assert "big_losses_hidden" not in no_ratio_codes


def test_backtest_packet_structure_and_limitations():
    packet = review_backtest(_report())
    assert packet.subject == "backtest"
    assert packet.subject_id == "B3:X:sma_cross"
    assert packet.generated_at.tzinfo is not None
    assert packet.limitations == list(COMMON_LIMITATIONS)
    expected_facts = {
        "strategy_name",
        "params",
        "total_return",
        "max_drawdown",
        "trades",
        "win_rate",
        "profit_factor",
        "benchmark_name",
        "benchmark_return",
        "cost_model_id",
        "cost_is_default",
        "total_costs",
        "realized_pnl",
    }
    assert expected_facts == set(packet.facts)
    assert packet.facts["strategy_name"] == "sma_cross"
    assert packet.facts["params"] == {"fast": 2}
    assert packet.facts["total_return"] == pytest.approx(0.10)
    assert packet.facts["max_drawdown"] == pytest.approx(0.25)
    assert packet.facts["trades"] == 5
    assert packet.facts["win_rate"] == pytest.approx(0.7)
    assert packet.facts["profit_factor"] == pytest.approx(0.8)
    assert packet.facts["benchmark_name"] == "Buy and hold"
    assert packet.facts["benchmark_return"] == pytest.approx(0.05)
    assert packet.facts["cost_model_id"] == "m1"
    assert packet.facts["cost_is_default"] is True
    assert packet.facts["total_costs"] == pytest.approx(0.0)
    assert packet.facts["realized_pnl"] == pytest.approx(0.0)

    for obs in packet.observations:
        assert obs.title.strip()
        assert obs.detail.strip()
        assert obs.source_refs
        assert "backtest_result" in obs.source_refs
        assert "cost_model:m1" in obs.source_refs
    exercise = next(o for o in packet.observations if o.code == "journal_prompt")
    assert exercise.kind is ObservationKind.EXERCISE


def test_common_limitations_cover_required_topics():
    joined = " ".join(COMMON_LIMITATIONS).lower()
    assert len(COMMON_LIMITATIONS) >= 6
    assert "provider" in joined
    assert "historical" in joined
    assert "dividend (dividendos)" in joined
    assert "split (desdobramentos)" in joined
    assert "taxes (impostos)" in joined
    assert "survivorship bias (viés de sobrevivência)" in joined
    assert "past performance" in joined
    assert "educational" in joined


def test_robustness_skips_invalid_variants(monkeypatch):
    from marketlab.strategies import get_strategy

    inst = _instrument()
    bars = _bars(10)
    calls: list[dict] = []

    def fake_run(instrument, bars, strategy_name, params, cost_schedule, calendar, config):
        calls.append(
            {
                "bars": len(bars.bars),
                "params": dict(params),
                "instrument_id": bars.instrument_id,
                "timeframe": bars.timeframe,
                "provenance": bars.provenance,
            }
        )
        if len(bars.bars) < 10:
            return _report(total_return=0.10)
        if params.get("fast") == 3:
            # Trigger a real Pydantic validation error.
            get_strategy("sma_cross", {"fast_period": 0})
        return _report(total_return={4: 0.10, 5: 0.30}.get(params["fast"], 0.05))

    monkeypatch.setattr(d, "_run_backtest", fake_run)
    original_params = {"fast": 4, "flag": True, "label": "x"}
    packet = review_strategy_robustness(
        inst, bars, "sma_cross", original_params, CostSchedule(rules=[]), None, None
    )

    # In-sample (7), out-of-sample (3), base full (10), then variant attempts for
    # fast=3 (raises Pydantic ValidationError, skipped) and fast=5.
    assert [c["bars"] for c in calls] == [7, 3, 10, 10, 10]
    assert calls[0]["instrument_id"] == "B3:X"
    assert calls[0]["timeframe"] is Timeframe.D1
    assert calls[0]["provenance"] == bars.provenance
    assert original_params == {"fast": 4, "flag": True, "label": "x"}
    assert calls[3]["params"]["fast"] == 3
    assert calls[4]["params"]["fast"] == 5
    assert packet.facts["variants_tested"] == 1
    assert packet.facts["sensitivity_range"] == pytest.approx(0.20)
    assert "parameter_sensitivity" in {o.code for o in packet.observations}

    # Only numeric (non-bool) params are varied.
    assert all("flag" not in c["params"] or c["params"]["flag"] is True for c in calls)
    assert calls[-1]["params"] == {"fast": 5, "flag": True, "label": "x"}


def test_robustness_packet_structure_and_no_flags(monkeypatch):
    inst = _instrument()
    bars = _bars(10)

    def fake_run(instrument, bars, strategy_name, params, cost_schedule, calendar, config):
        return _report(total_return=0.05)

    monkeypatch.setattr(d, "_run_backtest", fake_run)
    packet = review_strategy_robustness(
        inst, bars, "sma_cross", {"fast": 4}, CostSchedule(rules=[]), None, None
    )
    assert packet.subject == "strategy"
    assert packet.subject_id == "sma_cross"
    assert packet.limitations == list(COMMON_LIMITATIONS)
    codes = {o.code: o for o in packet.observations}
    assert set(codes) == {"robustness_exercise"}
    assert codes["robustness_exercise"].kind is ObservationKind.EXERCISE
    assert codes["robustness_exercise"].source_refs == ["backtest_result"]
    assert packet.facts == {
        "strategy_name": "sma_cross",
        "params": {"fast": 4},
        "in_sample_return": pytest.approx(0.05),
        "out_of_sample_return": pytest.approx(0.05),
        "base_full_return": pytest.approx(0.05),
        "sensitivity_range": 0.0,
        "variants_tested": 2,
    }


def test_robustness_decimal_param_variants(monkeypatch):
    inst = _instrument()
    bars = _bars(10)
    seen: list[object] = []

    def fake_run(instrument, bars, strategy_name, params, cost_schedule, calendar, config):
        if len(bars.bars) == 10 and "fast" in params:
            seen.append(params["fast"])
        return _report(total_return=0.05)

    monkeypatch.setattr(d, "_run_backtest", fake_run)
    packet = review_strategy_robustness(
        inst,
        bars,
        "sma_cross",
        {"fast": Decimal("4")},
        CostSchedule(rules=[]),
        None,
        None,
    )
    assert packet.facts["variants_tested"] == 2
    assert all(isinstance(value, Decimal) for value in seen)
    assert Decimal("3.00") in seen
    assert Decimal("5.00") in seen


def test_robustness_insufficient_data(monkeypatch):
    inst = _instrument()

    def fail_run(*args, **kwargs):
        raise AssertionError("runner must not be called with insufficient data")

    monkeypatch.setattr(d, "_run_backtest", fail_run)
    with pytest.raises(InsufficientDataError):
        review_strategy_robustness(
            inst, _bars(1), "sma_cross", {"fast": 4}, CostSchedule(rules=[]), None, None
        )
    with pytest.raises(InsufficientDataError):
        review_strategy_robustness(
            inst, _bars(0), "sma_cross", {"fast": 4}, CostSchedule(rules=[]), None, None
        )


def test_case_study_beats_benchmark_income_and_facts():
    res = SimpleNamespace(
        request=SimpleNamespace(instrument_id="B3:Y"),
        total_return=0.15,
        annualized_return=0.12,
        max_drawdown=0.05,
        dividends=[SimpleNamespace(total=Money(Decimal("10"), "BRL"))],
        fx_conversions=[],
        benchmark=SimpleNamespace(name="IBOV", total_return=0.10),
        costs=Money(Decimal("5"), "BRL"),
    )
    packet = review_case_study(res)
    assert packet.subject == "case_study"
    assert packet.subject_id == "B3:Y"
    codes = {o.code: o for o in packet.observations}
    assert "beats_benchmark" in codes
    assert codes["beats_benchmark"].kind is ObservationKind.STRENGTH
    assert "underperforms_benchmark" not in codes
    assert "high_drawdown" not in codes
    assert "income_contributed" in codes
    assert codes["income_contributed"].evidence["dividends_total"] == pytest.approx(10.0)
    assert "fx_effect" not in codes
    assert "journal_prompt" in codes
    assert codes["journal_prompt"].kind is ObservationKind.EXERCISE
    for obs in packet.observations:
        assert obs.source_refs == ["case_study"]
        assert obs.title.strip()
        assert obs.detail.strip()
    assert packet.limitations == list(COMMON_LIMITATIONS) + [
        "Taxes (impostos) not modeled; dividends (dividendos) not reinvested."
    ]
    assert packet.facts == {
        "instrument_id": "B3:Y",
        "total_return": pytest.approx(0.15),
        "annualized_return": pytest.approx(0.12),
        "max_drawdown": pytest.approx(0.05),
        "benchmark_name": "IBOV",
        "benchmark_return": pytest.approx(0.10),
        "dividends_total": pytest.approx(10.0),
        "costs": pytest.approx(5.0),
        "fx_conversion_count": 0,
    }


def test_case_study_neutral_without_benchmark_several_conversions():
    res = SimpleNamespace(
        request=SimpleNamespace(instrument_id="B3:Z"),
        total_return=-0.05,
        annualized_return=None,
        max_drawdown=0.10,
        dividends=[],
        fx_conversions=[object(), object()],
        benchmark=None,
        costs=Money(Decimal("2.5"), "BRL"),
    )
    packet = review_case_study(res)
    codes = {o.code: o for o in packet.observations}
    assert set(codes) == {"fx_effect", "journal_prompt"}
    assert codes["fx_effect"].kind is ObservationKind.QUESTION
    assert codes["fx_effect"].evidence == {"fx_conversions": 2}
    assert packet.facts["benchmark_name"] is None
    assert packet.facts["benchmark_return"] is None
    assert packet.facts["dividends_total"] == pytest.approx(0.0)
    assert packet.facts["fx_conversion_count"] == 2
    assert packet.facts["annualized_return"] is None


def test_default_runner_integrates_with_engine():
    from datetime import timedelta

    from marketlab.backtest.models import BacktestConfig
    from marketlab.domain.sessions import get_calendar

    inst = _instrument()
    ts = datetime(2024, 1, 2, 13, tzinfo=UTC)
    prices = [10, 10.5, 11, 10.8, 11.2, 11.5, 11.1, 11.8, 12.0, 12.5]
    bars = BarSeries(
        instrument_id="B3:X",
        timeframe=Timeframe.D1,
        provenance=_bars(1).provenance,
        bars=[
            Bar(
                instrument_id="B3:X",
                timeframe=Timeframe.D1,
                open_time=ts + timedelta(days=i),
                open=Decimal(str(price)),
                high=Decimal(str(price + 0.5)),
                low=Decimal(str(price - 0.5)),
                close=Decimal(str(price)),
                volume=Decimal("100"),
            )
            for i, price in enumerate(prices)
        ],
    )
    model = CostModel(model_id="m1", source="src", effective_date=datetime(2024, 1, 1).date())
    schedule = CostSchedule(rules=[], fallback=model)
    config = BacktestConfig(initial_cash=Money(Decimal("100000"), "BRL"))
    calendar = get_calendar("24/7")
    params = {
        "fast_period": 1,
        "slow_period": 2,
        "atr_period": 1,
        "atr_stop_multiple": 1.0,
    }

    report = d._run_backtest(inst, bars, "sma_cross", dict(params), schedule, calendar, config)
    assert report.result.strategy_name == "sma_cross"
    assert report.result.cost_model.model_id == "m1"
    assert report.metrics.trades == 1

    backtest_packet = review_backtest(report)
    assert backtest_packet.facts["total_return"] == pytest.approx(report.metrics.total_return)
    assert backtest_packet.facts["trades"] == report.metrics.trades
    assert "small_sample" in {o.code for o in backtest_packet.observations}

    robustness_packet = review_strategy_robustness(
        inst, bars, "sma_cross", params, schedule, calendar, config
    )
    # atr_stop_multiple=0.75 violates the ge=1.0 constraint and is skipped;
    # 1.25 is the single valid variant. Integer params 1/2 round back to themselves.
    assert robustness_packet.facts["variants_tested"] == 1
    assert robustness_packet.facts["base_full_return"] == pytest.approx(
        report.metrics.total_return
    )
    assert robustness_packet.facts["params"] == params
