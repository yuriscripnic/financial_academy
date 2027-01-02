"""Landing page for the Financial Market Lab Streamlit app."""

from __future__ import annotations

import streamlit as st
from streamlit.errors import StreamlitAPIException

st.set_page_config(page_title="Financial Market Lab", layout="wide")

st.title("Financial Market Lab")
st.write(
    "Educational platform for market research, technical analysis, backtesting "
    "(testes históricos) and paper trading (simulação). No real order is "
    "executed: all content is for study and research purposes, and displayed "
    "data carries its provenance (proveniência)."
)

st.subheader("Pages")
_PAGES: tuple[tuple[str, str, str], ...] = (
    (
        "pages/1_Explorer.py",
        "Explorer (Explorador)",
        "Query OHLCV bars on demand, indicators (SMA, EMA, Bollinger), data "
        "quality (qualidade dos dados) and provenance (proveniência).",
    ),
    (
        "pages/2_Case_Study.py",
        "Case Study (Estudo de Caso)",
        "Simulate a lump-sum investment with total return: splits "
        "(desdobramentos), dividends (dividendos), costs, FX, optional CDI "
        "benchmark (referência) and methodology notes.",
    ),
    (
        "pages/3_Strategy_Lab.py",
        "Strategy Lab (Laboratório de Estratégias)",
        "Configure strategies and risk controls, run backtests with explicit "
        "costs, compare with CDI and request a pedagogical review from the mentor.",
    ),
)

for path, label, description in _PAGES:
    if hasattr(st, "page_link"):
        try:
            st.page_link(path, label=label)
        except StreamlitAPIException:
            st.markdown(f"**{label}** (`{path}`)")
    else:
        st.markdown(f"**{label}** (`{path}`)")
    st.caption(description)
