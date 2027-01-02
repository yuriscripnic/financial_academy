"""Paper Trading page: persistent simulated accounts, orders and mentor review.

Network calls only happen inside button handlers ("Refresh quote", "Send
order", "Process open orders", "Evaluate now" and the mentor review when no
stored snapshot is available). Rendering never fetches quotes, never
fabricates prices and never places orders automatically. No real order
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

st.set_page_config(page_title="Paper Trading (Simulação)", layout="wide")

_INSTRUMENT_HELP = "Examples: B3:PETR4, NASDAQ:AAPL, CRYPTO:BTCUSDT"
_CURRENCIES: tuple[str, ...] = ("BRL", "USD", "USDT")

_SIZING_RULES: dict[str, SizingRule] = {
    "Fixed fraction of equity (fração fixa do patrimônio, fixed_fraction)": (
        SizingRule.FIXED_FRACTION
    ),
    "Fixed cash amount (valor fixo em caixa, fixed_cash)": SizingRule.FIXED_CASH,
    "Risk per trade (risco por operação, risk_per_trade)": SizingRule.RISK_PER_TRADE,
}

_SIDES: dict[str, OrderSide] = {
    "Buy (Compra)": OrderSide.BUY,
    "Sell (Venda)": OrderSide.SELL,
}
_SIDE_LABELS: dict[OrderSide, str] = {
    OrderSide.BUY: "Buy (Compra)",
    OrderSide.SELL: "Sell (Venda)",
}
_ORDER_TYPES: dict[str, OrderType] = {
    "Market (Mercado)": OrderType.MARKET,
    "Limit (Limitada)": OrderType.LIMIT,
}
_ORDER_TYPE_LABELS: dict[OrderType, str] = {
    OrderType.MARKET: "Market (Mercado)",
    OrderType.LIMIT: "Limit (Limitada)",
}
_DELAY_LABELS: dict[DelayStatus, str] = {
    DelayStatus.REALTIME: "real-time",
    DelayStatus.DELAYED: "delayed",
    DelayStatus.END_OF_DAY: "end of day",
    DelayStatus.UNKNOWN: "unknown",
}
_KIND_LABELS: dict[ObservationKind, str] = {
    ObservationKind.STRENGTH: "Strength (Força)",
    ObservationKind.RISK: "Risk (Risco)",
    ObservationKind.QUESTION: "Question (Pergunta)",
    ObservationKind.EXERCISE: "Exercise (Exercício)",
}
_REASON_LABELS: dict[str, str] = {
    "insufficient_cash": "Insufficient cash (caixa insuficiente) [insufficient_cash]",
    "outside_session": "Outside session (fora do pregão) [outside_session]",
    "not_shortable": (
        "Short selling not allowed (venda a descoberto não permitida) [not_shortable]"
    ),
    "short_disabled": (
        "Short selling disabled (venda a descoberto desativada) [short_disabled]"
    ),
    "insufficient_position": (
        "Insufficient position (posição insuficiente) [insufficient_position]"
    ),
    "invalid_quantity": "Invalid quantity (quantidade inválida) [invalid_quantity]",
    "invalid_price": "Invalid price (preço inválido) [invalid_price]",
    "below_min_size": "Below minimum size (abaixo do tamanho mínimo) [below_min_size]",
    "max_drawdown_halt": (
        "Max drawdown halt (bloqueio por queda máxima) [max_drawdown_halt]"
    ),
    "max_daily_loss_halt": (
        "Daily loss limit hit (limite de perda diária) [max_daily_loss_halt]"
    ),
    "resized_to_limit": "Resized to limit (ajustada ao limite) [resized_to_limit]",
}


def _reason_text(code: str) -> str:
    return _REASON_LABELS.get(code, code)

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
            "Name": account.name,
            "Instrument": account.instrument_id,
            "Currency": account.base_currency,
            "Initial cash": format_money(account.initial_cash),
            "Created at (UTC)": account.created_at.isoformat(),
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
            f"Order executed: {summary} at {price_text} (id {order.order_id[:8]})."
        )
    elif order.status is OrderStatus.PENDING:
        st.info(
            f"Pending order registered: {summary} (id {order.order_id[:8]}). "
            "Use “Process open orders” to try to fill it again."
        )
    elif order.status is OrderStatus.REJECTED:
        reason = _reason_text(order.reason) if order.reason else "reason not informed"
        st.error(f"Order rejected: {summary}. Reason: {reason}.")
    else:
        st.info(f"Order in status {order.status.value}: {summary}.")


def _render_snapshot(snapshot: PaperSnapshot) -> None:
    quote = snapshot.quote
    delay_label = _DELAY_LABELS.get(quote.delay_status, quote.delay_status.value)
    st.markdown(
        f"**Quote (cotação):** {quote.price:.2f} {snapshot.base_currency} | "
        f"**Provider:** {quote.provider_id} | "
        f"**Timestamp (UTC):** {quote.timestamp.isoformat()} | "
        f"**Delay:** {delay_label}"
    )

    col_cash, col_equity, col_real, col_unreal = st.columns(4)
    with col_cash:
        st.metric("Cash (caixa)", format_money(snapshot.cash))
    with col_equity:
        st.metric("Equity (patrimônio)", format_money(snapshot.equity))
    with col_real:
        st.metric("Realized P&L", format_money(snapshot.realized_pnl))
    with col_unreal:
        st.metric("Unrealized P&L", format_money(snapshot.unrealized_pnl))

    st.markdown("**Positions (posições)**")
    if snapshot.positions:
        positions_df = pd.DataFrame(
            [
                {
                    "Instrument": position.instrument_id,
                    "Quantity": str(position.quantity),
                    "Avg price": str(position.avg_price),
                    "Market price": str(position.market_price),
                    "Market value": format_money(position.market_value),
                    "Unrealized P&L": format_money(position.unrealized_pnl),
                }
                for position in snapshot.positions
            ]
        )
        st.dataframe(positions_df, hide_index=True)
    else:
        st.info("No open positions in this account.")

    st.markdown("**Orders (ordens)**")
    if snapshot.orders:
        st.dataframe(orders_frame(snapshot.orders), hide_index=True)
    else:
        st.info("No orders recorded in this account.")

    st.markdown("**Closed trades (operações encerradas)**")
    if snapshot.trades:
        st.dataframe(trades_frame(snapshot.trades), hide_index=True)
    else:
        st.info("No closed trades in this account.")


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
            "No orders created: the strategy did not generate a new signal "
            "(HOLD), the bar was already evaluated (cursor), or the signal was "
            "filtered by the risk controls."
        )


def _render_review_packet(packet: ReviewPacket) -> None:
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
        st.info("No pedagogical observations were generated for this portfolio.")
    st.info(
        "This review packet is available on the Mentor page, where you can "
        "generate a full review and chat about the results. Educational "
        "content — not investment advice (não é recomendação de investimento)."
    )


def main() -> None:
    services = _get_services()
    st.title("Paper Trading (Simulação)")
    st.write(
        "Simulate accounts, orders and strategies with real market data and "
        "local persistence. No real order is executed: all orders are "
        "simulated against the latest provider quote (cotação), with explicit "
        "costs from the configured model."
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

    st.subheader("Accounts (Contas)")
    accounts = services.paper_repository.list_accounts()
    if accounts:
        st.dataframe(pd.DataFrame(_account_rows(accounts)), hide_index=True)
    else:
        st.info("No accounts yet. Create one below to get started.")

    name = st.text_input(
        "Account name", value="My account", key="pt_account_name"
    )
    instrument_id = st.text_input(
        "Account instrument",
        value="B3:PETR4",
        help=_INSTRUMENT_HELP,
        key="pt_new_instrument",
    )
    col_cash, col_currency = st.columns(2)
    with col_cash:
        initial_cash = float(
            st.number_input(
                "Initial cash (caixa)",
                min_value=0.01,
                value=1000.0,
                step=100.0,
                format="%.2f",
                key="pt_new_cash",
            )
        )
    with col_currency:
        currency = st.selectbox(
            "Account currency",
            options=list(_CURRENCIES),
            index=0,
            key="pt_new_currency",
        )
    st.caption(
        "The account currency must be the instrument's quote currency "
        "(moeda de cotação); one account = one instrument."
    )
    if st.button("Create account", key="pt_create_account"):
        try:
            if not name.strip():
                raise ValueError("enter an account name")
            if not instrument_id.strip():
                raise ValueError("enter the instrument identifier")
            created = _build_service(services).create_account(
                name.strip(),
                instrument_id.strip(),
                Money(Decimal(str(initial_cash)), currency),
            )
        except _HANDLED_ERRORS as exc:
            st.error(f"Could not create the account: {exc}")
        else:
            _push_flash(
                "success",
                f"Account “{created.name}” created for {created.instrument_id} "
                f"({created.base_currency}).",
            )
            st.rerun()

    if not accounts:
        st.info("No accounts registered. Create an account above to get started.")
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
        "Account", options=list(account_options), key="pt_account"
    )
    selected_account = account_options[selected_label]
    service = _build_service(services)

    st.subheader("Quotes and positions (Cotações e posições)")
    if st.button("Refresh quote", key="pt_refresh_quote"):
        try:
            snapshot = service.snapshot(selected_account.id)
        except _HANDLED_ERRORS as exc:
            st.session_state.pop(_SNAPSHOT_KEY, None)
            st.error(f"Could not fetch the quote: {exc}")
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
            "Click “Refresh quote” to fetch the latest quote and the portfolio "
            "snapshot (cash / caixa, equity / patrimônio, positions, orders and "
            "trades)."
        )

    st.subheader("Manual orders (Ordens manuais)")
    st.caption(
        "Simulation: orders are executed at the latest available price, even "
        "outside the exchange trading session (see the quote provenance / "
        "proveniência)."
    )
    col_side, col_qty, col_type = st.columns(3)
    with col_side:
        side_label = st.selectbox(
            "Side", options=list(_SIDES), index=0, key="pt_order_side"
        )
    with col_qty:
        quantity = float(
            st.number_input(
                "Quantity",
                min_value=0.00000001,
                value=1.0,
                step=1.0,
                format="%.8f",
                key="pt_order_qty",
            )
        )
    with col_type:
        order_type_label = st.selectbox(
            "Order type",
            options=list(_ORDER_TYPES),
            index=0,
            key="pt_order_type",
        )
    order_type = _ORDER_TYPES[order_type_label]
    limit_price: float | None = None
    if order_type is OrderType.LIMIT:
        limit_price = float(
            st.number_input(
                "Limit price",
                min_value=0.00000001,
                value=10.0,
                step=0.01,
                format="%.2f",
                key="pt_limit_price",
            )
        )
    if st.button("Send order", key="pt_submit_order"):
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
            st.error(f"Could not submit the order: {exc}")
        else:
            # Persisted state changed; drop the cached snapshot so the stale
            # portfolio is not shown until the user refreshes the quote.
            st.session_state.pop(_SNAPSHOT_KEY, None)
            _report_order_result(order)

    st.subheader("Open orders (Ordens abertas)")
    pending_orders = [
        order
        for order in services.paper_repository.list_orders(selected_account.id)
        if order.status is OrderStatus.PENDING
    ]
    if pending_orders:
        st.dataframe(orders_frame(pending_orders), hide_index=True)
    else:
        st.info("No open (pending) orders in this account.")

    if st.button("Process open orders", key="pt_process_open"):
        try:
            touched = service.process_open_orders(selected_account.id)
        except _HANDLED_ERRORS as exc:
            st.error(f"Could not process open orders: {exc}")
        else:
            filled = [o for o in touched if o.status is OrderStatus.FILLED]
            rejected = [o for o in touched if o.status is OrderStatus.REJECTED]
            if not touched:
                _push_flash(
                    "info",
                    "No pending order could be executed at the current quote.",
                )
            else:
                if filled:
                    _push_flash(
                        "success",
                        f"{len(filled)} order(s) executed at the current quote.",
                    )
                if rejected:
                    details = "; ".join(
                        f"{o.order_id[:8]}: "
                        f"{_reason_text(o.reason) if o.reason else 'no reason'}"
                        for o in rejected
                    )
                    _push_flash(
                        "error",
                        f"{len(rejected)} order(s) rejected: {details}.",
                    )
            st.session_state.pop(_SNAPSHOT_KEY, None)
            st.rerun()

    for pending in pending_orders:
        cols = st.columns([4, 1, 1, 1, 1])
        cols[0].write(
            f"Order {pending.order_id[:8]} — "
            f"{_SIDE_LABELS.get(pending.side, pending.side.value)} "
            f"{pending.quantity} @ limit {pending.limit_price}"
        )
        if cols[4].button("Cancel", key=f"pt_cancel_{pending.order_id}"):
            try:
                service.cancel_order(selected_account.id, pending.order_id)
            except _HANDLED_ERRORS as exc:
                st.error(f"Could not cancel the order: {exc}")
            else:
                _push_flash("success", f"Order {pending.order_id[:8]} cancelled.")
                st.session_state.pop(_SNAPSHOT_KEY, None)
                st.rerun()

    st.subheader("Strategy (Estratégia)")
    strategy_infos = list_strategies()
    strategy_labels = {
        f"{info.title_pt} ({info.name})": info for info in strategy_infos
    }
    selected_strategy_label = st.selectbox(
        "Strategy",
        options=list(strategy_labels),
        index=0,
        key="pt_strategy",
    )
    selected_strategy = strategy_labels[selected_strategy_label]
    st.caption(selected_strategy.description_pt)
    params_text = st.text_area(
        "Parameters (JSON)",
        value="{}",
        key="pt_strategy_params",
        help='JSON object with the strategy parameters; use "{}" for defaults.',
    )
    col_rule, col_size = st.columns(2)
    with col_rule:
        sizing_rule_label = st.selectbox(
            "Sizing rule",
            options=list(_SIZING_RULES),
            index=0,
            key="pt_sizing_rule",
        )
    with col_size:
        sizing_value = float(
            st.number_input(
                "Sizing value",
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
                "Max position weight (peso máximo; 0 = disabled)",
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
                "Max drawdown (queda máxima; 0 = disabled)",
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
            "Allow short selling (venda a descoberto, short)",
            value=False,
            key="pt_allow_short",
        )

    if st.button("Evaluate now", key="pt_evaluate_strategy"):
        st.session_state.pop(_STRATEGY_RESULT_KEY, None)
        try:
            parsed = json.loads(params_text) if params_text.strip() else {}
        except json.JSONDecodeError as exc:
            st.error(f"Invalid JSON parameters: {exc}")
        else:
            if not isinstance(parsed, dict):
                st.error("Parameters must be a JSON object (dictionary).")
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
                    st.error(f"Could not evaluate the strategy: {exc}")
                else:
                    st.session_state[_STRATEGY_RESULT_KEY] = {
                        "account_id": selected_account.id,
                        "strategy_name": selected_strategy.name,
                        "orders": created_orders,
                    }
    _render_strategy_result(selected_account.id)

    st.subheader("Mentor")
    if st.button(
        "Review my portfolio with the mentor", key="pt_mentor_review"
    ):
        try:
            review_snapshot = service.snapshot(selected_account.id)
        except _HANDLED_ERRORS as exc:
            st.session_state.pop(_REVIEW_KEY, None)
            st.session_state.pop(_REVIEW_QUOTE_KEY, None)
            st.error(
                "Could not fetch the current portfolio snapshot for review: "
                f"{exc}"
            )
        else:
            try:
                review_packet = review_paper_portfolio(review_snapshot)
            except _HANDLED_ERRORS as exc:
                st.session_state.pop(_REVIEW_KEY, None)
                st.session_state.pop(_REVIEW_QUOTE_KEY, None)
                st.error(f"Could not generate the portfolio review: {exc}")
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
                f"**Analyzed snapshot:** {review_quote.price:.2f} "
                f"{selected_account.base_currency} | "
                f"**Provider:** {review_quote.provider_id} | "
                f"**Timestamp (UTC):** {review_quote.timestamp.isoformat()} | "
                f"**Delay:** {delay_label}"
            )
        _render_review_packet(stored_packet)
    else:
        st.caption(
            "Generate a deterministic pedagogical review of the current "
            "portfolio snapshot. The full packet is available on the Mentor "
            "page."
        )


main()
