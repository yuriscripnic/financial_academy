"""Strategy Lab page: configure and run deterministic single-asset backtests.

Network calls only happen inside the "Run backtest" button handler. If the
optional CDI benchmark cannot be retrieved, the page shows a warning and runs
the backtest without a benchmark. If the instrument or bars cannot be
retrieved, the run is aborted with an error and no data is fabricated. If
corporate actions are unsupported or unavailable from the provider, the
backtest runs with an explicit price-return-only methodology note and warning.
"""

from __future__ import annotations

import math
import types
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Union, get_args, get_origin

import httpx
import pandas as pd
import streamlit as st
from pydantic import BaseModel

from marketlab.analysis.benchmarks import cdi_equity_curve
from marketlab.app.charts import equity_chart
from marketlab.app.container import AppServices, build_services
from marketlab.app.viewmodels import (
    date_range_to_utc_window,
    format_money,
    format_percent,
    provenance_rows,
)
from marketlab.backtest.engine import run_backtest
from marketlab.backtest.models import BacktestConfig
from marketlab.backtest.report import BacktestReport, build_backtest_report
from marketlab.domain.errors import (
    DataQualityError,
    DomainError,
    InsufficientDataError,
)
from marketlab.domain.execution import OrderSide, OrderStatus
from marketlab.domain.market_data import AdjustmentPolicy, Timeframe
from marketlab.domain.money import Money
from marketlab.domain.risk import RiskConfig, SizingRule
from marketlab.domain.sessions import get_calendar
from marketlab.mentor.diagnostics import review_backtest, review_strategy_robustness
from marketlab.mentor.models import ObservationKind, ReviewPacket
from marketlab.ports.market_data import (
    DataUnavailableError,
    MacroSeries,
    ProviderError,
)
from marketlab.providers.bcb import SERIES_CDI_DAILY
from marketlab.strategies import StrategyInfo, get_strategy, list_strategies

st.set_page_config(
    page_title="Strategy Lab (Laboratório de Estratégias)", layout="wide"
)

_INSTRUMENT_HELP = (
    "Examples: B3:PETR4, NASDAQ:AAPL, XETR:SAP, XTKS:7203, CRYPTO:BTCUSDT"
)

_SIZING_RULES: dict[str, SizingRule] = {
    "Fixed fraction of equity (fração fixa do patrimônio, fixed_fraction)": (
        SizingRule.FIXED_FRACTION
    ),
    "Fixed cash amount (valor fixo em caixa, fixed_cash)": SizingRule.FIXED_CASH,
    "Risk per trade (risco por operação, risk_per_trade)": SizingRule.RISK_PER_TRADE,
}

_KIND_LABELS: dict[ObservationKind, str] = {
    ObservationKind.STRENGTH: "Strength (Força)",
    ObservationKind.RISK: "Risk (Risco)",
    ObservationKind.QUESTION: "Question (Pergunta)",
    ObservationKind.EXERCISE: "Exercise (Exercício)",
}

_SIDE_LABELS: dict[OrderSide, str] = {
    OrderSide.BUY: "Buy (Compra)",
    OrderSide.SELL: "Sell (Venda)",
}


@st.cache_resource
def _get_services() -> AppServices:
    return build_services()


def _as_date(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


def _format_ratio(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return "n/d"
    return f"{value:.2f}"


def _unwrap_optional(annotation: Any) -> Any:
    origin = get_origin(annotation)
    if origin is not None and origin in (types.UnionType, Union):
        args = [arg for arg in get_args(annotation) if arg is not type(None)]
        if len(args) == 1:
            return args[0]
    return annotation


def _field_minimum(field: Any) -> float | None:
    minimum: float | None = None
    for metadata in getattr(field, "metadata", ()):
        for candidate in (
            getattr(metadata, "ge", None),
            getattr(metadata, "gt", None),
        ):
            if candidate is not None and (minimum is None or candidate > minimum):
                minimum = float(candidate)
    return minimum


def _render_strategy_params(
    strategy_name: str, params_model: type[BaseModel]
) -> dict[str, Any]:
    params: dict[str, Any] = {}
    for field_name, field in params_model.model_fields.items():
        widget_key = f"sl_param_{strategy_name}_{field_name}"
        annotation = _unwrap_optional(field.annotation)
        default = None if field.is_required() else field.default
        label = field.title or field_name
        minimum = _field_minimum(field)
        if annotation is bool:
            default_bool = bool(default) if default is not None else False
            params[field_name] = bool(
                st.checkbox(
                    label,
                    value=default_bool,
                    key=widget_key,
                    help=field.description,
                )
            )
        elif annotation is int:
            default_int = int(default) if default is not None else 0
            int_kwargs: dict[str, Any] = {"value": default_int, "step": 1, "key": widget_key}
            if minimum is not None:
                int_kwargs["min_value"] = int(math.ceil(minimum))
            if field.description:
                int_kwargs["help"] = field.description
            params[field_name] = int(st.number_input(label, **int_kwargs))
        elif annotation is float:
            default_float = float(default) if default is not None else 0.0
            float_kwargs: dict[str, Any] = {
                "value": default_float,
                "step": 0.01 if abs(default_float) < 1 else 0.1,
                "key": widget_key,
            }
            if minimum is not None:
                float_kwargs["min_value"] = float(minimum)
            if field.description:
                float_kwargs["help"] = field.description
            params[field_name] = float(st.number_input(label, **float_kwargs))
    return params


def _metric_rows(report: BacktestReport) -> list[tuple[str, str]]:
    metrics = report.metrics
    rows: list[tuple[str, str]] = [
        ("Total return (retorno total)", format_percent(metrics.total_return)),
        ("CAGR (annualized)", format_percent(metrics.cagr)),
        ("Annualized volatility", format_percent(metrics.volatility)),
        ("Sharpe", _format_ratio(metrics.sharpe)),
        ("Sortino", _format_ratio(metrics.sortino)),
        ("Max drawdown (queda máxima)", format_percent(metrics.max_drawdown)),
        ("Trades (operações)", str(metrics.trades)),
        ("Win rate", format_percent(metrics.win_rate)),
        ("Profit factor", _format_ratio(metrics.profit_factor)),
        ("Total costs (custos)", format_money(metrics.total_costs)),
        ("Realized P&L", format_money(metrics.realized_pnl)),
        ("Exposure", format_percent(metrics.exposure)),
        (
            "Turnover (giro, multiple of average equity)",
            f"{metrics.turnover:.2f}",
        ),
        (
            "Buy and hold (instrument)",
            format_percent(report.buy_and_hold.total_return),
        ),
    ]
    if report.benchmark is not None:
        rows.append(
            (
                f"Benchmark ({report.benchmark.name})",
                format_percent(report.benchmark.total_return),
            )
        )
    return rows


def _trade_rows(report: BacktestReport) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for trade in report.result.trades:
        rows.append(
            {
                "Side": _SIDE_LABELS.get(trade.side, trade.side.value),
                "Entry (UTC)": trade.entry_time.isoformat(),
                "Exit (UTC)": trade.exit_time.isoformat(),
                "Entry price": str(trade.entry_price),
                "Exit price": str(trade.exit_price),
                "Quantity": str(trade.quantity),
                "Gross P&L": format_money(trade.gross_pnl),
                "Costs": format_money(trade.costs),
                "Net P&L": format_money(trade.pnl),
                "Entry reason": trade.entry_reason or "",
                "Exit reason": trade.exit_reason or "",
            }
        )
    return rows


def _rejected_order_rows(report: BacktestReport) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for order in report.result.orders:
        if order.status is not OrderStatus.REJECTED:
            continue
        rows.append(
            {
                "Timestamp (UTC)": order.created_at.isoformat(),
                "Side": _SIDE_LABELS.get(order.side, order.side.value),
                "Quantity": str(order.quantity),
                "Reason": order.reason or "",
            }
        )
    return rows


def _cost_rows(report: BacktestReport) -> list[dict[str, str]]:
    model = report.result.cost_model
    return [
        {"Field": "Model ID", "Value": model.model_id},
        {"Field": "Source", "Value": model.source},
        {"Field": "Effective date", "Value": model.effective_date.isoformat()},
        {"Field": "Fixed commission", "Value": str(model.commission_fixed)},
        {"Field": "Commission (bps)", "Value": str(model.commission_bps)},
        {"Field": "Exchange fees (bps)", "Value": str(model.exchange_fee_bps)},
        {"Field": "Slippage (bps)", "Value": str(model.slippage_bps)},
    ]


def _render_report(report: BacktestReport, benchmark: pd.Series | None) -> None:
    result = report.result
    st.subheader("Backtest report (Relatório do backtest)")
    st.caption(
        f"{result.instrument.id} — {result.instrument.name} | "
        f"strategy: {result.strategy_name} | bars: {result.bars_count} | "
        f"initial cash: {format_money(result.initial_cash)}"
    )

    st.subheader("Metrics (Métricas)")
    st.dataframe(
        pd.DataFrame(_metric_rows(report), columns=["Metric", "Value"]),
        hide_index=True,
    )

    st.subheader("Equity curve (Curva de patrimônio)")
    st.plotly_chart(
        equity_chart(result.equity_curve, benchmark=benchmark),
        width="stretch",
    )

    st.subheader("Trades (Operações)")
    trades = _trade_rows(report)
    if trades:
        st.dataframe(pd.DataFrame(trades), hide_index=True)
    else:
        st.info("No completed trades in the simulated period.")

    st.subheader("Rejected orders (Ordens rejeitadas)")
    rejected = _rejected_order_rows(report)
    if rejected:
        st.dataframe(pd.DataFrame(rejected), hide_index=True)
    else:
        st.info("No rejected orders in the simulated period.")

    st.subheader("Cost model (Modelo de custos)")
    st.dataframe(pd.DataFrame(_cost_rows(report)), hide_index=True)
    if result.cost_is_default:
        st.warning(
            "Warning: the default (fallback) cost model was used (modelo de "
            "custos padrão). Replace it with verified broker/venue costs in "
            "config/costs.toml before drawing conclusions."
        )
    else:
        st.info("Instrument-specific cost model (not a fallback).")

    st.subheader("Methodology notes (Notas metodológicas)")
    for note in report.methodology_notes:
        st.markdown(f"- {note}")

    st.subheader("Data provenance (Proveniência dos dados)")
    st.dataframe(
        pd.DataFrame(provenance_rows(result.provenance)), hide_index=True
    )


def _render_review_packet(packet: ReviewPacket) -> None:
    st.subheader("Pedagogical review (Revisão pedagógica)")
    rows = [
        {
            "Kind": _KIND_LABELS.get(observation.kind, observation.kind.value),
            "Code": observation.code,
            "Title": observation.title,
            "Detail": observation.detail,
        }
        for observation in packet.observations
    ]
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True)
    else:
        st.info("No pedagogical observations were generated for this packet.")
    st.info(
        "This review packet is available on the Mentor page, where you can "
        "generate a full review and chat about the results. Educational "
        "content — not investment advice (não é recomendação de investimento)."
    )


def _handle_run(
    services: AppServices,
    instrument_id: str,
    start_day: date,
    end_day: date,
    initial_cash: float,
    compare_cdi: bool,
    strategy_info: StrategyInfo,
    params: dict[str, Any],
    sizing_rule_label: str,
    sizing_value: float,
    max_position_weight: float,
    max_drawdown: float,
    allow_short: bool,
) -> None:
    for key in (
        "last_backtest_report",
        "last_backtest_benchmark_series",
        "last_backtest_context",
        "last_review_packet",
    ):
        st.session_state.pop(key, None)
    instrument_id = instrument_id.strip()
    if not instrument_id:
        st.error("Enter the instrument identifier (e.g. B3:PETR4).")
        return
    if start_day > end_day:
        st.error("Start date must be earlier than or equal to end date.")
        return
    if not math.isfinite(initial_cash) or initial_cash <= 0:
        st.error("Initial cash (caixa) must be greater than zero.")
        return
    if not math.isfinite(sizing_value) or sizing_value <= 0:
        st.error("Sizing value must be greater than zero.")
        return
    if not (0.0 <= max_position_weight <= 1.0) or not (0.0 <= max_drawdown <= 1.0):
        st.error("Risk limits must be between 0 and 1 (0 disables the limit).")
        return

    cdi_series: MacroSeries | None = None
    try:
        instrument = services.router.get_instrument(instrument_id)
        if instrument is None:
            st.error(f"Unknown or unsupported instrument: {instrument_id}.")
            return
        start_dt, end_dt = date_range_to_utc_window(
            start_day, end_day, instrument.venue.timezone
        )
        bars = services.router.get_bars(
            instrument_id, Timeframe.D1, start_dt, end_dt, AdjustmentPolicy.RAW
        )
        if not bars.bars:
            st.error(
                "No bars returned for the requested period; there is not enough "
                "data to run the backtest."
            )
            return
        if compare_cdi:
            try:
                cdi_series = services.macro.get_series(
                    SERIES_CDI_DAILY, start_day, end_day
                )
            except (ProviderError, DomainError, ValueError, httpx.HTTPError) as exc:
                st.warning(
                    f"Could not fetch the CDI benchmark ({exc}); the backtest "
                    "will run without a benchmark."
                )
                cdi_series = None
        corporate_actions_unavailable = False
        if not services.router.capabilities().supports_corporate_actions:
            actions = []
            corporate_actions_unavailable = True
        else:
            try:
                actions = services.router.get_corporate_actions(
                    instrument_id, start_day, end_day
                )
            except DataUnavailableError:
                actions = []
                corporate_actions_unavailable = True
        calendar = get_calendar(instrument.venue.calendar_name)
        risk = RiskConfig(
            sizing_rule=_SIZING_RULES[sizing_rule_label],
            sizing_value=Decimal(str(sizing_value)),
            max_position_weight=(
                Decimal(str(max_position_weight)) if max_position_weight > 0.0 else None
            ),
            max_drawdown=(
                Decimal(str(max_drawdown)) if max_drawdown > 0.0 else None
            ),
            allow_short=allow_short,
        )
        strategy = get_strategy(strategy_info.name, params)
        config = BacktestConfig(
            initial_cash=Money(Decimal(str(initial_cash)), instrument.quote_currency),
            risk=risk,
        )
        result = run_backtest(
            instrument,
            bars,
            strategy,
            services.costs,
            calendar,
            config,
            corporate_actions=actions,
        )
        benchmark_series = (
            cdi_equity_curve(
                cdi_series.points,
                [point.timestamp for point in result.equity_curve],
            )
            if cdi_series is not None
            else None
        )
        if benchmark_series is not None:
            report = build_backtest_report(
                result,
                benchmark_equity=benchmark_series,
                benchmark_name="CDI",
                corporate_actions_unavailable=corporate_actions_unavailable,
            )
        else:
            report = build_backtest_report(
                result, corporate_actions_unavailable=corporate_actions_unavailable
            )
        if corporate_actions_unavailable:
            st.warning(
                "Corporate actions (proventos e desdobramentos) are unavailable "
                "from the provider for this instrument: the result is "
                "price-return only (retorno apenas de preço); dividends "
                "(dividendos) and splits (desdobramentos) may be missing."
            )
    except DataQualityError as exc:
        st.error(f"Data failed quality validation (qualidade dos dados): {exc}")
        return
    except InsufficientDataError as exc:
        st.error(f"Insufficient data for the backtest: {exc}")
        return
    except (ProviderError, DomainError, ValueError, httpx.HTTPError, KeyError) as exc:
        st.error(f"Could not run the backtest: {exc}")
        return

    st.session_state["last_backtest_report"] = report
    st.session_state["last_backtest_benchmark_series"] = benchmark_series
    st.session_state["last_backtest_context"] = {
        "instrument": instrument,
        "bars": bars,
        "strategy_name": strategy.name,
        "params": dict(params),
        "calendar": calendar,
        "config": config,
    }


def main() -> None:
    services = _get_services()
    st.title("Strategy Lab (Laboratório de Estratégias)")
    st.write(
        "Configure and run deterministic backtests (testes históricos) of "
        "strategies on historical data, with explicit costs, risk controls, "
        "optional CDI benchmark (referência) and pedagogical review. No real "
        "order is executed and past performance does not guarantee future "
        "results."
    )

    st.subheader("Data and period")
    instrument_id = st.text_input(
        "Instrument",
        value="B3:PETR4",
        help=_INSTRUMENT_HELP,
        key="sl_instrument",
    )
    col_start, col_end, col_tf = st.columns(3)
    with col_start:
        start_date = st.date_input(
            "Start date", value=date(2023, 1, 1), key="sl_start"
        )
    with col_end:
        end_date = st.date_input("End date", value=date.today(), key="sl_end")
    with col_tf:
        st.selectbox(
            "Timeframe",
            options=["D1 (daily)"],
            index=0,
            key="sl_timeframe",
            disabled=True,
        )
    col_cash, col_cdi = st.columns(2)
    with col_cash:
        initial_cash = float(
            st.number_input(
                "Initial cash (caixa)",
                min_value=0.01,
                value=1000.0,
                step=100.0,
                format="%.2f",
                key="sl_initial_cash",
            )
        )
    with col_cdi:
        compare_cdi = st.checkbox(
            "Compare with CDI", value=True, key="sl_compare_cdi"
        )

    st.subheader("Strategy (Estratégia)")
    strategy_infos = list_strategies()
    strategy_labels = {
        f"{info.title_pt} ({info.name})": info for info in strategy_infos
    }
    selected_label = st.selectbox(
        "Strategy",
        options=list(strategy_labels),
        index=0,
        key="sl_strategy",
    )
    selected_info = strategy_labels[selected_label]
    st.caption(selected_info.description_pt)
    selected_strategy = get_strategy(selected_info.name)
    params = _render_strategy_params(
        selected_info.name, selected_strategy.params_model
    )

    st.subheader("Risk controls (Controles de risco)")
    col_rule, col_size = st.columns(2)
    with col_rule:
        sizing_rule_label = st.selectbox(
            "Sizing rule",
            options=list(_SIZING_RULES),
            index=0,
            key="sl_sizing_rule",
        )
    with col_size:
        sizing_value = float(
            st.number_input(
                "Sizing value",
                min_value=0.0001,
                value=0.95,
                step=0.05,
                format="%.4f",
                key="sl_sizing_value",
            )
        )
    col_weight, col_dd, col_short = st.columns(3)
    with col_weight:
        max_position_weight = float(
            st.number_input(
                "Max position weight (peso máximo; 0 = disabled)",
                min_value=0.0,
                max_value=1.0,
                value=0.0,
                step=0.05,
                format="%.2f",
                key="sl_max_position_weight",
            )
        )
    with col_dd:
        max_drawdown = float(
            st.number_input(
                "Max drawdown (queda máxima; 0 = disabled)",
                min_value=0.0,
                max_value=1.0,
                value=0.0,
                step=0.05,
                format="%.2f",
                key="sl_max_drawdown",
            )
        )
    with col_short:
        allow_short = st.checkbox(
            "Allow short selling (venda a descoberto, short)",
            value=False,
            key="sl_allow_short",
        )

    if st.button("Run backtest", key="sl_run_backtest"):
        _handle_run(
            services=services,
            instrument_id=instrument_id,
            start_day=_as_date(start_date),
            end_day=_as_date(end_date),
            initial_cash=initial_cash,
            compare_cdi=compare_cdi,
            strategy_info=selected_info,
            params=params,
            sizing_rule_label=sizing_rule_label,
            sizing_value=sizing_value,
            max_position_weight=max_position_weight,
            max_drawdown=max_drawdown,
            allow_short=allow_short,
        )

    stored_report: BacktestReport | None = st.session_state.get(
        "last_backtest_report"
    )
    if stored_report is None:
        st.info(
            "Configure the parameters and click “Run backtest” to generate the "
            "report with metrics, equity curve, trades, rejected orders, cost "
            "model, methodology notes and provenance (proveniência). Historical "
            "data is fetched on demand only when you run."
        )
        return

    _render_report(
        stored_report,
        st.session_state.get("last_backtest_benchmark_series"),
    )

    col_review, col_robust = st.columns(2)
    with col_review:
        request_review = st.button(
            "Request mentor review", key="sl_request_review"
        )
    with col_robust:
        request_robustness = st.button("Analyze robustness", key="sl_request_robustness")

    if request_review:
        try:
            packet = review_backtest(stored_report)
        except (
            ProviderError,
            DomainError,
            ValueError,
            httpx.HTTPError,
            KeyError,
        ) as exc:
            st.session_state.pop("last_review_packet", None)
            st.error(f"Could not generate the backtest review: {exc}")
        else:
            st.session_state["last_review_packet"] = packet

    if request_robustness:
        context = st.session_state.get("last_backtest_context")
        if context is None:
            st.session_state.pop("last_review_packet", None)
            st.error(
                "No stored backtest context to analyze robustness; run the "
                "backtest again."
            )
        else:
            try:
                packet = review_strategy_robustness(
                    context["instrument"],
                    context["bars"],
                    context["strategy_name"],
                    context["params"],
                    services.costs,
                    context["calendar"],
                    context["config"],
                )
            except (
                ProviderError,
                DomainError,
                ValueError,
                httpx.HTTPError,
                KeyError,
            ) as exc:
                st.session_state.pop("last_review_packet", None)
                st.error(f"Could not analyze robustness: {exc}")
            else:
                st.session_state["last_review_packet"] = packet

    stored_packet: ReviewPacket | None = st.session_state.get("last_review_packet")
    if stored_packet is not None:
        _render_review_packet(stored_packet)


main()
