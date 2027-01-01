import math
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from marketlab.analysis.metrics import (
    Drawdown,
    annualized_volatility,
    cagr,
    max_drawdown,
    profit_factor,
    sharpe_ratio,
    sortino_ratio,
    total_return,
    win_rate,
)


def test_returns_and_drawdown():
    assert total_return(100, 110) == pytest.approx(0.1)
    assert cagr(
        100,
        121,
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2026, 1, 1, tzinfo=UTC),
    ) == pytest.approx(0.1, rel=1e-3)
    dd = max_drawdown(pd.Series([100.0, 120.0, 90.0, 100.0]))
    assert (
        dd.max_drawdown == pytest.approx(0.25)
        and dd.peak_index == 1
        and dd.trough_index == 2
        and dd.recovery_index is None
    )


def test_risk_ratios_and_trade_stats():
    r = pd.Series([0.01, -0.01, 0.02])
    assert annualized_volatility(r) == pytest.approx(r.std(ddof=1) * (252**0.5))
    assert sharpe_ratio(r) is not None and sortino_ratio(pd.Series([0.01, 0.02])) is None
    assert win_rate([10, -5, 10]) == pytest.approx(2 / 3)
    assert profit_factor([10, -5, 10]) == pytest.approx(4.0)
    assert profit_factor([]) is None and profit_factor([5, 5]) is None


def test_total_return_edges():
    assert total_return(100.0, 50.0) == pytest.approx(-0.5)
    assert total_return(100.0, 100.0) == 0.0
    with pytest.raises(ValueError):
        total_return(0.0, 10.0)
    with pytest.raises(ValueError):
        total_return(float("nan"), 10.0)
    with pytest.raises(ValueError):
        total_return(100.0, float("inf"))


def test_cagr_formula_and_edges():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = datetime(2025, 1, 1, tzinfo=UTC)  # 366 days (2024 is a leap year)
    assert cagr(100.0, 110.0, start, end, days_per_year=366.0) == pytest.approx(0.1, rel=1e-9)
    assert cagr(100.0, 110.0, start, end, days_per_year=365.0) == pytest.approx(
        1.1 ** (365.0 / 366.0) - 1.0
    )
    assert cagr(121.0, 100.0, start, end, days_per_year=366.0) == pytest.approx(
        (100.0 / 121.0) - 1.0, rel=1e-9
    )
    assert cagr(100.0, 121.0, start, start) is None
    assert cagr(100.0, 121.0, end, start) is None
    assert cagr(0.0, 121.0, start, end) is None
    assert cagr(100.0, 0.0, start, end) is None
    assert cagr(100.0, -1.0, start, end) is None
    assert cagr(float("nan"), 121.0, start, end) is None
    assert cagr(100.0, float("inf"), start, end) is None
    with pytest.raises(ValueError):
        cagr(100.0, 121.0, start, end, days_per_year=0.0)
    with pytest.raises(ValueError):
        cagr(100.0, 121.0, start, end, days_per_year=-365.0)
    with pytest.raises(ValueError):
        cagr(100.0, 121.0, start, end, days_per_year=float("nan"))


def test_annualized_volatility_edges():
    r = pd.Series([0.01, -0.01, 0.02])
    assert annualized_volatility(r, periods_per_year=1) == pytest.approx(r.std(ddof=1))
    assert annualized_volatility(pd.Series([0.01]), periods_per_year=252) is None
    assert annualized_volatility(pd.Series([], dtype=float), periods_per_year=252) is None
    assert annualized_volatility(pd.Series([0.01, 0.01, 0.01]), periods_per_year=252) is None
    assert annualized_volatility(pd.Series([0.01, np.nan]), periods_per_year=252) is None
    for bad in (0, -1, 1.5, True):
        with pytest.raises(ValueError):
            annualized_volatility(r, periods_per_year=bad)  # type: ignore[arg-type]


def test_sharpe_ratio_formula_and_edges():
    r = pd.Series([0.01, -0.01, 0.02])
    rf = 0.06
    ppp = 12
    expected = ((r.mean() - rf / ppp) / r.std(ddof=1)) * math.sqrt(ppp)
    assert sharpe_ratio(r, risk_free_annual=rf, periods_per_year=ppp) == pytest.approx(expected)
    assert sharpe_ratio(r, periods_per_year=1) == pytest.approx(r.mean() / r.std(ddof=1))
    assert sharpe_ratio(pd.Series([0.01]), periods_per_year=252) is None
    assert sharpe_ratio(pd.Series([0.01, 0.01]), periods_per_year=252) is None
    assert sharpe_ratio(pd.Series([0.01, np.nan]), periods_per_year=252) is None
    with pytest.raises(ValueError):
        sharpe_ratio(r, periods_per_year=0)
    with pytest.raises(ValueError):
        sharpe_ratio(r, risk_free_annual=float("nan"))


def test_sortino_ratio_formula_and_edges():
    r = pd.Series([0.02, -0.01, 0.03])
    ppp = 252
    downside = math.sqrt((0.0 + 0.0001 + 0.0) / 3)
    expected = (r.mean() / downside) * math.sqrt(ppp)
    assert sortino_ratio(r, periods_per_year=ppp) == pytest.approx(expected)
    rf = 0.12
    excess = r - rf / 12
    downside_rf = math.sqrt((excess.clip(upper=0.0) ** 2).mean())
    expected_rf = (excess.mean() / downside_rf) * math.sqrt(12)
    assert sortino_ratio(r, risk_free_annual=rf, periods_per_year=12) == pytest.approx(
        expected_rf
    )
    assert sortino_ratio(pd.Series([0.01, 0.02])) is None
    assert sortino_ratio(pd.Series([0.01])) is None
    assert sortino_ratio(pd.Series([0.01, np.nan, -0.01])) is None
    with pytest.raises(ValueError):
        sortino_ratio(r, periods_per_year=0)


def test_max_drawdown_recovery_and_edges():
    dd = max_drawdown(pd.Series([100.0, 120.0, 90.0, 120.0]))
    assert dd.max_drawdown == pytest.approx(0.25)
    assert dd.peak_index == 1 and dd.trough_index == 2 and dd.recovery_index == 3

    assert max_drawdown(pd.Series([], dtype=float)) == Drawdown(0.0, 0, 0, None)
    assert max_drawdown(pd.Series([100.0])) == Drawdown(0.0, 0, 0, None)
    assert max_drawdown(pd.Series([100.0, 110.0, 120.0])) == Drawdown(0.0, 0, 0, None)

    # Positional indices are reported even with a non-default series index.
    dates = pd.date_range("2024-01-01", periods=4, freq="D", tz="UTC")
    indexed = max_drawdown(pd.Series([100.0, 120.0, 90.0, 120.0], index=dates))
    assert indexed.max_drawdown == pytest.approx(0.25)
    assert (
        indexed.peak_index == 1
        and indexed.trough_index == 2
        and indexed.recovery_index == 3
    )

    # The deepest drawdown wins, and recovery is measured against its peak.
    deep = max_drawdown(pd.Series([100.0, 120.0, 90.0, 130.0, 80.0, 125.0, 131.0]))
    assert deep.max_drawdown == pytest.approx(50.0 / 130.0)
    assert deep.peak_index == 3 and deep.trough_index == 4 and deep.recovery_index == 6

    # Ties keep the earliest occurrence.
    tie = max_drawdown(pd.Series([100.0, 50.0, 100.0, 50.0]))
    assert tie.max_drawdown == pytest.approx(0.5)
    assert tie.peak_index == 0 and tie.trough_index == 1 and tie.recovery_index == 2

    with pytest.raises(ValueError):
        max_drawdown(pd.Series([100.0, float("nan"), 90.0]))


def test_drawdown_is_frozen():
    dd = Drawdown(0.1, 1, 2, None)
    with pytest.raises(FrozenInstanceError):
        dd.max_drawdown = 0.2  # type: ignore[misc]


def test_win_rate_edges():
    assert win_rate([]) is None
    assert win_rate((10, -5, 10)) == pytest.approx(2 / 3)
    assert win_rate([5, 4]) == 1.0
    assert win_rate([-5, -4]) == 0.0
    assert win_rate([0, -5, 5]) == pytest.approx(1 / 3)


def test_profit_factor_edges():
    assert profit_factor([10, -5, 10]) == pytest.approx(4.0)
    assert profit_factor([]) is None
    assert profit_factor([5, 5]) is None
    assert profit_factor([0.0]) is None
    assert profit_factor([-5, -5]) == 0.0
    assert profit_factor((10, 0, -10)) == pytest.approx(1.0)
