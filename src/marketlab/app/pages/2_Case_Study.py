"""Case Study page: deterministic lump-sum total-return study."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import httpx
import pandas as pd
import streamlit as st

from marketlab.app.container import AppServices, build_services
from marketlab.app.viewmodels import (
    format_money,
    format_percent,
    provenance_rows,
    study_summary_rows,
)
from marketlab.case_study.service import CaseStudyRequest, CaseStudyResult, run_case_study
from marketlab.domain.errors import DomainError
from marketlab.domain.money import Money
from marketlab.ports.market_data import ProviderError
from marketlab.providers.bcb import SERIES_CDI_DAILY

st.set_page_config(page_title="Case Study (Estudo de Caso)", layout="wide")

_INSTRUMENT_HELP = (
    "Examples: B3:PETR4, NASDAQ:AAPL, XETR:SAP, XTKS:7203, CRYPTO:BTCUSDT"
)


@st.cache_resource
def _get_services() -> AppServices:
    return build_services()


def _as_date(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


def _render_result(result: CaseStudyResult) -> None:
    st.subheader("Summary (Resumo)")
    summary = pd.DataFrame(study_summary_rows(result), columns=["Metric", "Value"])
    st.dataframe(summary, hide_index=True)

    st.subheader("Dividends (Dividendos)")
    if result.dividends:
        dividends = pd.DataFrame(
            [
                {
                    "Ex-date": event.ex_date.isoformat(),
                    "Units": f"{event.units:.8f}",
                    "Per unit": format_money(event.per_unit),
                    "Total": format_money(event.total),
                }
                for event in result.dividends
            ]
        )
        st.dataframe(dividends, hide_index=True)
    else:
        st.info("No dividends received during the study period.")

    st.subheader("Splits (Desdobramentos)")
    if result.splits:
        splits = pd.DataFrame(
            [
                {
                    "Ex-date": event.ex_date.isoformat(),
                    "Ratio": str(event.ratio),
                    "Units before": f"{event.units_before:.8f}",
                    "Units after": f"{event.units_after:.8f}",
                }
                for event in result.splits
            ]
        )
        st.dataframe(splits, hide_index=True)
    else:
        st.info("No split occurred during the study period.")

    st.subheader("FX conversions (Conversões de câmbio)")
    if result.fx_conversions:
        conversions = pd.DataFrame(
            [
                {
                    "Pair": f"{conversion.rate.base}/{conversion.rate.quote}",
                    "From": format_money(conversion.source),
                    "To": format_money(conversion.target),
                    "Rate": str(conversion.rate.rate),
                    "Rate timestamp (UTC)": conversion.rate.as_of.isoformat(),
                    "Provider": conversion.rate.source,
                }
                for conversion in result.fx_conversions
            ]
        )
        st.dataframe(conversions, hide_index=True)
    else:
        st.info("No FX conversion was needed for this study.")

    st.subheader("Benchmark comparison (Comparação com benchmark)")
    if result.benchmark is not None:
        benchmark = result.benchmark
        comparison = pd.DataFrame(
            [
                {
                    "Benchmark": f"{benchmark.name} ({benchmark.series_id})",
                    "Start": benchmark.start_date.isoformat(),
                    "End": benchmark.end_date.isoformat(),
                    "Observations": str(benchmark.observations),
                    "Total return": format_percent(benchmark.total_return),
                }
            ]
        )
        st.dataframe(comparison, hide_index=True)
        st.caption(
            "Instrument total return in the study: "
            f"{format_percent(result.total_return)}"
        )
    else:
        st.info("Benchmark not computed for this study.")

    st.subheader("Costs (Custos)")
    st.write(
        "Estimated explicit costs (instrument quote currency): "
        f"{format_money(result.costs)}."
    )

    st.subheader("Methodology notes (Notas metodológicas)")
    for note in result.methodology_notes:
        st.markdown(f"- {note}")

    st.subheader("Data provenance (Proveniência dos dados)")
    st.dataframe(pd.DataFrame(provenance_rows(result.provenance)), hide_index=True)


def main() -> None:
    services = _get_services()
    st.title("Case Study (Estudo de Caso)")
    st.write(
        "Simulate a lump-sum investment with total return (splits / "
        "desdobramentos, cash dividends / dividendos em caixa, explicit costs, "
        "FX and an optional benchmark / referência). The calculation is "
        "deterministic and is not investment advice (não é recomendação de "
        "investimento)."
    )

    instrument_id = st.text_input(
        "Instrument",
        value="B3:PETR4",
        help=_INSTRUMENT_HELP,
        key="case_study_instrument",
    )
    col_amount, col_currency = st.columns(2)
    with col_amount:
        amount = st.number_input(
            "Amount invested",
            min_value=0.0,
            value=1000.0,
            step=100.0,
            format="%.2f",
            key="case_study_amount",
        )
    with col_currency:
        currency = st.selectbox(
            "Contribution currency",
            options=["BRL", "USD"],
            index=0,
            key="case_study_currency",
        )
    col_start, col_end = st.columns(2)
    with col_start:
        start_date = st.date_input(
            "Start date", value=date(2023, 1, 1), key="case_study_start"
        )
    with col_end:
        end_date = st.date_input("End date", value=date.today(), key="case_study_end")
    compare_cdi = st.checkbox("Compare with CDI", value=True, key="case_study_cdi")
    reporting_currency = st.text_input(
        "Reporting currency",
        value=services.settings.reporting_currency,
        key="case_study_reporting_currency",
    )

    if st.button("Run case study", key="case_study_run"):
        start_day = _as_date(start_date)
        end_day = _as_date(end_date)
        if start_day > end_day:
            st.error("Start date must be earlier than or equal to end date.")
            return
        report_ccy = (
            reporting_currency.strip() or services.settings.reporting_currency
        ).upper()
        try:
            request = CaseStudyRequest(
                instrument_id=instrument_id.strip(),
                amount=Money(Decimal(str(amount)), currency),
                start=start_day,
                end=end_day,
                benchmark_series_id=SERIES_CDI_DAILY if compare_cdi else None,
                reporting_currency=report_ccy,
            )
            result = run_case_study(
                request,
                provider=services.router,
                macro=services.macro if compare_cdi else None,
                fx=services.fx,
                cost_schedule=services.costs,
                reporting_currency=report_ccy,
            )
        except (ProviderError, DomainError, ValueError, httpx.HTTPError) as exc:
            st.error(f"Could not run the case study: {exc}")
        else:
            st.session_state["last_case_study"] = result

    stored_result = st.session_state.get("last_case_study")
    if stored_result is not None:
        _render_result(stored_result)


main()
