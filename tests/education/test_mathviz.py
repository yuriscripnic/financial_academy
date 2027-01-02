from pathlib import Path

import plotly.graph_objects as go  # type: ignore[import-untyped]
import pytest

from marketlab.app.mathviz import (
    ILLUSTRATIVE_ANNOTATION,
    ILLUSTRATIVE_CAPTION,
    VALID_CHART_IDS,
    Block,
    chart_figure,
    is_illustrative_note,
    parse_blocks,
)
from marketlab.education.content import EducationLibrary

DOCS = Path(__file__).resolve().parents[2] / "docs"


def test_parse_blocks_extracts_display_math_and_preserves_order():
    text = (
        "Intro with inline $x^2$.\n\n"
        "$$\n"
        "SMA_t = \\frac{1}{N} \\sum_{k=0}^{N-1} P_{t-k}\n"
        "$$\n\n"
        "Middle.\n\n"
        "$$x = 1$$\n\n"
        "End.\n"
    )
    blocks = parse_blocks(text)
    assert [block.kind for block in blocks] == [
        "markdown",
        "math",
        "markdown",
        "math",
        "markdown",
    ]
    assert isinstance(blocks[0], Block)
    assert blocks[0].content == "Intro with inline $x^2$."
    assert blocks[1].content == "SMA_t = \\frac{1}{N} \\sum_{k=0}^{N-1} P_{t-k}"
    assert blocks[2].content == "Middle."
    assert blocks[3].content == "x = 1"
    assert blocks[4].content == "End."
    for block in blocks:
        if block.kind == "math":
            assert "$$" not in block.content


def test_parse_blocks_skips_empty_markdown_and_keeps_code_fences_intact():
    text = (
        "\n\n"
        "Before.\n\n"
        "```python\n"
        "value = 1\n"
        "$$not_math$$\n"
        "## not a section\n"
        "```\n\n"
        "After.\n"
    )
    blocks = parse_blocks(text)
    assert len(blocks) == 1
    assert blocks[0].kind == "markdown"
    assert "$$not_math$$" in blocks[0].content
    assert "## not a section" in blocks[0].content
    assert blocks[0].content.startswith("Before.")
    assert blocks[0].content.endswith("After.")


def test_parse_blocks_extracts_chart_directives_including_unknown_ids():
    text = (
        "Before.\n\n"
        "```marketlab-chart\nsma_example\n```\n\n"
        "After.\n\n"
        "```marketlab-chart\nunknown_chart\n```\n"
    )
    blocks = parse_blocks(text)
    assert [(block.kind, block.content) for block in blocks] == [
        ("markdown", "Before."),
        ("chart", "sma_example"),
        ("markdown", "After."),
        ("chart", "unknown_chart"),
    ]


def test_parse_blocks_does_not_treat_chart_fence_inside_code_fence_as_directive():
    text = (
        "```markdown\n"
        "```marketlab-chart\n"
        "sma_example\n"
        "```\n"
        "```\n"
    )
    blocks = parse_blocks(text)
    assert len(blocks) == 1
    assert blocks[0].kind == "markdown"
    assert "marketlab-chart" in blocks[0].content


def test_lesson_articles_parse_into_all_block_kinds_and_known_charts():
    library = EducationLibrary(DOCS)
    chart_ids: list[str] = []
    for article in library.articles():
        blocks = parse_blocks(article.body)
        assert blocks
        assert any(block.kind == "math" for block in blocks)
        assert any(block.kind == "markdown" for block in blocks)
        chart_ids.extend(block.content for block in blocks if block.kind == "chart")
    assert set(chart_ids) == set(VALID_CHART_IDS)


def test_illustrative_note_and_constants():
    assert "not real market data" in ILLUSTRATIVE_CAPTION
    assert "dados ilustrativos" in ILLUSTRATIVE_CAPTION
    assert is_illustrative_note(ILLUSTRATIVE_CAPTION)
    assert is_illustrative_note(ILLUSTRATIVE_ANNOTATION)
    assert not is_illustrative_note("Real market data from B3")


@pytest.mark.parametrize("chart_id", VALID_CHART_IDS)
def test_every_chart_id_returns_labelled_deterministic_figure(chart_id: str):
    figure = chart_figure(chart_id)
    assert isinstance(figure, go.Figure)
    assert figure.data
    assert all(trace.type == "scatter" for trace in figure.data)
    title_text = figure.layout.title.text or ""
    assert "illustrative example" in title_text.lower()
    assert "dados ilustrativos" in title_text.lower()
    annotations = [annotation.text or "" for annotation in figure.layout.annotations]
    assert any(ILLUSTRATIVE_ANNOTATION in text for text in annotations)
    second = chart_figure(chart_id)
    assert figure.to_json() == second.to_json()


def test_sma_figure_traces():
    figure = chart_figure("sma_example")
    names = [trace.name for trace in figure.data]
    assert names == ["Close (fechamento)", "SMA(3)"]
    close = figure.data[0]
    sma = figure.data[1]
    assert list(close.y) == [10.0, 11.0, 12.0, 11.0, 13.0, 14.0, 13.0, 15.0]
    assert list(sma.y) == pytest.approx([11.0, 34 / 3, 12.0, 38 / 3, 40 / 3, 14.0])


def test_rsi_figure_traces_and_bands():
    figure = chart_figure("rsi_example")
    names = [trace.name for trace in figure.data]
    assert names == [
        "RSI(14)",
        "Overbought (sobrecompra) 70",
        "Oversold (sobrevenda) 30",
    ]
    assert len(figure.data[0].y) == 16
    assert list(figure.data[1].y) == [70.0] * 16
    assert list(figure.data[2].y) == [30.0] * 16


def test_crossover_figure_has_averages_and_markers():
    figure = chart_figure("crossover_example")
    names = [trace.name for trace in figure.data]
    assert "Price (preço)" in names
    assert "Fast SMA(3)" in names
    assert "Slow SMA(6)" in names
    assert "Golden cross (cruzamento de alta)" in names
    assert "Death cross (cruzamento de baixa)" in names


def test_compound_interest_figure_simple_versus_compound():
    figure = chart_figure("compound_interest_example")
    names = [trace.name for trace in figure.data]
    assert names == [
        "Simple interest (juros simples)",
        "Compound interest (juros compostos)",
    ]
    simple = list(figure.data[0].y)
    compound = list(figure.data[1].y)
    assert simple[0] == pytest.approx(10_000.0)
    assert compound[0] == pytest.approx(10_000.0)
    assert simple[-1] == pytest.approx(22_000.0)
    assert compound[-1] == pytest.approx(10_000.0 * 1.12**10)
    assert compound[-1] > simple[-1]


def test_drawdown_figure_marks_worst_decline():
    figure = chart_figure("drawdown_example")
    names = [trace.name for trace in figure.data]
    assert names == [
        "Equity (patrimônio)",
        "Running peak (topo histórico)",
        "Drawdown (queda máxima) %",
    ]
    drawdowns = list(figure.data[2].y)
    assert min(drawdowns) == pytest.approx((94.0 / 116.0 - 1.0) * 100.0)
    annotations = [annotation.text or "" for annotation in figure.layout.annotations]
    assert any("Max drawdown" in text for text in annotations)
    assert any(ILLUSTRATIVE_ANNOTATION in text for text in annotations)


def test_unknown_chart_id_raises_key_error():
    with pytest.raises(KeyError):
        chart_figure("not_a_chart")
