"""Learn page: browse the validated educational library under ``docs/``.

The page only reads local markdown files validated by :class:`EducationLibrary`;
it never touches the network and never fabricates content. Every article shows
its category, slug and source sections, and the page reminds the reader that the
material is educational and not an investment recommendation.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from marketlab.education.content import (
    CATEGORIES,
    ContentValidationError,
    EducationArticle,
    EducationLibrary,
)

st.set_page_config(page_title="Aprender", layout="wide")

_DOCS_PATH = Path("docs")
_SELECT_PLACEHOLDER = "Selecione um artigo"
_DISCLAIMER = "Conteúdo educacional — não é recomendação de investimento."


@st.cache_resource
def _get_library() -> EducationLibrary:
    return EducationLibrary(_DOCS_PATH)


def _category_counts(articles: list[EducationArticle]) -> dict[str, int]:
    return {
        category: sum(1 for article in articles if article.category == category)
        for category in CATEGORIES
        if any(article.category == category for article in articles)
    }


def main() -> None:
    st.title("Aprender")
    st.write(
        "Biblioteca educacional do Financial Market Lab: produtos financeiros, "
        "análise técnica, estratégias, erros comuns e exercícios com fontes. "
        "Leia com calma e registre suas dúvidas no diário da página Mentor."
    )
    st.caption(_DISCLAIMER)

    try:
        articles = _get_library().articles()
    except (ContentValidationError, OSError) as exc:
        st.error(
            "Não foi possível carregar a biblioteca educacional em "
            f"{_DOCS_PATH}: {exc}"
        )
        return
    if not articles:
        st.info(
            "Nenhum artigo educacional encontrado em docs/. Verifique se as "
            "pastas de categorias contêm arquivos markdown válidos."
        )
        return

    counts = _category_counts(articles)
    present_categories = list(counts)
    st.subheader("Categorias")
    columns = st.columns(len(present_categories))
    for column, category in zip(columns, present_categories, strict=True):
        with column:
            st.metric(category, f"{counts[category]} artigo(s)")

    st.subheader("Artigos")
    selected_category = st.selectbox(
        "Filtrar por categoria",
        options=["Todos", *present_categories],
        index=0,
        key="learn_category",
    )
    last_category = st.session_state.get("learn_last_category")
    if last_category != selected_category:
        st.session_state.pop("learn_article", None)
        st.session_state["learn_last_category"] = selected_category

    filtered = (
        articles
        if selected_category == "Todos"
        else [a for a in articles if a.category == selected_category]
    )
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Título": article.title,
                    "Categoria": article.category,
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
        "Artigo",
        options=[_SELECT_PLACEHOLDER, *option_map],
        index=0,
        key="learn_article",
    )
    if selected_label == _SELECT_PLACEHOLDER:
        st.caption(
            "Selecione um artigo acima para ler o conteúdo completo com "
            "explicação, exemplo, erros comuns, exercícios e fontes."
        )
        return

    article = option_map[selected_label]
    st.subheader(article.title)
    st.caption(
        f"Categoria: {article.category} | Slug: {article.slug} | "
        f"Arquivo: {article.path}"
    )
    st.markdown(article.body)
    st.caption(_DISCLAIMER)


main()
