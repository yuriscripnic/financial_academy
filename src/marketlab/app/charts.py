"""Plotly chart builders for prices and equity curves.

Charts only display data handed to them: empty inputs return an empty
``Figure`` rather than placeholder points.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

import pandas as pd
import plotly.graph_objects as go  # type: ignore[import-untyped]

from marketlab.domain.execution import EquityPoint
from marketlab.domain.market_data import Bar


def _series_x(series: pd.Series, fallback_times: list[datetime]) -> list[object]:
    if isinstance(series.index, pd.DatetimeIndex):
        return list(series.index)
    if len(series) == len(fallback_times):
        return list(fallback_times)
    return list(series.index)


def price_chart(
    bars: Sequence[Bar],
    overlays: dict[str, pd.Series] | None = None,
    title: str = "",
) -> go.Figure:
    """Build a candlestick price chart with optional overlay line traces."""
    if not bars:
        return go.Figure()

    times = [bar.open_time for bar in bars]
    figure = go.Figure()
    figure.add_trace(
        go.Candlestick(
            x=times,
            open=[float(bar.open) for bar in bars],
            high=[float(bar.high) for bar in bars],
            low=[float(bar.low) for bar in bars],
            close=[float(bar.close) for bar in bars],
            name="OHLC",
        )
    )
    for name, series in (overlays or {}).items():
        figure.add_trace(
            go.Scatter(
                x=_series_x(series, times),
                y=[float(value) for value in series.tolist()],
                mode="lines",
                name=name,
            )
        )
    figure.update_layout(
        title=title,
        xaxis_title="Date (UTC)",
        yaxis_title="Price (Preço)",
        xaxis_rangeslider_visible=False,
        template="plotly_white",
    )
    return figure


def equity_chart(
    equity_curve: Sequence[EquityPoint],
    benchmark: pd.Series | None = None,
) -> go.Figure:
    """Build an equity-curve line chart with an optional benchmark trace."""
    if not equity_curve:
        return go.Figure()

    times = [point.timestamp for point in equity_curve]
    figure = go.Figure()
    figure.add_trace(
        go.Scatter(
            x=times,
            y=[float(point.equity.amount) for point in equity_curve],
            mode="lines",
            name="Equity (Patrimônio)",
        )
    )
    if benchmark is not None:
        figure.add_trace(
            go.Scatter(
                x=_series_x(benchmark, times),
                y=[float(value) for value in benchmark.tolist()],
                mode="lines",
                name="Benchmark (Referência)",
            )
        )
    figure.update_layout(
        title="Equity curve (Curva de patrimônio)",
        xaxis_title="Date (UTC)",
        yaxis_title="Equity (Patrimônio)",
        template="plotly_white",
    )
    return figure
