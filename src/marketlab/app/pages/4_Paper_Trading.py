"""Paper Trading page: persistent simulated accounts, orders and mentor review.

Network calls only happen inside button handlers ("Atualizar cotação",
"Enviar ordem", "Processar ordens abertas", "Avaliar agora" and the mentor
review when no stored snapshot is available). Rendering never fetches quotes,
never fabricates prices and never places orders automatically. No real order
execution occurs: everything is simulated against the latest provider quote.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from decimal import Decimal

import httpx
import pandas as pd
import streamlit as st

from marketlab.app.container import AppServices, build_services
from marketlab.app.viewmodels import (
    format_money,
    orders_frame,
    trades_frame,
)
from marketlab.domain.errors import DomainError
from marketlab.domain.execution import Order, OrderSide, OrderStatus, OrderType
from marketlab.domain.market_data import DelayStatus, Quote
from marketlab.domain.money import Money
from marketlab.domain.risk import RiskConfig, SizingRule
from marketlab.mentor.diagnostics import review_paper_portfolio
from marketlab.mentor.models import ObservationKind, ReviewPacket
from marketlab.paper import PaperSnapshot, PaperTradingService
from marketlab.ports.market_data import ProviderError
from marketlab.storage.repositories import PaperAccount
from marketlab.strategies import list_strategies

st.set_page_config(page_title="Paper Trading", layout="wide")

_INSTRUMENT_HELP = "Exemplos: B3:PETR4, NASDAQ:AAPL, CRYPTO:BTCUSDT"
_CURRENCIES: tuple[str, ...] = ("BRL", "USD", "USDT")

_SIZING_RULES: dict[str, SizingRule] = {
    "Fração fixa do patrimônio (fixed_fraction)": SizingRule.FIXED_FRACTION,
    "Valor fixo em caixa (fixed_cash)": SizingRule.FIXED_CASH,
    "Risco por operação (risk_per_trade)": SizingRule.RISK_PER_TRADE,
}

_SIDES: dict[str, OrderSide] = {
    "Compra": OrderSide.BUY,
    "Venda": OrderSide.SELL,
}
_SIDE_LABELS: dict[OrderSide, str] = {
    OrderSide.BUY: "Compra",
    OrderSide.SELL: "Venda",
}
_ORDER_TYPES: dict[str, OrderType] = {
    "Mercado": OrderType.MARKET,
    "Limitada": OrderType.LIMIT,
}
_ORDER_TYPE_LABELS: dict[OrderType, str] = {
    OrderType.MARKET: "Mercado",
    OrderType.LIMIT: "Limitada",
}
_DELAY_LABELS: dict[DelayStatus, str] = {
    DelayStatus.REALTIME: "tempo real",
    DelayStatus.DELAYED: "atrasado",
    DelayStatus.END_OF_DAY: "fim de dia",
    DelayStatus.UNKNOWN: "desconhecido",
}
_KIND_LABELS: dict[ObservationKind, str] = {
    ObservationKind.STRENGTH: "Força",
    ObservationKind.RISK: "Risco",
    ObservationKind.QUESTION: "Pergunta",
    ObservationKind.EXERCISE: "Exercício",
}

_HANDLED_ERRORS = (ProviderError, DomainError, ValueError, httpx.HTTPError, KeyError)
_SNAPSHOT_KEY = "last_paper_snapshot"
_REVIEW_KEY = "last_review_packet"
_REVIEW_QUOTE_KEY = "last_review_quote"
_STRATEGY_RESULT_KEY = "pt_strategy_result"
_FLASH_KEY = "pt_flash_success"


def _push_flash(level: str, message: str) -> None:
    """Queue a message to be rendered on the next script rerun."""
    current = st.session_state.get(_FLASH_KEY)
    items: list[tuple[str, str]] = list(current) if isinstance(current, list) else []
    items.append((level, message))
    st.session_state[_FLASH_KEY] = items


@st.cache_resource
def _get_services() -> AppServices:
    return build_services()


def _build_service(services: AppServices) -> PaperTradingService:
    return PaperTradingService(
        repository=services.paper_repository,
        provider=services.router,
        cost_schedule=services.costs,
    )


def _account_rows(accounts: Sequence[PaperAccount]) -> list[dict[str, str]]:
    return [
        {
            "ID": account.id[:8],
            "Nome": account.name,
            "Instrumento": account.instrument_id,
            "Moeda": account.base_currency,
            "Capital inicial": format_money(account.initial_cash),
            "Criada em (UTC)": account.created_at.isoformat(),
        }
        for account in accounts
    ]


def _report_order_result(order: Order) -> None:
    side_label = _SIDE_LABELS.get(order.side, order.side.value)
    type_label = _ORDER_TYPE_LABELS.get(order.order_type, order.order_type.value)
    summary = f"{side_label} {order.quantity} {order.instrument_id} ({type_label})"
    if order.status is OrderStatus.FILLED:
        price_text = (
            "n/d" if order.avg_fill_price is None else f"{order.avg_fill_price:.2f}"
        )
        st.success(
            f"Ordem executada: {summary} a {price_text} (id {order.order_id[:8]})."
        )
    elif order.status is OrderStatus.PENDING:
        st.info(
            f"Ordem pendente registrada: {summary} (id {order.order_id[:8]}). "
            "Use “Processar ordens abertas” para tentar executá-la novamente."
        )
    elif order.status is OrderStatus.REJECTED:
        reason = order.reason or "motivo não informado"
        st.error(f"Ordem rejeitada: {summary}. Motivo: {reason}.")
    else:
        st.info(f"Ordem em status {order.status.value}: {summary}.")


def _render_snapshot(snapshot: PaperSnapshot) -> None:
    quote = snapshot.quote
    delay_label = _DELAY_LABELS.get(quote.delay_status, quote.delay_status.value)
    st.markdown(
        f"**Cotação:** {quote.price:.2f} {snapshot.base_currency} | "
        f"**Provedor:** {quote.provider_id} | "
        f"**Horário (UTC):** {quote.timestamp.isoformat()} | "
        f"**Atraso:** {delay_label}"
    )

    col_cash, col_equity, col_real, col_unreal = st.columns(4)
    with col_cash:
        st.metric("Caixa", format_money(snapshot.cash))
    with col_equity:
        st.metric("Patrimônio", format_money(snapshot.equity))
    with col_real:
        st.metric("P&L realizado", format_money(snapshot.realized_pnl))
    with col_unreal:
        st.metric("P&L não realizado", format_money(snapshot.unrealized_pnl))

    st.markdown("**Posições**")
    if snapshot.positions:
        positions_df = pd.DataFrame(
            [
                {
                    "instrument_id": position.instrument_id,
                    "quantity": str(position.quantity),
                    "avg_price": str(position.avg_price),
                    "market_price": str(position.market_price),
                    "market_value": format_money(position.market_value),
                    "unrealized_pnl": format_money(position.unrealized_pnl),
                }
                for position in snapshot.positions
            ]
        )
        st.dataframe(positions_df, hide_index=True)
    else:
        st.info("Nenhuma posição aberta nesta conta.")

    st.markdown("**Ordens**")
    if snapshot.orders:
        st.dataframe(orders_frame(snapshot.orders), hide_index=True)
    else:
        st.info("Nenhuma ordem registrada nesta conta.")

    st.markdown("**Operações encerradas**")
    if snapshot.trades:
        st.dataframe(trades_frame(snapshot.trades), hide_index=True)
    else:
        st.info("Nenhuma operação encerrada nesta conta.")


def _render_strategy_result(selected_account_id: str) -> None:
    result = st.session_state.get(_STRATEGY_RESULT_KEY)
    if not isinstance(result, dict):
        return
    if result.get("account_id") != selected_account_id:
        return
    orders = result.get("orders")
    if not isinstance(orders, list):
        return
    if orders:
        st.dataframe(orders_frame(orders), hide_index=True)
    else:
        st.info(
            "Nenhuma ordem criada: a estratégia não gerou novo sinal (HOLD), a "
            "barra já havia sido avaliada (cursor) ou o sinal foi filtrado pelos "
            "controles de risco."
        )


def _render_review_packet(packet: ReviewPacket) -> None:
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
        st.info("Nenhuma observação pedagógica foi gerada para esta carteira.")
    st.info(
        "Este pacote de revisão fica disponível na página Mentor, onde você pode "
        "gerar uma revisão completa e conversar sobre os resultados. Conteúdo "
        "educacional, não é recomendação de investimento."
    )


def main() -> None:
    services = _get_services()
    st.title("Paper Trading")
    st.write(
        "Simule contas, ordens e estratégias com dados de mercado reais e "
        "persistência local. Nenhuma ordem real é executada: todas as ordens "
        "são simuladas contra a última cotação do provedor, com custos "
        "explícitos do modelo configurado."
    )

    flashes = st.session_state.pop(_FLASH_KEY, None)
    if flashes:
        items = (
            flashes
            if isinstance(flashes, list)
            else [("success", str(flashes))]
        )
        for level, message in items:
            if level == "error":
                st.error(message)
            elif level == "info":
                st.info(message)
            else:
                st.success(message)

    st.subheader("Contas")
    accounts = services.paper_repository.list_accounts()
    if accounts:
        st.dataframe(pd.DataFrame(_account_rows(accounts)), hide_index=True)
    else:
        st.info("Nenhuma conta cadastrada ainda. Crie uma conta abaixo para começar.")

    name = st.text_input("Nome da conta", value="Minha conta", key="pt_account_name")
    instrument_id = st.text_input(
        "Instrumento da conta",
        value="B3:PETR4",
        help=_INSTRUMENT_HELP,
        key="pt_new_instrument",
    )
    col_cash, col_currency = st.columns(2)
    with col_cash:
        initial_cash = float(
            st.number_input(
                "Capital inicial",
                min_value=0.01,
                value=1000.0,
                step=100.0,
                format="%.2f",
                key="pt_new_cash",
            )
        )
    with col_currency:
        currency = st.selectbox(
            "Moeda da conta",
            options=list(_CURRENCIES),
            index=0,
            key="pt_new_currency",
        )
    st.caption(
        "A moeda da conta deve ser a moeda de cotação do instrumento; "
        "uma conta = um instrumento."
    )
    if st.button("Criar conta", key="pt_create_account"):
        try:
            if not name.strip():
                raise ValueError("informe um nome para a conta")
            if not instrument_id.strip():
                raise ValueError("informe o identificador do instrumento")
            created = _build_service(services).create_account(
                name.strip(),
                instrument_id.strip(),
                Money(Decimal(str(initial_cash)), currency),
            )
        except _HANDLED_ERRORS as exc:
            st.error(f"Não foi possível criar a conta: {exc}")
        else:
            _push_flash(
                "success",
                f"Conta “{created.name}” criada para {created.instrument_id} "
                f"({created.base_currency}).",
            )
            st.rerun()

    if not accounts:
        st.info("Nenhuma conta cadastrada. Crie uma conta acima para começar.")
        return

    base_labels = [
        f"{account.name} — {account.instrument_id} ({account.base_currency})"
        for account in accounts
    ]
    label_counts = Counter(base_labels)
    account_options: dict[str, PaperAccount] = {}
    for account, base_label in zip(accounts, base_labels, strict=True):
        label = (
            base_label
            if label_counts[base_label] == 1
            else f"{base_label} [{account.id[:8]}]"
        )
        if label in account_options:
            label = f"{base_label} [{account.id}]"
        account_options[label] = account
    selected_label = st.selectbox(
        "Conta", options=list(account_options), key="pt_account"
    )
    selected_account = account_options[selected_label]
    service = _build_service(services)

    st.subheader("Cotações e posições")
    if st.button("Atualizar cotação", key="pt_refresh_quote"):
        try:
            snapshot = service.snapshot(selected_account.id)
        except _HANDLED_ERRORS as exc:
            st.session_state.pop(_SNAPSHOT_KEY, None)
            st.error(f"Não foi possível obter a cotação: {exc}")
        else:
            st.session_state[_SNAPSHOT_KEY] = snapshot
    stored_snapshot = st.session_state.get(_SNAPSHOT_KEY)
    if (
        isinstance(stored_snapshot, PaperSnapshot)
        and stored_snapshot.account_id == selected_account.id
    ):
        _render_snapshot(stored_snapshot)
    else:
        st.info(
            "Clique em “Atualizar cotação” para consultar a última cotação e o "
            "snapshot da carteira (caixa, patrimônio, posições, ordens e operações)."
        )

    st.subheader("Ordens manuais")
    st.caption(
        "Simulação: ordens são executadas ao último preço disponível, mesmo "
        "fora do horário de negociação da bolsa (veja a proveniência da cotação)."
    )
    col_side, col_qty, col_type = st.columns(3)
    with col_side:
        side_label = st.selectbox(
            "Lado", options=list(_SIDES), index=0, key="pt_order_side"
        )
    with col_qty:
        quantity = float(
            st.number_input(
                "Quantidade",
                min_value=0.00000001,
                value=1.0,
                step=1.0,
                format="%.8f",
                key="pt_order_qty",
            )
        )
    with col_type:
        order_type_label = st.selectbox(
            "Tipo de ordem",
            options=list(_ORDER_TYPES),
            index=0,
            key="pt_order_type",
        )
    order_type = _ORDER_TYPES[order_type_label]
    limit_price: float | None = None
    if order_type is OrderType.LIMIT:
        limit_price = float(
            st.number_input(
                "Preço limite",
                min_value=0.00000001,
                value=10.0,
                step=0.01,
                format="%.2f",
                key="pt_limit_price",
            )
        )
    if st.button("Enviar ordem", key="pt_submit_order"):
        limit_value = (
            Decimal(str(limit_price))
            if order_type is OrderType.LIMIT and limit_price is not None
            else None
        )
        try:
            order = service.place_order(
                selected_account.id,
                _SIDES[side_label],
                Decimal(str(quantity)),
                order_type,
                limit_price=limit_value,
            )
        except _HANDLED_ERRORS as exc:
            st.error(f"Não foi possível enviar a ordem: {exc}")
        else:
            # Persisted state changed; drop the cached snapshot so the stale
            # portfolio is not shown until the user refreshes the quote.
            st.session_state.pop(_SNAPSHOT_KEY, None)
            _report_order_result(order)

    st.subheader("Ordens abertas")
    pending_orders = [
        order
        for order in services.paper_repository.list_orders(selected_account.id)
        if order.status is OrderStatus.PENDING
    ]
    if pending_orders:
        st.dataframe(orders_frame(pending_orders), hide_index=True)
    else:
        st.info("Nenhuma ordem aberta (pendente) nesta conta.")

    if st.button("Processar ordens abertas", key="pt_process_open"):
        try:
            touched = service.process_open_orders(selected_account.id)
        except _HANDLED_ERRORS as exc:
            st.error(f"Não foi possível processar as ordens abertas: {exc}")
        else:
            filled = [o for o in touched if o.status is OrderStatus.FILLED]
            rejected = [o for o in touched if o.status is OrderStatus.REJECTED]
            if not touched:
                _push_flash(
                    "info",
                    "Nenhuma ordem pendente foi executável na cotação atual.",
                )
            else:
                if filled:
                    _push_flash(
                        "success",
                        f"{len(filled)} ordem(ns) executada(s) na cotação atual.",
                    )
                if rejected:
                    details = "; ".join(
                        f"{o.order_id[:8]}: {o.reason or 'sem motivo'}"
                        for o in rejected
                    )
                    _push_flash(
                        "error",
                        f"{len(rejected)} ordem(ns) rejeitada(s): {details}.",
                    )
            st.session_state.pop(_SNAPSHOT_KEY, None)
            st.rerun()

    for pending in pending_orders:
        cols = st.columns([4, 1, 1, 1, 1])
        cols[0].write(
            f"Ordem {pending.order_id[:8]} — "
            f"{_SIDE_LABELS.get(pending.side, pending.side.value)} "
            f"{pending.quantity} @ limite {pending.limit_price}"
        )
        if cols[4].button("Cancelar", key=f"pt_cancel_{pending.order_id}"):
            try:
                service.cancel_order(selected_account.id, pending.order_id)
            except _HANDLED_ERRORS as exc:
                st.error(f"Não foi possível cancelar a ordem: {exc}")
            else:
                _push_flash("success", f"Ordem {pending.order_id[:8]} cancelada.")
                st.session_state.pop(_SNAPSHOT_KEY, None)
                st.rerun()

    st.subheader("Estratégia")
    strategy_infos = list_strategies()
    strategy_labels = {
        f"{info.title_pt} ({info.name})": info for info in strategy_infos
    }
    selected_strategy_label = st.selectbox(
        "Estratégia",
        options=list(strategy_labels),
        index=0,
        key="pt_strategy",
    )
    selected_strategy = strategy_labels[selected_strategy_label]
    st.caption(selected_strategy.description_pt)
    params_text = st.text_area(
        "Parâmetros (JSON)",
        value="{}",
        key="pt_strategy_params",
        help='Objeto JSON com os parâmetros da estratégia; use "{}" para os padrões.',
    )
    col_rule, col_size = st.columns(2)
    with col_rule:
        sizing_rule_label = st.selectbox(
            "Regra de dimensionamento",
            options=list(_SIZING_RULES),
            index=0,
            key="pt_sizing_rule",
        )
    with col_size:
        sizing_value = float(
            st.number_input(
                "Valor de dimensionamento",
                min_value=0.0001,
                value=0.95,
                step=0.05,
                format="%.4f",
                key="pt_sizing_value",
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
                key="pt_max_position_weight",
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
                key="pt_max_drawdown",
            )
        )
    with col_short:
        allow_short = st.checkbox(
            "Permitir venda a descoberto (short)",
            value=False,
            key="pt_allow_short",
        )

    if st.button("Avaliar agora", key="pt_evaluate_strategy"):
        st.session_state.pop(_STRATEGY_RESULT_KEY, None)
        try:
            parsed = json.loads(params_text) if params_text.strip() else {}
        except json.JSONDecodeError as exc:
            st.error(f"Parâmetros JSON inválidos: {exc}")
        else:
            if not isinstance(parsed, dict):
                st.error("Os parâmetros devem ser um objeto JSON (dicionário).")
            else:
                try:
                    risk = RiskConfig(
                        sizing_rule=_SIZING_RULES[sizing_rule_label],
                        sizing_value=Decimal(str(sizing_value)),
                        max_position_weight=(
                            Decimal(str(max_position_weight))
                            if max_position_weight > 0.0
                            else None
                        ),
                        max_drawdown=(
                            Decimal(str(max_drawdown))
                            if max_drawdown > 0.0
                            else None
                        ),
                        allow_short=allow_short,
                    )
                    created_orders = service.evaluate_strategy(
                        selected_account.id,
                        selected_strategy.name,
                        parsed,
                        risk=risk,
                    )
                except _HANDLED_ERRORS as exc:
                    st.error(f"Não foi possível avaliar a estratégia: {exc}")
                else:
                    st.session_state[_STRATEGY_RESULT_KEY] = {
                        "account_id": selected_account.id,
                        "strategy_name": selected_strategy.name,
                        "orders": created_orders,
                    }
    _render_strategy_result(selected_account.id)

    st.subheader("Mentor")
    if st.button(
        "Revisar minha carteira com o mentor", key="pt_mentor_review"
    ):
        try:
            review_snapshot = service.snapshot(selected_account.id)
        except _HANDLED_ERRORS as exc:
            st.session_state.pop(_REVIEW_KEY, None)
            st.session_state.pop(_REVIEW_QUOTE_KEY, None)
            st.error(
                "Não foi possível obter o snapshot atual da carteira para a "
                f"revisão: {exc}"
            )
        else:
            try:
                review_packet = review_paper_portfolio(review_snapshot)
            except _HANDLED_ERRORS as exc:
                st.session_state.pop(_REVIEW_KEY, None)
                st.session_state.pop(_REVIEW_QUOTE_KEY, None)
                st.error(f"Não foi possível gerar a revisão da carteira: {exc}")
            else:
                st.session_state[_SNAPSHOT_KEY] = review_snapshot
                st.session_state[_REVIEW_KEY] = review_packet
                st.session_state[_REVIEW_QUOTE_KEY] = review_snapshot.quote
    stored_packet = st.session_state.get(_REVIEW_KEY)
    if (
        isinstance(stored_packet, ReviewPacket)
        and stored_packet.subject == "paper_trading"
        and stored_packet.subject_id == selected_account.id
    ):
        review_quote = st.session_state.get(_REVIEW_QUOTE_KEY)
        if isinstance(review_quote, Quote):
            delay_label = _DELAY_LABELS.get(
                review_quote.delay_status, review_quote.delay_status.value
            )
            st.markdown(
                f"**Snapshot analisado:** {review_quote.price:.2f} "
                f"{selected_account.base_currency} | "
                f"**Provedor:** {review_quote.provider_id} | "
                f"**Horário (UTC):** {review_quote.timestamp.isoformat()} | "
                f"**Atraso:** {delay_label}"
            )
        _render_review_packet(stored_packet)
    else:
        st.caption(
            "Gere uma revisão pedagógica determinística do snapshot atual da "
            "carteira. O pacote completo fica disponível na página Mentor."
        )


main()
