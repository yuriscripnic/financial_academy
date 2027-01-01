# ruff: noqa: UP017, I001, E741, E702, E401, F401  # brief tests verbatim
from datetime import datetime, timezone, date
from decimal import Decimal
import pandas as pd, pytest
from pydantic import BaseModel
from marketlab.backtest.broker import BrokerSimulator
from marketlab.backtest.engine import run_backtest
from marketlab.backtest.costs import CostModel, CostRule, CostSchedule
from marketlab.backtest.models import BacktestConfig
from marketlab.backtest.risk import RiskConfig
from marketlab.domain.errors import (
    CurrencyMismatchError,
    DataQualityError,
    DomainError,
    InsufficientDataError,
)
from marketlab.domain.execution import OrderSide, OrderStatus, OrderType
from marketlab.domain.instruments import AssetClass, Instrument, Venue
from marketlab.domain.market_data import Bar, BarSeries, CorporateAction, CorporateActionType, DataProvenance, DelayStatus, AdjustmentPolicy, Timeframe
from marketlab.domain.money import Money
from marketlab.domain.risk import SizingRule
from marketlab.domain.sessions import get_calendar
from marketlab.domain.signals import SignalReason, SignalType, StrategyDecision
from marketlab.strategies.base import Strategy

ZERO = CostModel(model_id="z", source="t", effective_date=date(2024, 1, 1))
INST = Instrument(id="B3:X", symbol="X", name="X", asset_class=AssetClass.STOCK, quote_currency="BRL",
                  venue=Venue(code="B3", name="B3", timezone="America/Sao_Paulo", calendar_name="BVMF"))
SCHED = CostSchedule(rules=[CostRule(venue_code="B3", asset_class=None, model=ZERO)])

class P(BaseModel):
    enter_at: int = 0
    exit_at: int | None = None
    kind: str = "long"
    stop_loss: Decimal | None = None

class Scripted(Strategy):
    name = "scripted"; params_model = P
    def required_indicators(self): return ()
    def on_bar(self, ctx):
        i = len(ctx.bars) - 1
        r = SignalReason(code="script", message="scripted")
        if i == ctx.params.enter_at and ctx.position is None:
            st = SignalType.ENTER_LONG if ctx.params.kind == "long" else SignalType.ENTER_SHORT
            return StrategyDecision(signal_type=st, reason=r, stop_loss=ctx.params.stop_loss)
        if ctx.params.exit_at is not None and i == ctx.params.exit_at and ctx.position is not None:
            return StrategyDecision(signal_type=SignalType.EXIT, reason=r)
        return StrategyDecision(signal_type=SignalType.HOLD, reason=r)

def _bars(rows):
    out = []
    for j, (o, h, l, c) in enumerate(rows):
        t = datetime(2024, 1, 2 + j, 13, tzinfo=timezone.utc)
        out.append(Bar(instrument_id="B3:X", timeframe=Timeframe.D1, open_time=t, open=Decimal(str(o)),
                       high=Decimal(str(h)), low=Decimal(str(l)), close=Decimal(str(c)), volume=Decimal("100")))
    p = DataProvenance(provider_id="fake", fetched_at=out[0].open_time, requested_start=out[0].open_time,
                       requested_end=out[-1].open_time, actual_start=out[0].open_time, actual_end=out[-1].open_time,
                       delay_status=DelayStatus.END_OF_DAY, adjustment=AdjustmentPolicy.RAW)
    return BarSeries(instrument_id="B3:X", timeframe=Timeframe.D1, bars=out, provenance=p)

def _with_bars(src, bars):
    return BarSeries(instrument_id=src.instrument_id, timeframe=src.timeframe,
                     bars=tuple(bars), provenance=src.provenance)

ROWS = [(10, 11, 9.5, 11), (12, 13, 11.5, 13), (14, 15, 13.5, 15), (16, 17, 15.5, 17)]
CFG = BacktestConfig(initial_cash=Money(Decimal("1000"), "BRL"),
                     risk=RiskConfig(sizing_rule=SizingRule.FIXED_CASH, sizing_value=Decimal("120")))

def test_signals_execute_next_bar_open_and_equity_curve():
    s = Scripted(P(enter_at=0, exit_at=2))
    res = run_backtest(INST, _bars(ROWS), s, SCHED, get_calendar("BVMF"), CFG)
    assert [float(p.equity.amount) for p in res.equity_curve] == [1000, 1010, 1030, 1040]
    t = res.trades[0]
    assert t.entry_price == Decimal("12") and t.exit_price == Decimal("16") and t.pnl == Money(Decimal("40"), "BRL")
    assert t.entry_time == datetime(2024, 1, 3, 13, tzinfo=timezone.utc)
    assert t.exit_time == datetime(2024, 1, 5, 13, tzinfo=timezone.utc)
    assert len(res.orders) == 2 and all(o.status is OrderStatus.FILLED for o in res.orders)

def test_last_bar_decision_ignored_stop_same_bar_and_guard_rejection():
    res = run_backtest(INST, _bars(ROWS), Scripted(P(enter_at=0, exit_at=3)), SCHED, get_calendar("BVMF"), CFG)
    assert res.trades == [] and res.equity_curve[-1].position_quantity == Decimal("10")
    stopped = run_backtest(INST, _bars([(10, 11, 9.5, 11), (12, 12.5, 10, 11.5), (14, 15, 13.5, 15)]),
                           Scripted(P(enter_at=0, stop_loss=Decimal("11"))), SCHED, get_calendar("BVMF"), CFG)
    assert stopped.trades[0].exit_reason == "stop_loss" and stopped.trades[0].exit_price == Decimal("11")
    short = run_backtest(INST, _bars(ROWS), Scripted(P(enter_at=0, kind="short")), SCHED, get_calendar("BVMF"), CFG)
    assert short.trades == [] and short.orders[0].status is OrderStatus.REJECTED and short.orders[0].reason == "short_disabled"

def test_corporate_action_during_holding_and_input_validation():
    div = CorporateAction(id="d", instrument_id="B3:X", action_type=CorporateActionType.DIVIDEND,
                          ex_date=date(2024, 1, 4), value=Decimal("1"), currency="BRL", source="t")
    res = run_backtest(INST, _bars(ROWS), Scripted(P(enter_at=0, exit_at=2)), SCHED, get_calendar("BVMF"), CFG,
                       corporate_actions=[div])
    assert float(res.equity_curve[2].equity.amount) == 1040.0
    assert float(res.equity_curve[-1].equity.amount) == 1050.0          # 880 cash + 10 dividend + 160 exit proceeds
    assert res.trades[0].pnl == Money(Decimal("40"), "BRL")             # dividends are cash, not trade P&L
    src = _bars(ROWS)
    bad = _with_bars(src, reversed(src.bars))
    with pytest.raises(DomainError):
        run_backtest(INST, bad, Scripted(P()), SCHED, get_calendar("BVMF"), CFG)
    low_bar = src.bars[0].model_copy(update={"high": Decimal("1")})  # high < open
    low_bad = _with_bars(src, (low_bar,))
    with pytest.raises(DataQualityError):
        run_backtest(INST, low_bad, Scripted(P()), SCHED, get_calendar("BVMF"), CFG)
    empty = _with_bars(src, ())
    with pytest.raises(InsufficientDataError):
        run_backtest(INST, empty, Scripted(P()), SCHED, get_calendar("BVMF"), CFG)


# --- Additional engine coverage -------------------------------------------

class Always(Strategy):
    name = "always"; params_model = P

    def __init__(self, signal_type):
        super().__init__()
        self._signal_type = signal_type

    def required_indicators(self): return ()

    def on_bar(self, ctx):
        r = SignalReason(code="script", message="scripted")
        return StrategyDecision(signal_type=self._signal_type, reason=r)


class Recording(Strategy):
    name = "recording"; params_model = P

    def __init__(self):
        super().__init__()
        self.seen = []

    def required_indicators(self): return ()

    def on_bar(self, ctx):
        self.seen.append(None if ctx.position is None else ctx.position.bars_held)
        i = len(ctx.bars) - 1
        r = SignalReason(code="script", message="scripted")
        if i == 0 and ctx.position is None:
            return StrategyDecision(signal_type=SignalType.ENTER_LONG, reason=r)
        if i == 2 and ctx.position is not None:
            return StrategyDecision(signal_type=SignalType.EXIT, reason=r)
        return StrategyDecision(signal_type=SignalType.HOLD, reason=r)


class DayScript(Strategy):
    name = "day_script"; params_model = P

    def required_indicators(self): return ()

    def on_bar(self, ctx):
        i = len(ctx.bars) - 1
        r = SignalReason(code="script", message="scripted")
        if i == 0:
            return StrategyDecision(signal_type=SignalType.ENTER_LONG, reason=r)
        if i == 1 and ctx.position is not None:
            return StrategyDecision(signal_type=SignalType.EXIT, reason=r)
        if i in (2, 3) and ctx.position is None:
            return StrategyDecision(signal_type=SignalType.ENTER_LONG, reason=r)
        return StrategyDecision(signal_type=SignalType.HOLD, reason=r)


def _h1_bars(rows):
    out = []
    for day, hour, o, h, l, c in rows:
        t = datetime(2024, 1, day, hour, tzinfo=timezone.utc)
        out.append(Bar(instrument_id="B3:X", timeframe=Timeframe.H1, open_time=t, open=Decimal(str(o)),
                       high=Decimal(str(h)), low=Decimal(str(l)), close=Decimal(str(c)), volume=Decimal("100")))
    p = DataProvenance(provider_id="fake", fetched_at=out[0].open_time, requested_start=out[0].open_time,
                       requested_end=out[-1].open_time, actual_start=out[0].open_time, actual_end=out[-1].open_time,
                       delay_status=DelayStatus.END_OF_DAY, adjustment=AdjustmentPolicy.RAW)
    return BarSeries(instrument_id="B3:X", timeframe=Timeframe.H1, bars=out, provenance=p)


def test_exit_while_flat_records_no_position_rejection():
    res = run_backtest(INST, _bars(ROWS), Always(SignalType.EXIT), SCHED, get_calendar("BVMF"), CFG)
    assert res.trades == [] and res.fills == []
    assert len(res.orders) == 3
    first = res.orders[0]
    assert first.status is OrderStatus.REJECTED and first.reason == "no_position"
    assert first.side is OrderSide.SELL and first.quantity == Decimal("0")
    assert first.created_at == datetime(2024, 1, 3, 13, tzinfo=timezone.utc)
    assert all(p.equity == Money(Decimal("1000"), "BRL") for p in res.equity_curve)


def test_entry_while_positioned_records_position_already_open_rejection():
    res = run_backtest(INST, _bars(ROWS), Always(SignalType.ENTER_LONG), SCHED, get_calendar("BVMF"), CFG)
    assert len(res.orders) == 3
    assert res.orders[0].status is OrderStatus.FILLED
    second = res.orders[1]
    assert second.status is OrderStatus.REJECTED and second.reason == "position_already_open"
    assert second.side is OrderSide.BUY
    assert second.created_at == datetime(2024, 1, 4, 13, tzinfo=timezone.utc)
    assert res.equity_curve[-1].position_quantity == Decimal("10")


def test_position_bars_held_seen_by_strategy():
    strategy = Recording()
    run_backtest(INST, _bars(ROWS), strategy, SCHED, get_calendar("BVMF"), CFG)
    assert strategy.seen == [None, 0, 1, None]


def test_day_start_equity_resets_on_new_venue_date_for_daily_loss_guard():
    bars = _h1_bars([
        (2, 13, 10, 11, 9.5, 10),
        (2, 14, 10, 10, 5, 5),
        (2, 15, 5, 6, 4.5, 5),
        (2, 16, 5, 5.5, 4.5, 5),
        (3, 13, 5, 5.5, 4.5, 5),
        (3, 14, 5, 6, 4.5, 5.5),
    ])
    cfg = BacktestConfig(
        initial_cash=Money(Decimal("1000"), "BRL"),
        risk=RiskConfig(
            sizing_rule=SizingRule.FIXED_CASH,
            sizing_value=Decimal("120"),
            max_daily_loss=Decimal("0.05"),
        ),
    )
    res = run_backtest(INST, bars, DayScript(), SCHED, get_calendar("BVMF"), cfg)
    assert len(res.orders) == 4
    assert [o.status for o in res.orders] == [
        OrderStatus.FILLED,
        OrderStatus.FILLED,
        OrderStatus.REJECTED,
        OrderStatus.FILLED,
    ]
    halted = res.orders[2]
    assert halted.reason == "max_daily_loss_halt"
    assert halted.created_at == datetime(2024, 1, 2, 16, tzinfo=timezone.utc)
    reentry = res.orders[3]
    assert reentry.created_at == datetime(2024, 1, 3, 13, tzinfo=timezone.utc)
    assert reentry.quantity == Decimal("24")
    assert res.equity_curve[2].equity == Money(Decimal("940"), "BRL")
    assert res.equity_curve[-1].equity == Money(Decimal("952"), "BRL")


def test_instrument_id_mismatch_raises_domain_error():
    other = Instrument(id="B3:Y", symbol="Y", name="Y", asset_class=AssetClass.STOCK,
                       quote_currency="BRL",
                       venue=Venue(code="B3", name="B3", timezone="America/Sao_Paulo",
                                   calendar_name="BVMF"))
    with pytest.raises(DomainError):
        run_backtest(other, _bars(ROWS), Scripted(P()), SCHED, get_calendar("BVMF"), CFG)


def test_initial_cash_currency_mismatch_raises():
    cfg = BacktestConfig(
        initial_cash=Money(Decimal("1000"), "USD"),
        risk=RiskConfig(sizing_rule=SizingRule.FIXED_CASH, sizing_value=Decimal("120")),
    )
    with pytest.raises(CurrencyMismatchError):
        run_backtest(INST, _bars(ROWS), Scripted(P()), SCHED, get_calendar("BVMF"), cfg)


def test_cost_model_default_flag_and_result_metadata():
    explicit = run_backtest(INST, _bars(ROWS), Scripted(P()), SCHED, get_calendar("BVMF"), CFG)
    assert explicit.cost_is_default is False and explicit.cost_model == ZERO
    assert explicit.strategy_name == "scripted"
    assert explicit.bars_count == 4
    assert explicit.initial_cash == CFG.initial_cash
    assert explicit.params["enter_at"] == 0
    fallback_sched = CostSchedule(fallback=ZERO)
    fallback = run_backtest(INST, _bars(ROWS), Scripted(P()), fallback_sched, get_calendar("BVMF"), CFG)
    assert fallback.cost_is_default is True and fallback.cost_model == ZERO


def test_provenance_is_captured_in_result():
    series = _bars(ROWS)
    res = run_backtest(INST, series, Scripted(P()), SCHED, get_calendar("BVMF"), CFG)
    assert res.provenance == [series.provenance]
    assert res.instrument == INST
    assert res.equity_curve[0].timestamp == series.bars[0].open_time


def test_pending_hold_does_nothing():
    res = run_backtest(INST, _bars(ROWS), Scripted(P(enter_at=99)), SCHED, get_calendar("BVMF"), CFG)
    assert res.orders == [] and res.fills == [] and res.trades == []
    assert [p.equity for p in res.equity_curve] == [Money(Decimal("1000"), "BRL")] * 4


def test_split_applied_before_dividend_on_same_ex_date():
    div = CorporateAction(id="d", instrument_id="B3:X", action_type=CorporateActionType.DIVIDEND,
                          ex_date=date(2024, 1, 4), value=Decimal("1"), currency="BRL", source="t")
    split = CorporateAction(id="s", instrument_id="B3:X", action_type=CorporateActionType.SPLIT,
                            ex_date=date(2024, 1, 4), value=Decimal("2"), currency=None, source="t")
    res = run_backtest(INST, _bars(ROWS), Scripted(P(enter_at=0, exit_at=2)), SCHED,
                       get_calendar("BVMF"), CFG, corporate_actions=[div, split])
    # split first: 10 -> 20 units; dividend on 20 units = 20 cash; cash 880 + 20 = 900
    assert res.equity_curve[2].equity == Money(Decimal("1200"), "BRL")
    assert res.equity_curve[-1].equity == Money(Decimal("1220"), "BRL")


def test_broker_record_rejection_validates_and_leaves_state_unchanged():
    broker = BrokerSimulator(INST, ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    order = broker.record_rejection(
        OrderSide.SELL, Decimal("0"), datetime(2024, 1, 3, 13, tzinfo=timezone.utc), "no_position"
    )
    assert order.status is OrderStatus.REJECTED and order.order_type is OrderType.MARKET
    assert order.quantity == Decimal("0") and order.reason == "no_position"
    assert order.created_at == datetime(2024, 1, 3, 13, tzinfo=timezone.utc)
    assert broker.orders == [order]
    assert broker.cash == Money(Decimal("1000"), "BRL") and broker.position is None
    with pytest.raises(DomainError):
        broker.record_rejection(OrderSide.BUY, Decimal("1"), datetime(2024, 1, 3, 13), "x")
