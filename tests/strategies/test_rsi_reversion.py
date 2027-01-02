from decimal import Decimal

import pytest
from pydantic import ValidationError

from marketlab.domain.market_data import Bar, Timeframe
from marketlab.domain.signals import SignalType
from marketlab.strategies.base import PositionState, StrategyContext
from marketlab.strategies.rsi_reversion import RsiReversionParams, RsiReversionStrategy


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


def test_rsi_reversion_long_short_and_exit():
    long_s = RsiReversionStrategy(RsiReversionParams(period=2, oversold=30.0, exit_level=50.0))
    entry = long_s.on_bar(
        StrategyContext(instrument=None, bars=_bars([10, 11, 10, 10, 9]), position=None, params=long_s.params)
    )
    assert entry.signal_type is SignalType.ENTER_LONG and entry.reason.code == "rsi_oversold"
    assert entry.stop_loss == Decimal("8.55") and entry.take_profit == Decimal("9.90")
    # Pinned rule: a long exits when RSI >= exit_level. The brief's literal series
    # [10,11,10,10,9,8] yields RSI ~7.14 (still oversold) and therefore HOLDs per the
    # pinned rule; see test_rsi_long_holds_while_rsi_remains_below_exit_level.
    # A bar at 10 lifts RSI to ~64.29 (>= 50) and triggers the exit.
    ex = long_s.on_bar(
        StrategyContext(
            instrument=None,
            bars=_bars([10, 11, 10, 10, 9, 10]),
            position=PositionState(quantity=Decimal("1"), avg_price=Decimal("9"), bars_held=1),
            params=long_s.params,
        )
    )
    assert ex.signal_type is SignalType.EXIT and ex.reason.code == "rsi_exit"
    short_s = RsiReversionStrategy(
        RsiReversionParams(period=2, overbought=70.0, exit_level=50.0, allow_short=True)
    )
    sh = short_s.on_bar(
        StrategyContext(instrument=None, bars=_bars([10, 9, 10, 10, 11]), position=None, params=short_s.params)
    )
    assert sh.signal_type is SignalType.ENTER_SHORT and sh.reason.code == "rsi_overbought"


def test_rsi_long_holds_while_rsi_remains_below_exit_level():
    long_s = RsiReversionStrategy(RsiReversionParams(period=2, oversold=30.0, exit_level=50.0))
    # RSI ~7.14 at the last bar: below exit_level (50), so the long is held.
    d = long_s.on_bar(
        StrategyContext(
            instrument=None,
            bars=_bars([10, 11, 10, 10, 9, 8]),
            position=PositionState(quantity=Decimal("1"), avg_price=Decimal("9"), bars_held=1),
            params=long_s.params,
        )
    )
    assert d.signal_type is SignalType.HOLD and d.reason.code == "no_signal"


def test_rsi_short_entry_targets_and_exit():
    short_s = RsiReversionStrategy(
        RsiReversionParams(period=2, overbought=70.0, exit_level=50.0, allow_short=True)
    )
    sh = short_s.on_bar(
        StrategyContext(instrument=None, bars=_bars([10, 9, 10, 10, 11]), position=None, params=short_s.params)
    )
    assert sh.signal_type is SignalType.ENTER_SHORT and sh.reason.code == "rsi_overbought"
    # close=11: stop = 11 * 1.05 = 11.55, take = 11 * 0.90 = 9.90
    assert sh.stop_loss == Decimal("11.55") and sh.take_profit == Decimal("9.90")
    assert sh.stop_loss.as_tuple().exponent == -8
    assert sh.take_profit.as_tuple().exponent == -8
    assert sh.reason.message.strip() != ""
    assert sh.reason.values["rsi"] == pytest.approx(83.333333, rel=1e-5)
    # Adding a bar at 10 drops RSI to ~35.71 (<= 50) -> short exit.
    ex = short_s.on_bar(
        StrategyContext(
            instrument=None,
            bars=_bars([10, 9, 10, 10, 11, 10]),
            position=PositionState(quantity=Decimal("-1"), avg_price=Decimal("11"), bars_held=1),
            params=short_s.params,
        )
    )
    assert ex.signal_type is SignalType.EXIT and ex.reason.code == "rsi_exit"


def test_rsi_short_requires_allow_short():
    s = RsiReversionStrategy(RsiReversionParams(period=2, overbought=70.0, exit_level=50.0))
    d = s.on_bar(
        StrategyContext(instrument=None, bars=_bars([10, 9, 10, 10, 11]), position=None, params=s.params)
    )
    assert d.signal_type is SignalType.HOLD and d.reason.code == "no_signal"


def test_rsi_entry_requires_fresh_cross_below_oversold():
    s = RsiReversionStrategy(RsiReversionParams(period=2, oversold=30.0, exit_level=50.0))
    # Previous RSI is already below oversold (~16.67), so no fresh crossing occurs.
    d = s.on_bar(
        StrategyContext(instrument=None, bars=_bars([10, 11, 10, 10, 9, 8]), position=None, params=s.params)
    )
    assert d.signal_type is SignalType.HOLD and d.reason.code == "no_signal"


def test_rsi_long_entry_carries_reason_metadata_and_quantized_targets():
    s = RsiReversionStrategy(RsiReversionParams(period=2, oversold=30.0, exit_level=50.0))
    d = s.on_bar(
        StrategyContext(instrument=None, bars=_bars([10, 11, 10, 10, 9]), position=None, params=s.params)
    )
    assert d.signal_type is SignalType.ENTER_LONG
    assert d.stop_loss == Decimal("8.55")
    assert d.take_profit == Decimal("9.90")
    assert d.stop_loss.as_tuple().exponent == -8
    assert d.take_profit.as_tuple().exponent == -8
    assert d.reason.message.strip() != ""
    assert d.reason.values["close"] == 9.0
    assert d.reason.values["rsi"] == pytest.approx(16.666667, rel=1e-5)


def test_rsi_insufficient_history():
    s = RsiReversionStrategy(RsiReversionParams(period=2))
    for closes in ([], [10], [10, 11], [10, 11, 10]):
        d = s.on_bar(
            StrategyContext(instrument=None, bars=_bars(closes), position=None, params=s.params)
        )
        assert d.signal_type is SignalType.HOLD and d.reason.code == "insufficient_history"


def test_rsi_params_defaults_and_validation():
    p = RsiReversionParams()
    assert (
        p.period,
        p.oversold,
        p.overbought,
        p.exit_level,
        p.stop_loss_pct,
        p.take_profit_pct,
        p.allow_short,
    ) == (14, 30.0, 70.0, 50.0, 0.05, 0.10, False)
    valid = RsiReversionParams(
        period=1, oversold=10.0, exit_level=20.0, overbought=30.0, allow_short=True
    )
    assert valid.allow_short is True
    bad: list[dict[str, object]] = [
        {"period": 0},
        {"oversold": 50.0, "exit_level": 50.0},
        {"oversold": 50.0, "exit_level": 40.0},
        {"exit_level": 70.0},
        {"overbought": 100.0},
        {"oversold": 0.0},
        {"oversold": -1.0},
        {"oversold": float("nan")},
        {"oversold": float("inf")},
        {"stop_loss_pct": 0.0},
        {"stop_loss_pct": -0.01},
        {"stop_loss_pct": float("nan")},
        {"take_profit_pct": 0.0},
        {"take_profit_pct": float("inf")},
        {"unknown": 1},
    ]
    for kwargs in bad:
        with pytest.raises(ValidationError):
            RsiReversionParams(**kwargs)


def test_rsi_metadata():
    s = RsiReversionStrategy()
    assert RsiReversionStrategy.name == "rsi_reversion"
    assert (
        RsiReversionStrategy.title_pt
        == "RSI Mean Reversion with Fixed Targets (Reversão ao RSI com Alvos Fixos)"
    )
    assert RsiReversionStrategy.description_pt.strip() != ""
    assert isinstance(s.params, RsiReversionParams)
    assert s.required_indicators() == ("rsi",)
