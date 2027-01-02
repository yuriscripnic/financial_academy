from decimal import Decimal

import pytest
from pydantic import ValidationError

from marketlab.domain.instruments import AssetClass, Instrument, Venue
from marketlab.domain.market_data import Bar, Timeframe
from marketlab.domain.signals import SignalType
from marketlab.strategies.base import PositionState, StrategyContext
from marketlab.strategies.sma_cross import SmaCrossParams, SmaCrossStrategy


def _bars(closes, start=2):
    inst = "B3:X"
    out = []
    for i, c in enumerate(closes):
        t = __import__("datetime").datetime(
            2024, 1, 1, 13, tzinfo=__import__("datetime").timezone.utc
        ) + __import__("datetime").timedelta(days=i)
        out.append(
            Bar(
                instrument_id=inst,
                timeframe=Timeframe.D1,
                open_time=t,
                open=Decimal(str(c)),
                high=Decimal(str(c)) + 1,
                low=Decimal(str(c)) - 1,
                close=Decimal(str(c)),
                volume=Decimal("100"),
            )
        )
    return out


def _instrument() -> Instrument:
    return Instrument(
        id="B3:X",
        symbol="X",
        name="X",
        asset_class=AssetClass.STOCK,
        quote_currency="BRL",
        venue=Venue(code="B3", name="B3", timezone="America/Sao_Paulo", calendar_name="BVMF"),
    )


def test_sma_cross_entry_with_atr_stop_exit_and_low_history():
    s = SmaCrossStrategy(
        SmaCrossParams(fast_period=2, slow_period=3, atr_period=2, atr_stop_multiple=2.0)
    )
    ctx = StrategyContext(instrument=None, bars=_bars([5, 5, 5, 5, 5, 6]), position=None, params=s.params)
    d = s.on_bar(ctx)
    assert d.signal_type is SignalType.ENTER_LONG and d.reason.code == "sma_cross_up" and d.stop_loss is not None
    long = PositionState(quantity=Decimal("10"), avg_price=Decimal("6"), bars_held=1)
    d2 = s.on_bar(StrategyContext(instrument=None, bars=_bars([5, 5, 5, 5, 5, 6, 7, 3]), position=long, params=s.params))
    assert d2.signal_type is SignalType.EXIT and d2.reason.code == "sma_cross_down"
    d3 = s.on_bar(StrategyContext(instrument=None, bars=_bars([5, 5, 5]), position=None, params=s.params))
    assert d3.signal_type is SignalType.HOLD and d3.reason.code == "insufficient_history"
    with pytest.raises(ValidationError):
        SmaCrossParams(fast_period=50, slow_period=20)


def test_sma_cross_entry_stop_value_and_reason_values():
    s = SmaCrossStrategy(
        SmaCrossParams(fast_period=2, slow_period=3, atr_period=2, atr_stop_multiple=2.0)
    )
    d = s.on_bar(
        StrategyContext(
            instrument=_instrument(),
            bars=_bars([5, 5, 5, 5, 5, 6]),
            position=None,
            params=s.params,
        )
    )
    assert d.signal_type is SignalType.ENTER_LONG
    # close=6, ATR(2)=2, multiple=2 -> 6 - 2 * 2 = 2
    assert d.stop_loss == Decimal("2")
    assert d.take_profit is None
    assert d.reason.message.strip() != ""
    assert d.reason.values["close"] == 6.0
    assert d.reason.values["atr"] == 2.0
    assert d.reason.values["fast"] == pytest.approx(5.5)
    assert d.reason.values["slow"] == pytest.approx(16 / 3)
    assert d.stop_loss.as_tuple().exponent == -8


def test_sma_cross_boundary_history_is_insufficient():
    s = SmaCrossStrategy(
        SmaCrossParams(fast_period=2, slow_period=3, atr_period=2, atr_stop_multiple=2.0)
    )
    # len(bars) == slow_period + atr_period == 5 -> insufficient history.
    d = s.on_bar(
        StrategyContext(instrument=None, bars=_bars([5, 5, 5, 5, 5]), position=None, params=s.params)
    )
    assert d.signal_type is SignalType.HOLD and d.reason.code == "insufficient_history"


def test_sma_cross_short_position_never_enters_or_exits():
    s = SmaCrossStrategy(
        SmaCrossParams(fast_period=2, slow_period=3, atr_period=2, atr_stop_multiple=2.0)
    )
    short = PositionState(quantity=Decimal("-5"), avg_price=Decimal("6"), bars_held=2)
    up = s.on_bar(
        StrategyContext(
            instrument=None, bars=_bars([5, 5, 5, 5, 5, 6]), position=short, params=s.params
        )
    )
    assert up.signal_type is SignalType.HOLD and up.reason.code == "no_signal"
    down = s.on_bar(
        StrategyContext(
            instrument=None,
            bars=_bars([5, 5, 5, 5, 5, 6, 7, 3]),
            position=short,
            params=s.params,
        )
    )
    assert down.signal_type is SignalType.HOLD and down.reason.code == "no_signal"


def test_sma_cross_long_position_holds_on_cross_up():
    s = SmaCrossStrategy(
        SmaCrossParams(fast_period=2, slow_period=3, atr_period=2, atr_stop_multiple=2.0)
    )
    long = PositionState(quantity=Decimal("10"), avg_price=Decimal("6"), bars_held=1)
    d = s.on_bar(
        StrategyContext(
            instrument=None, bars=_bars([5, 5, 5, 5, 5, 6]), position=long, params=s.params
        )
    )
    assert d.signal_type is SignalType.HOLD and d.reason.code == "no_signal"


def test_sma_cross_flat_without_cross_holds():
    s = SmaCrossStrategy(
        SmaCrossParams(fast_period=2, slow_period=3, atr_period=2, atr_stop_multiple=2.0)
    )
    d = s.on_bar(
        StrategyContext(
            instrument=None, bars=_bars([5, 5, 5, 5, 5, 5]), position=None, params=s.params
        )
    )
    assert d.signal_type is SignalType.HOLD and d.reason.code == "no_signal"


def test_sma_cross_params_defaults_and_validation():
    p = SmaCrossParams()
    assert (p.fast_period, p.slow_period, p.atr_period, p.atr_stop_multiple) == (
        20,
        50,
        14,
        2.0,
    )
    assert SmaCrossParams(fast_period=1, slow_period=2).fast_period == 1
    assert SmaCrossParams(atr_stop_multiple=1.0).atr_stop_multiple == 1.0
    bad: list[dict[str, object]] = [
        {"fast_period": 0},
        {"slow_period": 0},
        {"atr_period": 0},
        {"fast_period": 20, "slow_period": 20},
        {"atr_stop_multiple": 0.5},
        {"atr_stop_multiple": float("inf")},
        {"atr_stop_multiple": float("nan")},
        {"unknown": 1},
    ]
    for kwargs in bad:
        with pytest.raises(ValidationError):
            SmaCrossParams(**kwargs)


def test_sma_cross_metadata():
    s = SmaCrossStrategy()
    assert SmaCrossStrategy.name == "sma_cross"
    assert (
        SmaCrossStrategy.title_pt
        == "Moving Average Crossover with ATR Stop (Cruzamento de Médias com Stop ATR)"
    )
    assert SmaCrossStrategy.description_pt.strip() != ""
    assert isinstance(s.params, SmaCrossParams)
    assert s.required_indicators() == ("sma", "atr")
