"""Explorer page: fetch market bars on demand and inspect them."""

from __future__ import annotations

from datetime import date, datetime

import httpx
import pandas as pd
import streamlit as st

from marketlab.analysis.indicators import bollinger_bands, ema, sma
from marketlab.app.charts import price_chart
from marketlab.app.container import AppServices, build_services
from marketlab.app.viewmodels import (
    bars_frame,
    date_range_to_utc_window,
    provenance_rows,
)
from marketlab.domain.errors import DomainError
from marketlab.domain.market_data import AdjustmentPolicy, BarSeries, Timeframe
from marketlab.ports.market_data import ProviderError

st.set_page_config(page_title="Explorer (Explorador)", layout="wide")

_TIMEFRAMES: dict[str, Timeframe] = {
    "D1 (daily)": Timeframe.D1,
    "W1 (weekly)": Timeframe.W1,
    "H1 (1 hour)": Timeframe.H1,
    "H4 (4 hours)": Timeframe.H4,
    "M30 (30 min)": Timeframe.M30,
    "M15 (15 min)": Timeframe.M15,
    "M5 (5 min)": Timeframe.M5,
    "M1 (1 min)": Timeframe.M1,
    "MN1 (monthly)": Timeframe.MN1,
}


@st.cache_resource
def _get_services() -> AppServices:
    return build_services()


def _as_date(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


def _render_series(
    series: BarSeries,
    use_sma: bool,
    sma_period: int,
    use_ema: bool,
    ema_period: int,
    use_bollinger: bool,
    bollinger_period: int,
    bollinger_std: float,
) -> None:
    frame = bars_frame(series.bars)

    st.subheader("Data provenance (Proveniência dos dados)")
    st.dataframe(pd.DataFrame(provenance_rows([series])), hide_index=True)

    quality = series.quality
    if quality is not None and quality.issues:
        issues = pd.DataFrame(
            [
                {
                    "Severity": issue.severity.value,
                    "Code": issue.code,
                    "Message": issue.message,
                }
                for issue in quality.issues
            ]
        )
        if quality.has_errors:
            st.error(
                "The series contains ERROR-level data quality issues "
                "(problemas de qualidade dos dados)."
            )
        else:
            st.warning(
                "The series contains data quality warnings "
                "(avisos de qualidade dos dados)."
            )
        st.dataframe(issues, hide_index=True)
    elif quality is not None:
        st.info("No data quality issues detected in the series.")

    if frame.empty:
        st.warning("No bars returned for the requested range.")
        return

    overlays: dict[str, pd.Series] = {}
    close = frame["close"]
    if use_sma:
        overlays[f"SMA {sma_period}"] = sma(close, sma_period)
    if use_ema:
        overlays[f"EMA {ema_period}"] = ema(close, ema_period)
    if use_bollinger:
        bands = bollinger_bands(close, bollinger_period, bollinger_std)
        suffix = f"({bollinger_period}, {bollinger_std:g})"
        overlays[f"Bollinger upper (superior) {suffix}"] = bands.upper
        overlays[f"Bollinger middle (médio) {suffix}"] = bands.middle
        overlays[f"Bollinger lower (inferior) {suffix}"] = bands.lower

    figure = price_chart(
        series.bars,
        overlays,
        title=f"{series.instrument_id} — {series.timeframe.value}",
    )
    st.plotly_chart(figure, use_container_width=True)

    st.subheader("Bars (Barras)")
    st.caption("Index in UTC (open_time). Column open_time_utc in ISO 8601.")
    st.dataframe(frame)


def main() -> None:
    services = _get_services()
    st.title("Explorer (Explorador)")
    st.write(
        "Query historical OHLCV series for stocks (ações), ETFs, BDRs (BDRs), "
        "FIIs / real estate funds (Fundos Imobiliários) and cryptocurrencies "
        "(criptomoedas). Data is fetched on demand and displayed with its "
        "provenance (proveniência); nothing is simulated or fabricated."
    )

    instrument_id = st.text_input(
        "Instrument",
        value="B3:PETR4",
        help="Examples: B3:PETR4, NASDAQ:AAPL, XETR:SAP, XTKS:7203, CRYPTO:BTCUSDT",
        key="explorer_instrument",
    )
    timeframe_label = st.selectbox(
        "Timeframe",
        options=list(_TIMEFRAMES),
        index=0,
        key="explorer_timeframe",
    )
    col_start, col_end = st.columns(2)
    with col_start:
        start_date = st.date_input(
            "Start date", value=date(2023, 1, 1), key="explorer_start"
        )
    with col_end:
        end_date = st.date_input("End date", value=date.today(), key="explorer_end")

    with st.expander("Indicators", expanded=True):
        col_sma, col_ema, col_bb = st.columns(3)
        with col_sma:
            use_sma = st.checkbox("SMA", value=True, key="explorer_use_sma")
            sma_period = int(
                st.number_input(
                    "SMA period", min_value=2, max_value=500, value=20,
                    step=1, key="explorer_sma_period",
                )
            )
        with col_ema:
            use_ema = st.checkbox("EMA", value=True, key="explorer_use_ema")
            ema_period = int(
                st.number_input(
                    "EMA period", min_value=2, max_value=500, value=20,
                    step=1, key="explorer_ema_period",
                )
            )
        with col_bb:
            use_bollinger = st.checkbox(
                "Bollinger", value=True, key="explorer_use_bollinger"
            )
            bollinger_period = int(
                st.number_input(
                    "Bollinger period", min_value=2, max_value=500, value=20,
                    step=1, key="explorer_bollinger_period",
                )
            )
            bollinger_std = float(
                st.number_input(
                    "Bollinger standard deviation", min_value=0.1, max_value=10.0,
                    value=2.0, step=0.1, key="explorer_bollinger_std",
                )
            )

    if st.button("Fetch data", key="explorer_fetch"):
        start_day = _as_date(start_date)
        end_day = _as_date(end_date)
        if start_day > end_day:
            st.error("Start date must be earlier than or equal to end date.")
        else:
            cleaned_id = instrument_id.strip()
            try:
                instrument = services.router.get_instrument(cleaned_id)
                if instrument is None:
                    st.error(f"Unknown or unsupported instrument: {cleaned_id}.")
                else:
                    start_dt, end_dt = date_range_to_utc_window(
                        start_day, end_day, instrument.venue.timezone
                    )
                    series = services.router.get_bars(
                        cleaned_id,
                        _TIMEFRAMES[timeframe_label],
                        start_dt,
                        end_dt,
                        AdjustmentPolicy.RAW,
                    )
                    st.session_state["last_explorer_series"] = series
            except (ProviderError, DomainError, ValueError, httpx.HTTPError) as exc:
                st.error(f"Could not fetch the requested data: {exc}")

    stored_series = st.session_state.get("last_explorer_series")
    if stored_series is not None:
        _render_series(
            stored_series, use_sma, sma_period, use_ema, ema_period,
            use_bollinger, bollinger_period, bollinger_std,
        )


main()
