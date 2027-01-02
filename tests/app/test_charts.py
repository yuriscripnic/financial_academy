"""Tests for Plotly chart builders."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pandas as pd
from plotly.graph_objects import Figure

from marketlab.app.charts import equity_chart, price_chart
from marketlab.domain.execution import EquityPoint
from marketlab.domain.market_data import Bar, Timeframe
from marketlab.domain.money import Money

_T1 = datetime(2024, 1, 2, 13, tzinfo=UTC)
_T2 = datetime(2024, 1, 3, 13, tzinfo=UTC)


def _bar(t: datetime = _T1, close: str = "10.5") -> Bar:
    return Bar(
        instrument_id="B3:X",
        timeframe=Timeframe.D1,
        open_time=t,
        open=Decimal("10"),
        high=Decimal("11"),
        low=Decimal("9"),
        close=Decimal(close),
        volume=Decimal("100"),
    )


def _point(t: datetime = _T1, equity: str = "110") -> EquityPoint:
    return EquityPoint(
        timestamp=t,
        cash=Money(Decimal("10"), "BRL"),
        position_quantity=Decimal("10"),
        close=Decimal("10"),
        equity=Money(Decimal(equity), "BRL"),
    )


# Brief test (ellipsis expanded)
def test_charts_return_traces():
    b = _bar()
    assert isinstance(price_chart([b], {"sma_2": pd.Series([10.0])}), Figure)
    assert any(type(tr).__name__ == "Candlestick" for tr in price_chart([b]).data)


def test_price_chart_candlestick_values_and_datetime_overlay_index():
    bars = [_bar(_T1, "10.5"), _bar(_T2, "11.0")]
    index = pd.DatetimeIndex([_T1, _T2], name="open_time")
    overlay = pd.Series([10.25, 10.75], index=index)
    fig = price_chart(bars, {"SMA 2": overlay}, title="B3:X")
    candlestick = fig.data[0]
    assert type(candlestick).__name__ == "Candlestick"
    assert list(candlestick.x) == [_T1, _T2]
    assert list(candlestick.open) == [10.0, 10.0]
    assert list(candlestick.high) == [11.0, 11.0]
    assert list(candlestick.low) == [9.0, 9.0]
    assert list(candlestick.close) == [10.5, 11.0]
    assert fig.layout.title.text == "B3:X"
    assert fig.layout.xaxis.title.text == "Date (UTC)"
    assert fig.layout.yaxis.title.text == "Price (Preço)"

    overlay_trace = fig.data[1]
    assert type(overlay_trace).__name__ == "Scatter"
    assert overlay_trace.name == "SMA 2"
    assert overlay_trace.mode == "lines"
    assert list(overlay_trace.y) == [10.25, 10.75]
    assert list(overlay_trace.x) == [_T1, _T2]


def test_price_chart_overlay_uses_bar_times_when_index_not_datetime_and_same_length():
    bars = [_bar(_T1, "10.5"), _bar(_T2, "11.0")]
    overlay = pd.Series([10.0, 10.5])
    fig = price_chart(bars, {"SMA 2": overlay})
    trace = fig.data[1]
    assert list(trace.x) == [_T1, _T2]


def test_price_chart_overlay_non_datetime_mismatched_length_does_not_crash():
    bars = [_bar(_T1, "10.5"), _bar(_T2, "11.0")]
    overlay = pd.Series([10.0], index=[7])
    fig = price_chart(bars, {"SMA 2": overlay})
    trace = fig.data[1]
    assert list(trace.y) == [10.0]
    assert list(trace.x) == [7]


def test_price_chart_empty_bars_returns_empty_figure():
    fig = price_chart([], {"SMA 2": pd.Series([10.0])})
    assert isinstance(fig, Figure)
    assert len(fig.data) == 0


def test_equity_chart_plots_equity_and_benchmark():
    curve = [_point(_T1, "110"), _point(_T2, "120")]
    benchmark = pd.Series([100.0, 105.0], index=pd.DatetimeIndex([_T1, _T2]))
    fig = equity_chart(curve, benchmark)
    assert len(fig.data) == 2
    equity_trace, benchmark_trace = fig.data
    assert type(equity_trace).__name__ == "Scatter"
    assert equity_trace.name == "Equity (Patrimônio)"
    assert list(equity_trace.y) == [110.0, 120.0]
    assert list(equity_trace.x) == [_T1, _T2]
    assert benchmark_trace.name == "Benchmark (Referência)"
    assert list(benchmark_trace.y) == [100.0, 105.0]
    assert list(benchmark_trace.x) == [_T1, _T2]
    assert fig.layout.yaxis.title.text == "Equity (Patrimônio)"
    assert fig.layout.xaxis.title.text == "Date (UTC)"


def test_equity_chart_without_benchmark_and_empty_curve():
    fig = equity_chart([_point()])
    assert len(fig.data) == 1
    assert fig.data[0].name == "Equity (Patrimônio)"
    empty = equity_chart([], pd.Series([1.0]))
    assert isinstance(empty, Figure)
    assert len(empty.data) == 0
