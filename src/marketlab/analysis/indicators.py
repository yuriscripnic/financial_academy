"""Technical indicators computed with pure pandas/NumPy.

All indicators are deterministic pure functions over pandas Series. They
preserve the input index and return floating-point approximations (not exact
decimal arithmetic), so values may carry floating-point rounding error.

Warm-up behaviour follows each indicator's definition:

* ``sma`` and ``bollinger_bands`` need ``period`` bars; earlier values are NaN.
* ``ema`` is seeded with the first observation (``adjust=False``), so there is
  no NaN warm-up and early values depend on where the series starts.
* ``rsi`` and ``atr`` use Wilder smoothing seeded at index ``period`` with the
  mean of the first ``period`` changes/true ranges (``period + 1`` bars).
* ``macd`` is built from ``ema``, so it has no NaN warm-up.
* ``obv`` starts at 0 and needs at least one bar.
* ``vwap`` accumulates from the first bar of each session group and yields
  NaN where the cumulative volume is zero.

When the input is too short for the requested warm-up, the result is an
all-NaN Series with the same index (``ema`` and ``obv`` remain defined).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


def _validate_period(period: int, name: str = "period") -> None:
    if isinstance(period, bool) or not isinstance(period, int):
        raise ValueError(f"{name} must be an integer >= 1, got {period!r}")
    if period < 1:
        raise ValueError(f"{name} must be >= 1, got {period!r}")


def _validate_positive(value: float, name: str) -> None:
    if not (value > 0):
        raise ValueError(f"{name} must be > 0, got {value!r}")


@dataclass(frozen=True)
class MACDResult:
    """MACD line, signal line and histogram, all as float Series."""

    macd: pd.Series
    signal: pd.Series
    hist: pd.Series


@dataclass(frozen=True)
class BollingerResult:
    """Bollinger Bands (upper, middle, lower) as float Series."""

    upper: pd.Series
    middle: pd.Series
    lower: pd.Series


def sma(close: pd.Series, period: int) -> pd.Series:
    """Simple moving average over ``period`` bars.

    ``SMA_t = mean(close[t-period+1 : t+1])``. The first ``period - 1`` values
    are NaN. Preserves the input index.
    """
    _validate_period(period)
    values = close.astype(float)
    return values.rolling(window=period, min_periods=period).mean().rename("sma")


def ema(close: pd.Series, period: int) -> pd.Series:
    """Exponential moving average with ``adjust=False``, seeded at first value.

    ``alpha = 2 / (period + 1)``; ``EMA_0 = close_0``;
    ``EMA_t = alpha * close_t + (1 - alpha) * EMA_{t-1}``.
    """
    _validate_period(period)
    values = close.astype(float)
    return values.ewm(span=period, adjust=False, min_periods=1).mean().rename("ema")


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Relative Strength Index using Wilder smoothing.

    Price changes ``delta_t = close_t - close_{t-1}``. The initial average
    gain/loss at index ``period`` is the simple mean of the ``period`` changes
    ``delta_1 .. delta_period``; subsequent values use
    ``avg_t = (avg_{t-1} * (period - 1) + current_t) / period``.
    ``RSI = 100 - 100 / (1 + avg_gain / avg_loss)``; when ``avg_loss == 0`` the
    result is 100 if ``avg_gain > 0`` else 50. First value at index ``period``;
    earlier values are NaN. Preserves the input index.
    """
    _validate_period(period)
    values = close.astype(float)
    result = pd.Series(np.nan, index=values.index, dtype=float, name="rsi")
    if len(values) <= period:
        return result

    delta = values.diff()
    gains = delta.clip(lower=0.0)
    losses = (-delta).clip(lower=0.0)

    avg_gain = float(gains.iloc[1 : period + 1].mean())
    avg_loss = float(losses.iloc[1 : period + 1].mean())

    for position in range(period, len(values)):
        if position > period:
            avg_gain = (avg_gain * (period - 1) + float(gains.iloc[position])) / period
            avg_loss = (avg_loss * (period - 1) + float(losses.iloc[position])) / period
        if avg_loss == 0.0:
            result.iloc[position] = 100.0 if avg_gain > 0.0 else 50.0
        else:
            rs = avg_gain / avg_loss
            result.iloc[position] = 100.0 - 100.0 / (1.0 + rs)
    return result


def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Average True Range using Wilder smoothing.

    ``TR_t = max(high_t - low_t, |high_t - close_{t-1}|, |low_t - close_{t-1}|)``
    for ``t >= 1``; the seed bar ``t = 0`` has ``TR = NaN``. The first ATR at
    index ``period`` is the mean of ``TR_1 .. TR_period``; later values use
    ``ATR_t = (ATR_{t-1} * (period - 1) + TR_t) / period``. Earlier values are
    NaN. Preserves the input index.
    """
    _validate_period(period)
    high_values = high.astype(float)
    low_values = low.astype(float)
    close_values = close.astype(float)

    prev_close = close_values.shift(1)
    true_range = pd.concat(
        [
            high_values - low_values,
            (high_values - prev_close).abs(),
            (low_values - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1, skipna=False)
    # The seed bar has no previous close, hence no true range.
    true_range = true_range.copy()
    if len(true_range) > 0:
        true_range.iloc[0] = np.nan

    result = pd.Series(np.nan, index=close_values.index, dtype=float, name="atr")
    if len(close_values) <= period:
        return result

    current = float(true_range.iloc[1 : period + 1].mean())
    result.iloc[period] = current
    for position in range(period + 1, len(close_values)):
        current = (current * (period - 1) + float(true_range.iloc[position])) / period
        result.iloc[position] = current
    return result


def macd(
    close: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> MACDResult:
    """Moving Average Convergence Divergence.

    ``MACD = EMA(close, fast) - EMA(close, slow)``;
    ``signal = EMA(MACD, signal)``; ``hist = MACD - signal``. All EMAs use
    ``adjust=False`` seeded at the first value, so no NaN warm-up appears.
    Requires ``fast < slow``. Preserves the input index.
    """
    _validate_period(fast, "fast")
    _validate_period(slow, "slow")
    _validate_period(signal, "signal")
    if fast >= slow:
        raise ValueError(f"fast must be < slow, got fast={fast}, slow={slow}")

    macd_line = (ema(close, fast) - ema(close, slow)).rename("macd")
    signal_line = ema(macd_line, signal).rename("signal")
    histogram = (macd_line - signal_line).rename("hist")
    return MACDResult(macd=macd_line, signal=signal_line, hist=histogram)


def bollinger_bands(
    close: pd.Series,
    period: int = 20,
    num_std: float = 2.0,
) -> BollingerResult:
    """Bollinger Bands around an SMA with population standard deviation.

    ``middle = SMA(close, period)``;
    ``std = rolling_std(close, period, ddof=0)``;
    ``upper = middle + num_std * std``; ``lower = middle - num_std * std``.
    The first ``period - 1`` values are NaN. Preserves the input index.
    """
    _validate_period(period)
    _validate_positive(num_std, "num_std")
    values = close.astype(float)
    middle = sma(values, period).rename("middle")
    std = values.rolling(window=period, min_periods=period).std(ddof=0)
    upper = (middle + num_std * std).rename("upper")
    lower = (middle - num_std * std).rename("lower")
    return BollingerResult(upper=upper, middle=middle, lower=lower)


def obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    """On-Balance Volume starting at 0.

    ``OBV_0 = 0``; for ``t >= 1``: add ``volume_t`` if ``close_t > close_{t-1}``,
    subtract ``volume_t`` if ``close_t < close_{t-1}``, unchanged if equal.
    Preserves the input index.
    """
    close_values = close.astype(float)
    volume_values = volume.astype(float)
    direction: pd.Series = np.sign(close_values.diff()).fillna(0.0)
    result: pd.Series = (volume_values * direction).fillna(0.0).cumsum().rename("obv")
    return result


def vwap(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    volume: pd.Series,
    sessions: pd.Series | None = None,
) -> pd.Series:
    """Volume-Weighted Average Price, cumulative and reset per session group.

    ``typical = (high + low + close) / 3``;
    ``VWAP = cumsum(typical * volume) / cumsum(volume)`` grouped by
    ``sessions`` (a single group over the whole series when ``sessions`` is
    None). Preserves the input index.
    """
    high_values = high.astype(float)
    low_values = low.astype(float)
    close_values = close.astype(float)
    volume_values = volume.astype(float)

    typical = (high_values + low_values + close_values) / 3.0
    typical_volume = typical * volume_values

    if sessions is None:
        cumulative_tv = typical_volume.cumsum()
        cumulative_volume = volume_values.cumsum()
    else:
        if not sessions.index.equals(close_values.index):
            raise ValueError("sessions must share the same index as the price series")
        cumulative_tv = typical_volume.groupby(sessions, sort=False).cumsum()
        cumulative_volume = volume_values.groupby(sessions, sort=False).cumsum()

    return (cumulative_tv / cumulative_volume).rename("vwap")
