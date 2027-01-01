"""Strategy Lab page: configure and run deterministic single-asset backtests.

Network calls only happen inside the "Executar backtest" button handler. If the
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

st.set_page_config(page_title="Strategy Lab", layout="wide")

_INSTRUMENT_HELP = (
    "Exemplos: B3:PETR4, NASDAQ:AAPL, XETR:SAP, XTKS:7203, CRYPTO:BTCUSDT"
)

_SIZING_RULES: dict[str, SizingRule] = {
    "Fração fixa do patrimônio (fixed_fraction)": SizingRule.FIXED_FRACTION,
    "Valor fixo em caixa (fixed_cash)": SizingRule.FIXED_CASH,
    "Risco por operação (risk_per_trade)": SizingRule.RISK_PER_TRADE,
}

_KIND_LABELS: dict[ObservationKind, str] = {
    ObservationKind.STRENGTH: "Força",
    ObservationKind.RISK: "Risco",
    ObservationKind.QUESTION: "Pergunta",
    ObservationKind.EXERCISE: "Exercício",
}

_SIDE_LABELS: dict[OrderSide, str] = {
    OrderSide.BUY: "Compra",
    OrderSide.SELL: "Venda",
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
        ("Retorno total", format_percent(metrics.total_return)),
        ("CAGR (anualizado)", format_percent(metrics.cagr)),
        ("Volatilidade anualizada", format_percent(metrics.volatility)),
        ("Sharpe", _format_ratio(metrics.sharpe)),
        ("Sortino", _format_ratio(metrics.sortino)),
        ("Drawdown máximo", format_percent(metrics.max_drawdown)),
        ("Operações (trades)", str(metrics.trades)),
        ("Taxa de acerto", format_percent(metrics.win_rate)),
        ("Fator de lucro", _format_ratio(metrics.profit_factor)),
        ("Custos totais", format_money(metrics.total_costs)),
        ("P&L realizado", format_money(metrics.realized_pnl)),
        ("Exposição", format_percent(metrics.exposure)),
        ("Giro (turnover, múltiplo do patrimônio médio)", f"{metrics.turnover:.2f}"),
        (
            "Buy and hold (instrumento)",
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
                "Lado": _SIDE_LABELS.get(trade.side, trade.side.value),
                "Entrada (UTC)": trade.entry_time.isoformat(),
                "Saída (UTC)": trade.exit_time.isoformat(),
                "Preço de entrada": str(trade.entry_price),
                "Preço de saída": str(trade.exit_price),
                "Quantidade": str(trade.quantity),
                "P&L bruto": format_money(trade.gross_pnl),
                "Custos": format_money(trade.costs),
                "P&L líquido": format_money(trade.pnl),
                "Motivo entrada": trade.entry_reason or "",
                "Motivo saída": trade.exit_reason or "",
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
                "Data/hora (UTC)": order.created_at.isoformat(),
                "Lado": _SIDE_LABELS.get(order.side, order.side.value),
                "Quantidade": str(order.quantity),
                "Motivo": order.reason or "",
            }
        )
    return rows


def _cost_rows(report: BacktestReport) -> list[dict[str, str]]:
    model = report.result.cost_model
    return [
        {"Campo": "ID do modelo", "Valor": model.model_id},
        {"Campo": "Fonte", "Valor": model.source},
        {"Campo": "Data de vigência", "Valor": model.effective_date.isoformat()},
        {"Campo": "Comissão fixa", "Valor": str(model.commission_fixed)},
        {"Campo": "Comissão (bps)", "Valor": str(model.commission_bps)},
        {"Campo": "Taxas de exchange (bps)", "Valor": str(model.exchange_fee_bps)},
        {"Campo": "Slippage (bps)", "Valor": str(model.slippage_bps)},
    ]


def _render_report(report: BacktestReport, benchmark: pd.Series | None) -> None:
    result = report.result
    st.subheader("Relatório do backtest")
    st.caption(
        f"{result.instrument.id} — {result.instrument.name} | "
        f"estratégia: {result.strategy_name} | barras: {result.bars_count} | "
        f"capital inicial: {format_money(result.initial_cash)}"
    )

    st.subheader("Métricas")
    st.dataframe(
        pd.DataFrame(_metric_rows(report), columns=["Indicador", "Valor"]),
        hide_index=True,
    )

    st.subheader("Curva de patrimônio")
    st.plotly_chart(
        equity_chart(result.equity_curve, benchmark=benchmark),
        width="stretch",
    )

    st.subheader("Operações")
    trades = _trade_rows(report)
    if trades:
        st.dataframe(pd.DataFrame(trades), hide_index=True)
    else:
        st.info("Nenhuma operação concluída no período simulado.")

    st.subheader("Ordens rejeitadas")
    rejected = _rejected_order_rows(report)
    if rejected:
        st.dataframe(pd.DataFrame(rejected), hide_index=True)
    else:
        st.info("Nenhuma ordem rejeitada no período simulado.")

    st.subheader("Modelo de custos")
    st.dataframe(pd.DataFrame(_cost_rows(report)), hide_index=True)
    if result.cost_is_default:
        st.warning(
            "Atenção: foi usado o modelo de custos padrão (fallback). "
            "Substitua por custos verificados da corretora/venue em config/costs.toml "
            "antes de tirar conclusões."
        )
    else:
        st.info("Modelo de custos específico do instrumento (não é fallback).")

    st.subheader("Notas metodológicas")
    for note in report.methodology_notes:
        st.markdown(f"- {note}")

    st.subheader("Proveniência dos dados")
    st.dataframe(
        pd.DataFrame(provenance_rows(result.provenance)), hide_index=True
    )


def _render_review_packet(packet: ReviewPacket) -> None:
    st.subheader("Revisão pedagógica")
    rows = [
        {
            "Tipo": _KIND_LABELS.get(observation.kind, observation.kind.value),
            "Código": observation.code,
            "Título": observation.title,
            "Detalhe": observation.detail,
        }
        for observation in packet.observations
    ]
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True)
    else:
        st.info("Nenhuma observação pedagógica foi gerada para este pacote.")
    st.info(
        "Este pacote de revisão fica disponível na página Mentor, onde você pode "
        "gerar uma revisão completa e conversar sobre os resultados. Conteúdo "
        "educacional, não é recomendação de investimento."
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
        st.error("Informe o identificador do instrumento (ex.: B3:PETR4).")
        return
    if start_day > end_day:
        st.error("A data inicial deve ser anterior ou igual à data final.")
        return
    if not math.isfinite(initial_cash) or initial_cash <= 0:
        st.error("O capital inicial deve ser maior que zero.")
        return
    if not math.isfinite(sizing_value) or sizing_value <= 0:
        st.error("O valor de dimensionamento deve ser maior que zero.")
        return
    if not (0.0 <= max_position_weight <= 1.0) or not (0.0 <= max_drawdown <= 1.0):
        st.error("Os limites de risco devem estar entre 0 e 1 (0 desativa o limite).")
        return

    cdi_series: MacroSeries | None = None
    try:
        instrument = services.router.get_instrument(instrument_id)
        if instrument is None:
            st.error(f"Instrumento desconhecido ou não suportado: {instrument_id}.")
            return
        start_dt, end_dt = date_range_to_utc_window(
            start_day, end_day, instrument.venue.timezone
        )
        bars = services.router.get_bars(
            instrument_id, Timeframe.D1, start_dt, end_dt, AdjustmentPolicy.RAW
        )
        if not bars.bars:
            st.error(
                "Nenhuma barra retornada para o período solicitado; não há dados "
                "suficientes para executar o backtest."
            )
            return
        if compare_cdi:
            try:
                cdi_series = services.macro.get_series(
                    SERIES_CDI_DAILY, start_day, end_day
                )
            except (ProviderError, DomainError, ValueError, httpx.HTTPError) as exc:
                st.warning(
                    f"Não foi possível obter o benchmark CDI ({exc}); o backtest "
                    "será executado sem benchmark."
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
                "Proventos e desdobramentos indisponíveis no provedor para este "
                "instrumento: o resultado é retorno apenas de preço (price-return "
                "only); dividendos e splits podem estar ausentes."
            )
    except DataQualityError as exc:
        st.error(f"Os dados falharam na validação de qualidade: {exc}")
        return
    except InsufficientDataError as exc:
        st.error(f"Dados insuficientes para o backtest: {exc}")
        return
    except (ProviderError, DomainError, ValueError, httpx.HTTPError, KeyError) as exc:
        st.error(f"Não foi possível executar o backtest: {exc}")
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
    st.title("Strategy Lab")
    st.write(
        "Configure e execute backtests determinísticos de estratégias sobre dados "
        "históricos, com custos explícitos, controles de risco, benchmark CDI "
        "opcional e revisão pedagógica. Nenhuma ordem real é executada e "
        "desempenho passado não garante resultados futuros."
    )

    st.subheader("Dados e período")
    instrument_id = st.text_input(
        "Instrumento",
        value="B3:PETR4",
        help=_INSTRUMENT_HELP,
        key="sl_instrument",
    )
    col_start, col_end, col_tf = st.columns(3)
    with col_start:
        start_date = st.date_input(
            "Data inicial", value=date(2023, 1, 1), key="sl_start"
        )
    with col_end:
        end_date = st.date_input("Data final", value=date.today(), key="sl_end")
    with col_tf:
        st.selectbox(
            "Timeframe",
            options=["D1 (diário)"],
            index=0,
            key="sl_timeframe",
            disabled=True,
        )
    col_cash, col_cdi = st.columns(2)
    with col_cash:
        initial_cash = float(
            st.number_input(
                "Capital inicial",
                min_value=0.01,
                value=1000.0,
                step=100.0,
                format="%.2f",
                key="sl_initial_cash",
            )
        )
    with col_cdi:
        compare_cdi = st.checkbox(
            "Comparar com CDI", value=True, key="sl_compare_cdi"
        )

    st.subheader("Estratégia")
    strategy_infos = list_strategies()
    strategy_labels = {
        f"{info.title_pt} ({info.name})": info for info in strategy_infos
    }
    selected_label = st.selectbox(
        "Estratégia",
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

    st.subheader("Controles de risco")
    col_rule, col_size = st.columns(2)
    with col_rule:
        sizing_rule_label = st.selectbox(
            "Regra de dimensionamento",
            options=list(_SIZING_RULES),
            index=0,
            key="sl_sizing_rule",
        )
    with col_size:
        sizing_value = float(
            st.number_input(
                "Valor de dimensionamento",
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
                "Peso máximo da posição (0 = desativado)",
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
                "Drawdown máximo (0 = desativado)",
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
            "Permitir venda a descoberto (short)", value=False, key="sl_allow_short"
        )

    if st.button("Executar backtest", key="sl_run_backtest"):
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
            "Configure os parâmetros e clique em “Executar backtest” para gerar o "
            "relatório com métricas, curva de patrimônio, operações, ordens "
            "rejeitadas, modelo de custos, notas metodológicas e proveniência. Os "
            "dados históricos são obtidos sob demanda apenas ao executar."
        )
        return

    _render_report(
        stored_report,
        st.session_state.get("last_backtest_benchmark_series"),
    )

    col_review, col_robust = st.columns(2)
    with col_review:
        request_review = st.button(
            "Pedir revisão ao mentor", key="sl_request_review"
        )
    with col_robust:
        request_robustness = st.button("Analisar robustez", key="sl_request_robustness")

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
            st.error(f"Não foi possível gerar a revisão do backtest: {exc}")
        else:
            st.session_state["last_review_packet"] = packet

    if request_robustness:
        context = st.session_state.get("last_backtest_context")
        if context is None:
            st.session_state.pop("last_review_packet", None)
            st.error(
                "Não há contexto de backtest armazenado para analisar a robustez; "
                "execute o backtest novamente."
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
                st.error(f"Não foi possível analisar a robustez: {exc}")
            else:
                st.session_state["last_review_packet"] = packet

    stored_packet: ReviewPacket | None = st.session_state.get("last_review_packet")
    if stored_packet is not None:
        _render_review_packet(stored_packet)


main()
