"""Learn page: browse the validated educational library under ``docs/``.

The page only reads local markdown files validated by :class:`EducationLibrary`;
it never touches the network and never fabricates content. Articles are split
into prose, display math and illustrative chart blocks: prose is rendered as
Markdown (inline ``$...$`` math included), display formulas use Streamlit's
LaTeX renderer and illustrative charts use Plotly with a clear caption. Every
article shows its category, slug and source sections, and the page reminds the
reader that the material is educational and not an investment recommendation.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from marketlab.app.mathviz import ILLUSTRATIVE_CAPTION, chart_figure, parse_blocks
from marketlab.education.content import (
    CATEGORIES,
    ContentValidationError,
    EducationArticle,
    EducationLibrary,
)

st.set_page_config(page_title="Learn (Aprender)", layout="wide")

_DOCS_PATH = Path("docs")
_SELECT_PLACEHOLDER = "Select an article"
_ALL_CATEGORY = "All"
_DISCLAIMER = (
    "Educational content — not investment advice "
    "(não é recomendação de investimento)."
)
_CATEGORY_LABELS: dict[str, str] = {
    "financial-products": "Financial products (Produtos financeiros)",
    "technical-analysis": "Technical analysis (Análise técnica)",
    "trading-strategies": "Trading strategies (Estratégias de negociação)",
}


@st.cache_resource
def _get_library() -> EducationLibrary:
    return EducationLibrary(_DOCS_PATH)


def _category_label(category: str) -> str:
    return _CATEGORY_LABELS.get(category, category)


def _category_counts(articles: list[EducationArticle]) -> dict[str, int]:
    return {
        category: sum(1 for article in articles if article.category == category)
        for category in CATEGORIES
        if any(article.category == category for article in articles)
    }


def _render_body(body: str) -> None:
    """Render an article body block by block (Markdown, LaTeX math, charts)."""
    for block in parse_blocks(body):
        if block.kind == "markdown":
            st.markdown(block.content)
        elif block.kind == "math":
            st.latex(block.content)
        elif block.kind == "chart":
            try:
                figure = chart_figure(block.content)
            except KeyError:
                st.warning(f"Unknown illustrative chart: {block.content}")
            else:
                st.plotly_chart(figure, use_container_width=True)
                st.caption(ILLUSTRATIVE_CAPTION)


def main() -> None:
    st.title("Learn (Aprender)")
    st.write(
        "Educational library of Financial Market Lab: financial products "
        "(produtos financeiros), technical analysis (análise técnica), "
        "strategies (estratégias), common mistakes (erros comuns) and "
        "exercises with sources. Read carefully and record your questions in "
        "the journal on the Mentor page."
    )
    st.caption(_DISCLAIMER)

    try:
        articles = _get_library().articles()
    except (ContentValidationError, OSError) as exc:
        st.error(
            "Could not load the educational library from "
            f"{_DOCS_PATH}: {exc}"
        )
        return
    if not articles:
        st.info(
            "No educational articles found in docs/. Check that the category "
            "folders contain valid markdown files."
        )
        return

    counts = _category_counts(articles)
    present_categories = list(counts)
    st.subheader("Categories (Categorias)")
    columns = st.columns(len(present_categories))
    for column, category in zip(columns, present_categories, strict=True):
        with column:
            st.metric(_category_label(category), f"{counts[category]} article(s)")

    st.subheader("Articles (Artigos)")
    selected_category = st.selectbox(
        "Filter by category",
        options=[_ALL_CATEGORY, *present_categories],
        index=0,
        format_func=lambda category: (
            "All (Todos)" if category == _ALL_CATEGORY else _category_label(category)
        ),
        key="learn_category",
    )
    last_category = st.session_state.get("learn_last_category")
    if last_category != selected_category:
        st.session_state.pop("learn_article", None)
        st.session_state["learn_last_category"] = selected_category

    filtered = (
        articles
        if selected_category == _ALL_CATEGORY
        else [a for a in articles if a.category == selected_category]
    )
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Title": article.title,
                    "Category": _category_label(article.category),
                    "Slug": article.slug,
                }
                for article in filtered
            ]
        ),
        hide_index=True,
    )

    option_map: dict[str, EducationArticle] = {}
    for article in filtered:
        label = f"{article.title} — {article.slug}"
        option_map[label] = article
    selected_label = st.selectbox(
        "Article",
        options=[_SELECT_PLACEHOLDER, *option_map],
        index=0,
        key="learn_article",
    )
    if selected_label == _SELECT_PLACEHOLDER:
        st.caption(
            "Select an article above to read the full content with "
            "explanation (explicação), example (exemplo), common mistakes "
            "(erros comuns), exercises (exercícios) and sources (fontes)."
        )
        return

    article = option_map[selected_label]
    st.subheader(article.title)
    st.caption(
        f"Category: {article.category} — {_category_label(article.category)} | "
        f"Slug: {article.slug} | File: {article.path}"
    )
    st.caption(
        "Display formulas are rendered with LaTeX; charts use fixed "
        "illustrative data (dados ilustrativos), never real market data."
    )
    _render_body(article.body)
    st.caption(_DISCLAIMER)


main()
