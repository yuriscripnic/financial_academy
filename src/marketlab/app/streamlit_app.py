"""Landing page for the Financial Market Lab Streamlit app."""

from __future__ import annotations

import streamlit as st
from streamlit.errors import StreamlitAPIException

st.set_page_config(page_title="Financial Market Lab", layout="wide")

st.title("Financial Market Lab")
st.write(
    "Plataforma educacional de pesquisa de mercado, análise técnica, "
    "backtesting e paper trading. Nenhuma ordem real é executada: todo o "
    "conteúdo tem finalidade de estudo e pesquisa, e os dados exibidos trazem "
    "sua proveniência."
)

st.subheader("Páginas")
_PAGES: tuple[tuple[str, str, str], ...] = (
    (
        "pages/1_Explorer.py",
        "Explorador de Mercado",
        "Consulte barras OHLCV sob demanda, indicadores (SMA, EMA, Bollinger), "
        "qualidade dos dados e proveniência.",
    ),
    (
        "pages/2_Case_Study.py",
        "Estudo de Caso",
        "Simule um aporte único com retorno total: splits, dividendos, custos, "
        "câmbio, benchmark CDI opcional e notas metodológicas.",
    ),
    (
        "pages/3_Strategy_Lab.py",
        "Strategy Lab",
        "Configure estratégias e controles de risco, execute backtests com custos "
        "explícitos, compare com CDI e peça revisão pedagógica ao mentor.",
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
