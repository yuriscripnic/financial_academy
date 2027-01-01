"""Performance metrics for equity curves, return series and trade lists.

All functions are deterministic pure functions built on binary floating-point
arithmetic (not exact decimals), so results are approximations that may carry
rounding error; compare with tolerances rather than exact equality.

Conventions and edge cases:

* ``total_return`` requires finite inputs and a non-zero ``start_value``;
  otherwise it raises ``ValueError``.
* ``cagr`` returns ``None`` when ``end <= start``, when a value is non-positive
  or non-finite, so growth is undefined. Elapsed time is calendar days,
  ``(end - start).total_seconds() / 86400`` (leap days included).
  ``days_per_year`` must be finite and > 0 (``ValueError`` otherwise).
* Return-series metrics (``annualized_volatility``, ``sharpe_ratio``,
  ``sortino_ratio``) require ``periods_per_year >= 1`` (``ValueError``
  otherwise), use sample standard deviation (``ddof=1``), and return ``None``
  when fewer than two observations exist, when any observation is non-finite,
  or when the dispersion denominator is zero.
* ``sharpe_ratio`` uses ``((mean(r) - rf/ppp) / std(ddof=1)) * sqrt(ppp)``.
* ``sortino_ratio`` subtracts ``rf/ppp`` from every return and uses the
  downside deviation ``sqrt(mean(min(excess, 0)^2))`` over *all* observations
  as its denominator; it returns ``None`` when no downside exists.
* ``max_drawdown`` returns a positive fraction (``0.25`` means 25%).
  ``peak_index``, ``trough_index`` and ``recovery_index`` are positional
  indices into the input series (``0..n-1``), independent of index labels.
  ``recovery_index`` is the first index after the trough whose equity is at
  least the peak value; it is ``None`` when there is no drawdown at all
  (``max_drawdown == 0``) or the peak is never regained. Empty or
  single-element series yield ``Drawdown(0.0, 0, 0, None)``; non-finite equity
  raises ``ValueError``; ties keep the earliest occurrence. A drawdown fraction
  is only measured from a positive running peak (non-positive equity levels
  contribute zero drawdown).
* ``win_rate`` counts ``pnl > 0`` (zero and NaN are not wins) and returns
  ``None`` for an empty sequence.
* ``profit_factor`` is ``sum(wins) / abs(sum(losses))``; it returns ``None``
  for an empty sequence or when there are no losses.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd


def _validate_periods_per_year(periods_per_year: int) -> None:
    if isinstance(periods_per_year, bool) or not isinstance(periods_per_year, int):
        raise ValueError(f"periods_per_year must be an integer >= 1, got {periods_per_year!r}")
    if periods_per_year < 1:
        raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year!r}")


def _validate_finite(value: float, name: str) -> None:
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value!r}")


def _return_values(returns: pd.Series) -> np.ndarray | None:
    values = returns.to_numpy(dtype=float)
    if values.size < 2 or not np.isfinite(values).all():
        return None
    return values


def total_return(start_value: float, end_value: float) -> float:
    """Simple return ``end_value / start_value - 1``."""
    _validate_finite(start_value, "start_value")
    _validate_finite(end_value, "end_value")
    if start_value == 0:
        raise ValueError("start_value must be non-zero")
    return float(end_value / start_value - 1.0)


def cagr(
    start_value: float,
    end_value: float,
    start: datetime,
    end: datetime,
    days_per_year: float = 365.25,
) -> float | None:
    """Compound annual growth rate, or ``None`` when undefined."""
    _validate_finite(days_per_year, "days_per_year")
    if days_per_year <= 0:
        raise ValueError(f"days_per_year must be > 0, got {days_per_year!r}")
    if not (math.isfinite(start_value) and math.isfinite(end_value)):
        return None
    if start_value <= 0 or end_value <= 0 or end <= start:
        return None
    days = (end - start).total_seconds() / 86400.0
    return float((end_value / start_value) ** (days_per_year / days) - 1.0)


def annualized_volatility(returns: pd.Series, periods_per_year: int = 252) -> float | None:
    """Annualized sample standard deviation of period returns."""
    _validate_periods_per_year(periods_per_year)
    values = _return_values(returns)
    if values is None:
        return None
    std = float(np.std(values, ddof=1))
    if std == 0.0 or not math.isfinite(std):
        return None
    return float(std * math.sqrt(periods_per_year))


def sharpe_ratio(
    returns: pd.Series,
    risk_free_annual: float = 0.0,
    periods_per_year: int = 252,
) -> float | None:
    """Annualized Sharpe ratio of period returns."""
    _validate_periods_per_year(periods_per_year)
    _validate_finite(risk_free_annual, "risk_free_annual")
    values = _return_values(returns)
    if values is None:
        return None
    std = float(np.std(values, ddof=1))
    if std == 0.0 or not math.isfinite(std):
        return None
    excess_mean = float(np.mean(values)) - risk_free_annual / periods_per_year
    return float((excess_mean / std) * math.sqrt(periods_per_year))


def sortino_ratio(
    returns: pd.Series,
    risk_free_annual: float = 0.0,
    periods_per_year: int = 252,
) -> float | None:
    """Annualized Sortino ratio using downside deviation over all observations."""
    _validate_periods_per_year(periods_per_year)
    _validate_finite(risk_free_annual, "risk_free_annual")
    values = _return_values(returns)
    if values is None:
        return None
    excess = values - risk_free_annual / periods_per_year
    downside = float(np.sqrt(np.mean(np.minimum(excess, 0.0) ** 2)))
    if downside == 0.0 or not math.isfinite(downside):
        return None
    return float((np.mean(excess) / downside) * math.sqrt(periods_per_year))


@dataclass(frozen=True)
class Drawdown:
    """Maximum drawdown of an equity curve with positional indices."""

    max_drawdown: float
    peak_index: int
    trough_index: int
    recovery_index: int | None


def max_drawdown(equity: pd.Series) -> Drawdown:
    """Maximum peak-to-trough decline as a positive fraction."""
    values = equity.to_numpy(dtype=float)
    if values.size == 0:
        return Drawdown(0.0, 0, 0, None)
    if not np.isfinite(values).all():
        raise ValueError("equity must contain only finite values")
    peak_value = float(values[0])
    peak_index = 0
    best_dd = 0.0
    best_peak_index = 0
    best_trough_index = 0
    best_peak_value = peak_value
    for index in range(1, values.size):
        value = float(values[index])
        if value > peak_value:
            peak_value = value
            peak_index = index
        elif peak_value > 0.0:
            drawdown = (peak_value - value) / peak_value
            if drawdown > best_dd:
                best_dd = drawdown
                best_peak_index = peak_index
                best_trough_index = index
                best_peak_value = peak_value
    recovery_index: int | None = None
    if best_dd > 0.0:
        for index in range(best_trough_index + 1, values.size):
            if float(values[index]) >= best_peak_value:
                recovery_index = index
                break
    return Drawdown(float(best_dd), best_peak_index, best_trough_index, recovery_index)


def win_rate(pnls: Sequence[float]) -> float | None:
    """Fraction of trades with positive P&L; ``None`` when empty."""
    trades = list(pnls)
    if not trades:
        return None
    wins = sum(1 for pnl in trades if pnl > 0)
    return float(wins / len(trades))


def profit_factor(pnls: Sequence[float]) -> float | None:
    """Gross wins divided by absolute gross losses; ``None`` if empty or no losses."""
    trades = list(pnls)
    if not trades:
        return None
    gross_wins = sum(pnl for pnl in trades if pnl > 0)
    gross_losses = -sum(pnl for pnl in trades if pnl < 0)
    if gross_losses == 0:
        return None
    return float(gross_wins / gross_losses)
