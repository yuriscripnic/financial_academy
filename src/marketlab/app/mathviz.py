"""Helpers for rendering educational math and illustrative charts.

The Markdown lessons under ``docs/`` contain display math (``$$...$$``) and
``marketlab-chart`` directives. :func:`parse_blocks` splits a lesson into
ordered :class:`Block` items so the Learn page can render prose as Markdown,
math with Streamlit's LaTeX support and charts with Plotly.

Chart builders use fixed, clearly labelled illustrative data. They never touch
the network and never show real market data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

import plotly.graph_objects as go  # type: ignore[import-untyped]

BlockKind = Literal["markdown", "math", "chart"]

ILLUSTRATIVE_CAPTION = (
    "Illustrative example data (dados ilustrativos) — not real market data."
)
ILLUSTRATIVE_ANNOTATION = (
    "Illustrative example — not real market data (dados ilustrativos)"
)

VALID_CHART_IDS: tuple[str, ...] = (
    "sma_example",
    "rsi_example",
    "crossover_example",
    "compound_interest_example",
    "drawdown_example",
)

_CHART_FENCE = re.compile(r"^\s*```marketlab-chart\s*$")
_GENERIC_FENCE = re.compile(r"^\s*```")
_MATH_DELIMITER = "$$"


def _is_fence_close(line: str) -> bool:
    stripped = line.strip()
    return len(stripped) >= 3 and set(stripped) == {"`"}


@dataclass(frozen=True)
class Block:
    """One ordered piece of a lesson: prose, display math or a chart id."""

    kind: BlockKind
    content: str


def is_illustrative_note(text: str) -> bool:
    """Return True when ``text`` carries the illustrative-data disclaimer."""
    lowered = text.lower()
    return "illustrative" in lowered and "not real market data" in lowered


def _flush_markdown(buffer: list[str], blocks: list[Block]) -> None:
    text = "\n".join(buffer).strip()
    buffer.clear()
    if text:
        blocks.append(Block("markdown", text))


def _append_math(content: str, trailing: str, md: list[str], blocks: list[Block]) -> None:
    _flush_markdown(md, blocks)
    if content:
        blocks.append(Block("math", content))
    if trailing:
        md.append(trailing)


def parse_blocks(markdown_text: str) -> list[Block]:
    """Split lesson Markdown into ordered markdown, math and chart blocks.

    Display math delimited by ``$$`` (single-line or multiline) becomes a
    ``math`` block whose content excludes the delimiters. Fenced
    ``marketlab-chart`` directives become ``chart`` blocks containing the
    stripped directive body; unknown chart ids are still returned as chart
    blocks. Fenced code blocks (other than chart directives) are left intact
    inside markdown blocks, and inline ``$...$`` math stays in markdown.
    Empty markdown fragments are skipped.
    """
    lines = markdown_text.splitlines()
    blocks: list[Block] = []
    md: list[str] = []
    in_code_fence = False
    index = 0
    total = len(lines)

    while index < total:
        line = lines[index]
        stripped = line.strip()

        if in_code_fence:
            md.append(line)
            if _is_fence_close(line):
                in_code_fence = False
            index += 1
            continue

        if _CHART_FENCE.match(line):
            cursor = index + 1
            directive_lines: list[str] = []
            closed = False
            while cursor < total:
                if _is_fence_close(lines[cursor]):
                    closed = True
                    break
                directive_lines.append(lines[cursor])
                cursor += 1
            if closed:
                _flush_markdown(md, blocks)
                blocks.append(Block("chart", "\n".join(directive_lines).strip()))
                index = cursor + 1
                continue

        if _GENERIC_FENCE.match(line):
            md.append(line)
            in_code_fence = True
            index += 1
            continue

        if stripped.startswith(_MATH_DELIMITER):
            opening = line.index(_MATH_DELIMITER)
            rest = line[opening + len(_MATH_DELIMITER):]
            if _MATH_DELIMITER in rest:
                closing = rest.index(_MATH_DELIMITER)
                math_content = rest[:closing].strip()
                trailing = rest[closing + len(_MATH_DELIMITER):].strip()
                _append_math(math_content, trailing, md, blocks)
                index += 1
                continue

            cursor = index + 1
            collected: list[str] = [rest] if rest.strip() else []
            found_closing = False
            trailing = ""
            while cursor < total:
                candidate = lines[cursor]
                if _MATH_DELIMITER in candidate:
                    before, _, after = candidate.partition(_MATH_DELIMITER)
                    if before.strip():
                        collected.append(before)
                    trailing = after.strip()
                    found_closing = True
                    break
                collected.append(candidate)
                cursor += 1
            if found_closing:
                math_content = "\n".join(collected).strip()
                _append_math(math_content, trailing, md, blocks)
                index = cursor + 1
                continue

        md.append(line)
        index += 1

    _flush_markdown(md, blocks)
    return blocks


def _figure(title: str, xaxis_title: str, yaxis_title: str) -> go.Figure:
    figure = go.Figure()
    figure.update_layout(
        title=title,
        xaxis_title=xaxis_title,
        yaxis_title=yaxis_title,
        template="plotly_white",
        margin={"b": 95},
    )
    figure.add_annotation(
        text=ILLUSTRATIVE_ANNOTATION,
        xref="paper",
        yref="paper",
        x=0.0,
        y=-0.24,
        showarrow=False,
        font={"size": 11, "color": "#555555"},
        align="left",
    )
    return figure


def _sma(values: list[float], period: int) -> list[float | None]:
    result: list[float | None] = []
    for index in range(len(values)):
        if index + 1 < period:
            result.append(None)
        else:
            window = values[index + 1 - period : index + 1]
            result.append(sum(window) / period)
    return result


def _chart_sma() -> go.Figure:
    closes = [10.0, 11.0, 12.0, 11.0, 13.0, 14.0, 13.0, 15.0]
    period = 3
    labels = [f"Day {index + 1}" for index in range(len(closes))]
    averages = _sma(closes, period)
    figure = _figure(
        "Simple Moving Average — SMA (média móvel simples) — illustrative example (dados ilustrativos)",
        "Illustrative day (dia)",
        "Price (preço)",
    )
    figure.add_trace(
        go.Scatter(
            x=labels,
            y=closes,
            mode="lines+markers",
            name="Close (fechamento)",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=[labels[i] for i, value in enumerate(averages) if value is not None],
            y=[value for value in averages if value is not None],
            mode="lines+markers",
            name=f"SMA({period})",
        )
    )
    return figure


def _chart_rsi() -> go.Figure:
    rsi_values = [
        45.0, 52.0, 60.0, 68.0, 74.0, 78.0, 71.0, 62.0,
        55.0, 48.0, 38.0, 29.0, 25.0, 33.0, 42.0, 50.0,
    ]
    labels = [f"Period {index + 1}" for index in range(len(rsi_values))]
    figure = _figure(
        "Relative Strength Index — RSI (índice de força relativa) — illustrative example (dados ilustrativos)",
        "Illustrative period (período)",
        "RSI",
    )
    figure.add_trace(
        go.Scatter(
            x=labels,
            y=rsi_values,
            mode="lines+markers",
            name="RSI(14)",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=labels,
            y=[70.0] * len(labels),
            mode="lines",
            line={"dash": "dash", "color": "#c0392b"},
            name="Overbought (sobrecompra) 70",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=labels,
            y=[30.0] * len(labels),
            mode="lines",
            line={"dash": "dash", "color": "#27ae60"},
            name="Oversold (sobrevenda) 30",
        )
    )
    figure.update_yaxes(range=[0, 100])
    return figure


def _chart_crossover() -> go.Figure:
    prices = [
        10.0, 10.2, 10.4, 10.8, 11.2, 11.0, 10.6, 10.1,
        9.7, 9.4, 9.2, 9.5, 10.0, 10.6, 11.2, 11.8,
        12.2, 12.0, 11.6, 11.9, 12.5, 13.0, 13.4, 13.8,
    ]
    fast_period = 3
    slow_period = 6
    labels = [f"Day {index + 1}" for index in range(len(prices))]
    fast = _sma(prices, fast_period)
    slow = _sma(prices, slow_period)
    figure = _figure(
        "Moving Average Crossover (cruzamento de médias) — illustrative example (dados ilustrativos)",
        "Illustrative day (dia)",
        "Price (preço)",
    )
    figure.add_trace(go.Scatter(x=labels, y=prices, mode="lines", name="Price (preço)"))
    figure.add_trace(
        go.Scatter(
            x=[labels[i] for i, value in enumerate(fast) if value is not None],
            y=[value for value in fast if value is not None],
            mode="lines",
            name=f"Fast SMA({fast_period})",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=[labels[i] for i, value in enumerate(slow) if value is not None],
            y=[value for value in slow if value is not None],
            mode="lines",
            name=f"Slow SMA({slow_period})",
        )
    )
    golden_x: list[str] = []
    golden_y: list[float] = []
    death_x: list[str] = []
    death_y: list[float] = []
    for index in range(1, len(prices)):
        prev_fast, prev_slow = fast[index - 1], slow[index - 1]
        curr_fast, curr_slow = fast[index], slow[index]
        if None in (prev_fast, prev_slow, curr_fast, curr_slow):
            continue
        assert prev_fast is not None and prev_slow is not None
        assert curr_fast is not None and curr_slow is not None
        if prev_fast <= prev_slow and curr_fast > curr_slow:
            golden_x.append(labels[index])
            golden_y.append(prices[index])
        elif prev_fast >= prev_slow and curr_fast < curr_slow:
            death_x.append(labels[index])
            death_y.append(prices[index])
    if golden_x:
        figure.add_trace(
            go.Scatter(
                x=golden_x,
                y=golden_y,
                mode="markers",
                marker={"symbol": "triangle-up", "size": 12, "color": "#27ae60"},
                name="Golden cross (cruzamento de alta)",
            )
        )
    if death_x:
        figure.add_trace(
            go.Scatter(
                x=death_x,
                y=death_y,
                mode="markers",
                marker={"symbol": "triangle-down", "size": 12, "color": "#c0392b"},
                name="Death cross (cruzamento de baixa)",
            )
        )
    return figure


def _chart_compound_interest() -> go.Figure:
    years = list(range(0, 11))
    principal = 10_000.0
    rate = 0.12
    simple = [principal * (1 + rate * year) for year in years]
    compound = [principal * (1 + rate) ** year for year in years]
    figure = _figure(
        "Compound Interest (juros compostos) — illustrative example (dados ilustrativos)",
        "Year (ano)",
        "Value in R$ (valor)",
    )
    figure.add_trace(
        go.Scatter(
            x=years,
            y=simple,
            mode="lines",
            line={"dash": "dash"},
            name="Simple interest (juros simples)",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=years,
            y=compound,
            mode="lines",
            name="Compound interest (juros compostos)",
        )
    )
    return figure


def _chart_drawdown() -> go.Figure:
    equity = [
        100.0, 104.0, 101.0, 108.0, 116.0, 112.0, 105.0, 98.0,
        94.0, 101.0, 109.0, 117.0, 123.0, 119.0, 127.0, 134.0,
    ]
    labels = [f"Day {index + 1}" for index in range(len(equity))]
    peaks: list[float] = []
    drawdowns: list[float] = []
    running_peak = equity[0]
    for value in equity:
        running_peak = max(running_peak, value)
        peaks.append(running_peak)
        drawdowns.append((value / running_peak - 1.0) * 100.0)
    figure = _figure(
        "Drawdown (queda máxima) — illustrative example (dados ilustrativos)",
        "Illustrative day (dia)",
        "Equity (patrimônio)",
    )
    figure.add_trace(go.Scatter(x=labels, y=equity, mode="lines", name="Equity (patrimônio)"))
    figure.add_trace(
        go.Scatter(
            x=labels,
            y=peaks,
            mode="lines",
            line={"dash": "dot"},
            name="Running peak (topo histórico)",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=labels,
            y=drawdowns,
            mode="lines",
            fill="tozeroy",
            name="Drawdown (queda máxima) %",
            yaxis="y2",
        )
    )
    worst_index = min(range(len(drawdowns)), key=drawdowns.__getitem__)
    figure.add_annotation(
        x=labels[worst_index],
        y=equity[worst_index],
        text=f"Max drawdown (queda máxima): {drawdowns[worst_index]:.2f}%",
        showarrow=True,
        arrowhead=2,
        ax=0,
        ay=-40,
    )
    figure.update_layout(
        yaxis2={
            "title": "Drawdown (%)",
            "overlaying": "y",
            "side": "right",
            "showgrid": False,
        }
    )
    return figure


_BUILDERS = {
    "sma_example": _chart_sma,
    "rsi_example": _chart_rsi,
    "crossover_example": _chart_crossover,
    "compound_interest_example": _chart_compound_interest,
    "drawdown_example": _chart_drawdown,
}


def chart_figure(chart_id: str) -> go.Figure:
    """Return the illustrative Plotly figure for ``chart_id``.

    Raises ``KeyError`` when ``chart_id`` is not one of ``VALID_CHART_IDS``.
    """
    try:
        builder = _BUILDERS[chart_id]
    except KeyError:
        raise KeyError(f"unknown marketlab chart id: {chart_id!r}") from None
    return builder()


__all__ = [
    "Block",
    "BlockKind",
    "ILLUSTRATIVE_ANNOTATION",
    "ILLUSTRATIVE_CAPTION",
    "VALID_CHART_IDS",
    "chart_figure",
    "is_illustrative_note",
    "parse_blocks",
]
