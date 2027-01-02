"""Backtest performance report: metrics, benchmarks and methodology notes.

Monetary aggregates (costs, realized P&L, benchmark final values) are built
with exact :class:`~decimal.Decimal` sums. Return, risk and ratio metrics use
binary floating point via :mod:`marketlab.analysis.metrics` and are therefore
approximate; compare them with tolerances.

Conventions:

* ``total_return`` is ``final / initial - 1`` where ``initial`` and ``final``
  are the first and last equity amounts. When ``initial <= 0`` the ratio is
  undefined and the report uses ``0.0``.
* ``buy_and_hold`` uses the first and last ``EquityPoint.close``; a non-positive
  first close yields a ``0.0`` return and an unchanged final value.
* ``benchmark_equity`` is reindexed onto the equity timestamps with forward
  fill. Timezone-aware indexes are converted to UTC first and NaNs (including
  leading NaNs before the first benchmark observation) are dropped. Fewer
  than two valid points yields ``benchmark=None``. A non-positive or non-finite
  first/last benchmark value yields a ``0.0`` return and unchanged final value.
* Empty equity curves are handled defensively with zeroed metrics and ``None``
  ratios (the engine itself rejects empty data).
* Methodology notes are always non-empty and written in English, preserving
  important Brazilian Portuguese terms in parentheses.
"""

from __future__ import annotations

import math
from decimal import Decimal

import pandas as pd
from pydantic import BaseModel, ConfigDict

from marketlab.analysis import metrics
from marketlab.backtest.models import BacktestResult
from marketlab.domain.money import Money


class PerformanceMetrics(BaseModel):
    """Approximate return/risk metrics plus exact monetary totals."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    total_return: float
    cagr: float | None
    volatility: float | None
    sharpe: float | None
    sortino: float | None
    max_drawdown: float
    trades: int
    win_rate: float | None
    profit_factor: float | None
    total_costs: Money
    realized_pnl: Money
    exposure: float
    turnover: float


class BenchmarkComparison(BaseModel):
    """Benchmark simple return scaled to the portfolio's initial equity."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    total_return: float
    final_value: Money


class BacktestReport(BaseModel):
    """Immutable report combining a backtest result with metrics and context."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    result: BacktestResult
    metrics: PerformanceMetrics
    buy_and_hold: BenchmarkComparison
    benchmark: BenchmarkComparison | None
    methodology_notes: list[str]


def _validate_periods_per_year(periods_per_year: int) -> None:
    if isinstance(periods_per_year, bool) or not isinstance(periods_per_year, int):
        raise ValueError(f"periods_per_year must be an integer >= 1, got {periods_per_year!r}")
    if periods_per_year < 1:
        raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year!r}")


def _price_return(first: Decimal, last: Decimal) -> tuple[Decimal, float]:
    """Return ``(decimal_return, float_return)``; non-positive/non-finite is 0."""
    if not (first.is_finite() and last.is_finite()) or first <= 0:
        return Decimal("0"), 0.0
    ret = last / first - Decimal("1")
    return ret, float(ret)


def _align_benchmark(series: pd.Series, equity_index: pd.DatetimeIndex) -> pd.Series:
    """Forward-fill ``series`` onto ``equity_index`` and drop leading/missing NaNs."""
    aligned_series = series.copy()
    index = pd.DatetimeIndex(aligned_series.index)
    if index.tz is None:
        index = index.tz_localize("UTC")
    else:
        index = index.tz_convert("UTC")
    aligned_series.index = index
    aligned_series = aligned_series[~aligned_series.index.duplicated(keep="last")]
    aligned_series = aligned_series.sort_index(kind="mergesort")
    aligned = aligned_series.reindex(equity_index, method="ffill")
    return aligned.dropna()


def _methodology_notes(
    result: BacktestResult, *, corporate_actions_unavailable: bool = False
) -> list[str]:
    model = result.cost_model
    notes = [
        (
            "Execution: decisions made at the bar close are executed at the next "
            "bar's open (next-bar-open), without look-ahead; the last bar's decision "
            "is discarded."
        ),
        (
            "Intrabar stops (stops): stop-loss (stop de perda) and take-profit "
            "(alvo de lucro) are evaluated against the bar, with stop-wins-on-tie "
            "(the stop wins when both trigger on the same bar) and gap-at-open "
            "(gaps execute at the opening price)."
        ),
        (
            f"Cost model: id={model.model_id!r}, source={model.source!r}, "
            f"effective date={model.effective_date.isoformat()}; commission "
            "(corretagem), exchange fees (emolumentos) and slippage are explicit in "
            "the model."
        ),
        (
            "Income and prices: dividends (dividendos) are credited to cash, splits "
            "(desdobramentos) adjust quantity and average price, and execution prices "
            "are RAW (unadjusted)."
        ),
    ]
    if result.cost_is_default:
        notes.append(
            "Warning: the default (fallback) cost model was used; replace it with "
            "verified broker/venue costs before drawing conclusions."
        )
    else:
        notes.append(
            "Instrument-specific cost model (not a generic contingency model)."
        )
    if corporate_actions_unavailable:
        notes.append(
            "Corporate actions (proventos e desdobramentos) unavailable from the "
            "provider: the result is price-return only (retorno apenas de preço); "
            "dividends (dividendos) and splits (desdobramentos) may be missing from "
            "the calculation."
        )
    notes.append(
        "Limitations: taxes (impostos) and levies are not modeled; there is "
        "survivorship bias (viés de sobrevivência) because the universe uses "
        "currently listed instruments; floating-point return and risk metrics are "
        "approximate; past performance does not guarantee future results."
    )
    return notes


def build_backtest_report(
    result: BacktestResult,
    *,
    benchmark_equity: pd.Series | None = None,
    benchmark_name: str | None = None,
    periods_per_year: int = 252,
    corporate_actions_unavailable: bool = False,
) -> BacktestReport:
    """Build an immutable report from a backtest result.

    ``benchmark_equity`` is optional and may use timestamps that do not match
    the equity curve; it is forward-filled onto the equity timestamps before
    its first/last values are compared. ``periods_per_year`` must be an
    integer >= 1 and controls the annualization of volatility and ratios.
    When ``corporate_actions_unavailable`` is true, a methodology note labels
    the result as price-return only.
    """
    _validate_periods_per_year(periods_per_year)
    curve = result.equity_curve
    currency = result.initial_cash.currency
    zero = Money(Decimal("0"), currency)
    equity: pd.Series[float]

    if curve:
        initial_amount = curve[0].equity.amount
        equity_index = pd.DatetimeIndex([point.timestamp for point in curve])
        equity = pd.Series(
            [float(point.equity.amount) for point in curve],
            index=equity_index,
            dtype=float,
        )
        initial = float(curve[0].equity.amount)
        final = float(curve[-1].equity.amount)
        total_return = float(final / initial - 1.0) if initial > 0 else 0.0
        cagr = metrics.cagr(initial, final, curve[0].timestamp, curve[-1].timestamp)
        returns = equity.pct_change().dropna()
        volatility = metrics.annualized_volatility(returns, periods_per_year)
        sharpe = metrics.sharpe_ratio(returns, periods_per_year=periods_per_year)
        sortino = metrics.sortino_ratio(returns, periods_per_year=periods_per_year)
        max_drawdown = metrics.max_drawdown(equity).max_drawdown
        exposure = sum(1 for point in curve if point.position_quantity != 0) / len(curve)
    else:
        initial_amount = result.initial_cash.amount
        equity_index = pd.DatetimeIndex([])
        equity = pd.Series(index=equity_index, dtype=float)
        total_return = 0.0
        cagr = None
        volatility = None
        sharpe = None
        sortino = None
        max_drawdown = 0.0
        exposure = 0.0

    pnls = [float(trade.pnl.amount) for trade in result.trades]
    trades = len(result.trades)
    win_rate = metrics.win_rate(pnls)
    profit_factor = metrics.profit_factor(pnls)

    total_costs = zero
    for fill in result.fills:
        total_costs = total_costs + fill.costs.cash_costs

    realized_pnl = zero
    for trade in result.trades:
        realized_pnl = realized_pnl + trade.pnl

    turnover = 0.0
    if result.fills and curve:
        mean_equity = float(equity.mean())
        if math.isfinite(mean_equity) and mean_equity > 0:
            notional = sum(
                (abs(fill.quantity * fill.price) for fill in result.fills),
                Decimal("0"),
            )
            turnover = float(notional) / mean_equity

    if curve:
        bh_ret_dec, bh_ret = _price_return(curve[0].close, curve[-1].close)
    else:
        bh_ret_dec, bh_ret = Decimal("0"), 0.0
    buy_and_hold = BenchmarkComparison(
        name="Buy and hold (instrument)",
        total_return=bh_ret,
        final_value=Money(initial_amount * (Decimal("1") + bh_ret_dec), currency),
    )

    benchmark: BenchmarkComparison | None = None
    if benchmark_equity is not None and curve:
        aligned = _align_benchmark(benchmark_equity, equity_index)
        if len(aligned) >= 2:
            first_value = Decimal(str(float(aligned.iloc[0])))
            last_value = Decimal(str(float(aligned.iloc[-1])))
            bench_ret_dec, bench_ret = _price_return(first_value, last_value)
            benchmark = BenchmarkComparison(
                name=benchmark_name or "benchmark",
                total_return=bench_ret,
                final_value=Money(
                    initial_amount * (Decimal("1") + bench_ret_dec), currency
                ),
            )

    return BacktestReport(
        result=result,
        metrics=PerformanceMetrics(
            total_return=total_return,
            cagr=cagr,
            volatility=volatility,
            sharpe=sharpe,
            sortino=sortino,
            max_drawdown=max_drawdown,
            trades=trades,
            win_rate=win_rate,
            profit_factor=profit_factor,
            total_costs=total_costs,
            realized_pnl=realized_pnl,
            exposure=exposure,
            turnover=turnover,
        ),
        buy_and_hold=buy_and_hold,
        benchmark=benchmark,
        methodology_notes=_methodology_notes(
            result, corporate_actions_unavailable=corporate_actions_unavailable
        ),
    )
