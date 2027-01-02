"""Deterministic simulated broker for backtesting and paper trading.

All accounting uses exact :class:`~decimal.Decimal` arithmetic quantized to 8
decimal places with ``ROUND_HALF_UP``. Slippage is embedded in the fill price
via :func:`marketlab.backtest.costs.apply_slippage`; only cash costs
(commission plus exchange fees) move cash. No real order execution occurs and
no price is ever fabricated: the caller supplies the reference price and the
explicit timestamp of each order.

Rejection precedence (status ``REJECTED``, state unchanged, order still
appended to ``orders``): ``invalid_quantity``, ``invalid_price``,
``outside_session``, ``not_shortable``, ``insufficient_position``,
``insufficient_cash``. A naive timestamp is a programming error and raises
:class:`DomainError` instead of producing an order. A flat/zero-position SELL
on a non-shortable instrument rejects as ``not_shortable``;
``insufficient_position`` is reserved for reducing/closing beyond the held
quantity (SELL above a long position or BUY above a short position).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from marketlab.backtest.costs import CostModel, apply_slippage, calculate_costs
from marketlab.domain.errors import CurrencyMismatchError, DomainError
from marketlab.domain.execution import (
    CostBreakdown,
    EquityPoint,
    Fill,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    SimulatedPosition,
    Trade,
)
from marketlab.domain.instruments import Instrument
from marketlab.domain.market_data import Bar, CorporateAction, CorporateActionType
from marketlab.domain.money import Money
from marketlab.domain.sessions import SessionCalendar

_QUANTUM = Decimal("0.00000001")


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_QUANTUM, rounding=ROUND_HALF_UP)


def _require_aware_utc(timestamp: datetime) -> datetime:
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise DomainError("timestamp must be timezone-aware")
    return timestamp.astimezone(UTC)


class BrokerSimulator:
    """Single-instrument simulated broker with cash and one net position."""

    def __init__(
        self,
        instrument: Instrument,
        cost_model: CostModel,
        calendar: SessionCalendar,
        initial_cash: Money,
        *,
        enforce_session: bool = True,
    ) -> None:
        if initial_cash.currency != instrument.quote_currency:
            raise CurrencyMismatchError(
                f"initial cash currency {initial_cash.currency} does not match "
                f"instrument quote currency {instrument.quote_currency}"
            )
        if not initial_cash.amount.is_finite() or initial_cash.amount < 0:
            raise DomainError(
                f"initial cash must be finite and non-negative, got {initial_cash.amount!r}"
            )
        self._instrument = instrument
        self._cost_model = cost_model
        self._calendar = calendar
        self._enforce_session = enforce_session
        self._quote_currency = instrument.quote_currency
        self._cash = Money(_quantize(initial_cash.amount), self._quote_currency)
        self._position: SimulatedPosition | None = None
        self._orders: list[Order] = []
        self._fills: list[Fill] = []
        self._trades: list[Trade] = []

    @property
    def cash(self) -> Money:
        """Current cash balance in the instrument's quote currency."""
        return self._cash

    @property
    def position(self) -> SimulatedPosition | None:
        """Open net position, or ``None`` when flat."""
        return self._position

    @property
    def orders(self) -> list[Order]:
        """All orders submitted so far, including rejected ones, in order."""
        return list(self._orders)

    @property
    def open_orders(self) -> list[Order]:
        """Pending resting orders in creation order."""
        return [order for order in self._orders if order.status is OrderStatus.PENDING]

    @property
    def fills(self) -> list[Fill]:
        """All confirmed fills in chronological submission order."""
        return list(self._fills)

    @property
    def trades(self) -> list[Trade]:
        """All completed round-trip trades in chronological order."""
        return list(self._trades)

    def submit_market_order(
        self,
        side: OrderSide,
        quantity: Decimal,
        reference_price: Decimal,
        timestamp: datetime,
        reason: str | None = None,
        client_tag: str | None = None,
        stop_loss: Decimal | None = None,
        take_profit: Decimal | None = None,
    ) -> Order:
        """Submit and immediately attempt to fill a market order."""
        ts = _require_aware_utc(timestamp)
        return self._attempt_execution(
            order_id=str(uuid.uuid4()),
            side=side,
            quantity=quantity,
            reference_price=reference_price,
            timestamp=ts,
            order_type=OrderType.MARKET,
            reason=reason,
            client_tag=client_tag,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )

    def record_rejection(
        self,
        side: OrderSide,
        quantity: Decimal,
        timestamp: datetime,
        reason: str,
    ) -> Order:
        """Append an informational REJECTED order without changing broker state.

        Execution layers use this to make a strategy-level or risk-guard
        rejection auditable in ``orders``. The timestamp must be
        timezone-aware; ``quantity`` is preserved verbatim for audit and may be
        zero when no size was computed (``Order`` permits any quantity for a
        ``REJECTED`` order).
        """
        ts = _require_aware_utc(timestamp)
        order = Order(
            order_id=str(uuid.uuid4()),
            instrument_id=self._instrument.id,
            side=side,
            quantity=quantity,
            order_type=OrderType.MARKET,
            created_at=ts,
            status=OrderStatus.REJECTED,
            reason=reason,
        )
        self._orders.append(order)
        return order

    def place_limit_order(
        self,
        side: OrderSide,
        quantity: Decimal,
        limit_price: Decimal,
        timestamp: datetime,
        reason: str | None = None,
        client_tag: str | None = None,
    ) -> Order:
        """Validate and queue a resting limit order without filling it.

        Validation covers quantity, limit price, session and shortability of a
        flat non-shortable SELL. Cash and position sufficiency are checked
        when the order is processed against a bar.
        """
        ts = _require_aware_utc(timestamp)
        order_id = str(uuid.uuid4())
        rejection = self._limit_placement_rejection_reason(side, quantity, limit_price, ts)
        if rejection is not None:
            return self._record_rejection(
                order_id=order_id,
                side=side,
                quantity=quantity,
                created_at=ts,
                order_type=OrderType.LIMIT,
                reason=rejection,
                client_tag=client_tag,
                stop_loss=None,
                take_profit=None,
                limit_price=limit_price,
            )
        order = Order(
            order_id=order_id,
            instrument_id=self._instrument.id,
            side=side,
            quantity=quantity,
            order_type=OrderType.LIMIT,
            created_at=ts,
            status=OrderStatus.PENDING,
            limit_price=limit_price,
            reason=reason,
            client_tag=client_tag,
        )
        self._orders.append(order)
        return order

    def process_open_orders(self, bar: Bar) -> list[Order]:
        """Try to fill resting limit orders against ``bar``.

        Only orders created strictly before ``bar.open_time`` are eligible, so
        an order placed on a bar cannot fill on that same bar. Eligible buys
        fill when ``bar.low <= limit_price`` at ``min(bar.open, limit_price)``;
        sells fill when ``bar.high >= limit_price`` at
        ``max(bar.open, limit_price)``. Execution runs through the shared
        accounting path at ``bar.open_time``; fills rejected there set the
        order status to ``REJECTED``. Returns orders touched by this call in
        creation order, leaving untouched orders ``PENDING``.
        """
        bar_ts = _require_aware_utc(bar.open_time)
        touched: list[Order] = []
        for index, order in enumerate(list(self._orders)):
            if order.status is not OrderStatus.PENDING:
                continue
            if order.order_type is not OrderType.LIMIT:
                continue
            limit_price = order.limit_price
            if limit_price is None or not order.created_at < bar_ts:
                continue
            if order.side is OrderSide.BUY:
                if bar.low > limit_price:
                    continue
                reference_price = min(bar.open, limit_price)
            else:
                if bar.high < limit_price:
                    continue
                reference_price = max(bar.open, limit_price)
            updated = self._attempt_execution(
                order_id=order.order_id,
                side=order.side,
                quantity=order.quantity,
                reference_price=reference_price,
                timestamp=bar_ts,
                order_type=OrderType.LIMIT,
                reason=order.reason,
                client_tag=order.client_tag,
                stop_loss=order.stop_loss,
                take_profit=order.take_profit,
                limit_price=limit_price,
                created_at=order.created_at,
                order_index=index,
            )
            touched.append(updated)
        return touched

    def check_stops(self, bar: Bar) -> list[Order]:
        """Check an open position's stop-loss and take-profit against ``bar``.

        Runs only when a position carries a stop-loss or take-profit and
        ``bar.open_time >= position.entry_time``. Long stops trigger on
        ``bar.low <= stop_loss`` at ``min(bar.open, stop_loss)``; long targets
        on ``bar.high >= take_profit`` at ``max(bar.open, take_profit)``.
        Short stops trigger on ``bar.high >= stop_loss`` at
        ``max(bar.open, stop_loss)``; short targets on
        ``bar.low <= take_profit`` at ``min(bar.open, take_profit)``. When both
        trigger in the same bar the stop wins. A triggered exit is submitted as
        a closing market order for the full position size at
        ``bar.open_time`` with reason ``"stop_loss"`` or ``"take_profit"``.
        Returns the created order (at most one) or an empty list.
        """
        pos = self._position
        if pos is None or (pos.stop_loss is None and pos.take_profit is None):
            return []
        bar_ts = _require_aware_utc(bar.open_time)
        if bar_ts < pos.entry_time:
            return []
        stop_reason: str | None = None
        stop_reference: Decimal | None = None
        take_reason: str | None = None
        take_reference: Decimal | None = None
        if pos.quantity > 0:
            side = OrderSide.SELL
            if pos.stop_loss is not None and bar.low <= pos.stop_loss:
                stop_reason = "stop_loss"
                stop_reference = min(bar.open, pos.stop_loss)
            if pos.take_profit is not None and bar.high >= pos.take_profit:
                take_reason = "take_profit"
                take_reference = max(bar.open, pos.take_profit)
        else:
            side = OrderSide.BUY
            if pos.stop_loss is not None and bar.high >= pos.stop_loss:
                stop_reason = "stop_loss"
                stop_reference = max(bar.open, pos.stop_loss)
            if pos.take_profit is not None and bar.low <= pos.take_profit:
                take_reason = "take_profit"
                take_reference = min(bar.open, pos.take_profit)
        if stop_reason is not None and stop_reference is not None:
            reason, reference_price = stop_reason, stop_reference
        elif take_reason is not None and take_reference is not None:
            reason, reference_price = take_reason, take_reference
        else:
            return []
        order = self.submit_market_order(
            side,
            abs(pos.quantity),
            reference_price,
            bar_ts,
            reason=reason,
        )
        return [order]

    def cancel_order(self, order_id: str, timestamp: datetime) -> Order:
        """Cancel a pending order; non-pending or unknown orders raise."""
        _require_aware_utc(timestamp)
        for index, order in enumerate(self._orders):
            if order.order_id != order_id:
                continue
            if order.status is not OrderStatus.PENDING:
                raise DomainError(
                    f"cannot cancel order {order_id} in status {order.status.value}"
                )
            cancelled = order.model_copy(update={"status": OrderStatus.CANCELLED})
            self._orders[index] = cancelled
            return cancelled
        raise DomainError(f"order {order_id} not found")

    def fill_open_order(
        self,
        order_id: str,
        reference_price: Decimal,
        timestamp: datetime,
    ) -> Order:
        """Fill a specific pending limit order at ``reference_price``.

        The order is executed through the same validation, slippage, cost and
        accounting path used for market orders and bar-driven limit orders; a
        rejection marks the order ``REJECTED`` in place with no broker state
        change. The fill and the updated order preserve the original
        ``order_id`` and metadata (reason, client tag, limit price, stop and
        target). Missing or non-pending orders raise :class:`DomainError`.
        """
        ts = _require_aware_utc(timestamp)
        for index, order in enumerate(self._orders):
            if order.order_id != order_id:
                continue
            if order.status is not OrderStatus.PENDING:
                raise DomainError(
                    f"cannot fill order {order_id} in status {order.status.value}"
                )
            if order.order_type is not OrderType.LIMIT:
                raise DomainError(
                    f"cannot fill open order {order_id} of type {order.order_type.value}"
                )
            return self._attempt_execution(
                order_id=order.order_id,
                side=order.side,
                quantity=order.quantity,
                reference_price=reference_price,
                timestamp=ts,
                order_type=order.order_type,
                reason=order.reason,
                client_tag=order.client_tag,
                stop_loss=order.stop_loss,
                take_profit=order.take_profit,
                limit_price=order.limit_price,
                created_at=order.created_at,
                order_index=index,
            )
        raise DomainError(f"order {order_id} not found")

    def replay_fill(
        self,
        fill: Fill,
        reason: str | None = None,
        stop_loss: Decimal | None = None,
        take_profit: Decimal | None = None,
    ) -> Order:
        """Re-apply an already persisted fill without revalidating execution.

        Paper trading uses this to rebuild broker state from stored fills: the
        fill price, quantity, costs and timestamp are applied verbatim with no
        slippage, session or cash validation, while cash, position and trade
        accounting (including proportional entry-cost attribution on partial
        closes) stay identical to live simulation. The resulting FILLED order
        keeps the fill's ``order_id`` and timestamp. Replaying an ``order_id``
        that already exists in broker state raises :class:`DomainError`.
        """
        if fill.instrument_id != self._instrument.id:
            raise DomainError(
                f"fill instrument {fill.instrument_id} does not match broker instrument "
                f"{self._instrument.id}"
            )
        if fill.costs.total.currency != self._quote_currency:
            raise CurrencyMismatchError(
                f"fill costs currency {fill.costs.total.currency} does not match quote "
                f"currency {self._quote_currency}"
            )
        if any(order.order_id == fill.order_id for order in self._orders):
            raise DomainError(f"order {fill.order_id} already exists in broker state")
        notional = self._money(fill.quantity * fill.price)
        self._apply_fill(
            fill,
            notional_amount=notional.amount,
            reason=reason,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )
        order = Order(
            order_id=fill.order_id,
            instrument_id=self._instrument.id,
            side=fill.side,
            quantity=fill.quantity,
            order_type=OrderType.MARKET,
            created_at=fill.timestamp,
            status=OrderStatus.FILLED,
            filled_quantity=fill.quantity,
            avg_fill_price=fill.price,
            reason=reason,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )
        self._orders.append(order)
        self._fills.append(fill)
        return order

    def _limit_placement_rejection_reason(
        self,
        side: OrderSide,
        quantity: Decimal,
        limit_price: Decimal,
        timestamp: datetime,
    ) -> str | None:
        if not quantity.is_finite() or quantity <= 0:
            return "invalid_quantity"
        if not limit_price.is_finite() or limit_price <= 0:
            return "invalid_price"
        if self._enforce_session and not self._calendar.is_open_at(timestamp):
            return "outside_session"
        pos_qty = self._position.quantity if self._position is not None else Decimal("0")
        if side is OrderSide.SELL and pos_qty == 0 and not self._instrument.spec.shortable:
            return "not_shortable"
        return None

    def _attempt_execution(
        self,
        *,
        order_id: str,
        side: OrderSide,
        quantity: Decimal,
        reference_price: Decimal,
        timestamp: datetime,
        order_type: OrderType,
        reason: str | None,
        client_tag: str | None,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
        limit_price: Decimal | None = None,
        created_at: datetime | None = None,
        order_index: int | None = None,
    ) -> Order:
        created = timestamp if created_at is None else created_at
        rejection = self._pre_fill_rejection_reason(
            quantity, reference_price, timestamp, stop_loss, take_profit
        )
        if rejection is not None:
            return self._record_rejection(
                order_id=order_id,
                side=side,
                quantity=quantity,
                created_at=created,
                order_type=order_type,
                reason=rejection,
                client_tag=client_tag,
                stop_loss=stop_loss,
                take_profit=take_profit,
                limit_price=limit_price,
                order_index=order_index,
            )
        try:
            fill_price = apply_slippage(reference_price, side, self._cost_model)
        except ValueError:
            return self._record_rejection(
                order_id=order_id,
                side=side,
                quantity=quantity,
                created_at=created,
                order_type=order_type,
                reason="invalid_price",
                client_tag=client_tag,
                stop_loss=stop_loss,
                take_profit=take_profit,
                limit_price=limit_price,
                order_index=order_index,
            )
        notional = self._money(quantity * fill_price)
        costs = calculate_costs(notional, self._cost_model)
        rejection = self._post_fill_rejection_reason(
            side, quantity, fill_price, notional, costs.cash_costs
        )
        if rejection is not None:
            return self._record_rejection(
                order_id=order_id,
                side=side,
                quantity=quantity,
                created_at=created,
                order_type=order_type,
                reason=rejection,
                client_tag=client_tag,
                stop_loss=stop_loss,
                take_profit=take_profit,
                limit_price=limit_price,
                order_index=order_index,
            )
        return self._execute_order(
            order_id=order_id,
            side=side,
            quantity=quantity,
            fill_price=fill_price,
            notional=notional,
            costs=costs,
            timestamp=timestamp,
            created_at=created,
            order_type=order_type,
            reason=reason,
            client_tag=client_tag,
            stop_loss=stop_loss,
            take_profit=take_profit,
            limit_price=limit_price,
            order_index=order_index,
        )

    def _pre_fill_rejection_reason(
        self,
        quantity: Decimal,
        reference_price: Decimal,
        timestamp: datetime,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
    ) -> str | None:
        if not quantity.is_finite() or quantity <= 0:
            return "invalid_quantity"
        if not reference_price.is_finite() or reference_price <= 0:
            return "invalid_price"
        for stop in (stop_loss, take_profit):
            if stop is not None and (not stop.is_finite() or stop <= 0):
                return "invalid_price"
        if self._enforce_session and not self._calendar.is_open_at(timestamp):
            return "outside_session"
        return None

    def _post_fill_rejection_reason(
        self,
        side: OrderSide,
        quantity: Decimal,
        fill_price: Decimal,
        notional: Money,
        cash_costs: Money,
    ) -> str | None:
        pos_qty = self._position.quantity if self._position is not None else Decimal("0")
        if side is OrderSide.BUY:
            if pos_qty < 0 and quantity > -pos_qty:
                return "insufficient_position"
            if (notional + cash_costs).amount > self._cash.amount:
                return "insufficient_cash"
            return None
        if pos_qty > 0:
            if quantity > pos_qty:
                return "insufficient_position"
            return None
        if pos_qty == 0 and not self._instrument.spec.shortable:
            return "not_shortable"
        return self._short_margin_rejection_reason(quantity, fill_price, cash_costs)

    def _short_margin_rejection_reason(
        self, quantity: Decimal, fill_price: Decimal, cash_costs: Money
    ) -> str | None:
        margin = self._instrument.spec.margin_requirement
        if margin is None:
            raise DomainError(
                f"shortable instrument {self._instrument.id} requires margin_requirement"
            )
        required = self._money(_quantize(quantity * fill_price * margin)) + cash_costs
        if required.amount > self._cash.amount:
            return "insufficient_cash"
        return None

    def _record_rejection(
        self,
        *,
        order_id: str,
        side: OrderSide,
        quantity: Decimal,
        created_at: datetime,
        order_type: OrderType,
        reason: str,
        client_tag: str | None,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
        limit_price: Decimal | None = None,
        order_index: int | None = None,
    ) -> Order:
        stored_limit_price = (
            limit_price
            if limit_price is not None and limit_price.is_finite() and limit_price > 0
            else None
        )
        order = Order(
            order_id=order_id,
            instrument_id=self._instrument.id,
            side=side,
            quantity=quantity,
            order_type=order_type,
            created_at=created_at,
            status=OrderStatus.REJECTED,
            limit_price=stored_limit_price,
            reason=reason,
            client_tag=client_tag,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )
        self._store_order(order, order_index)
        return order

    def _execute_order(
        self,
        *,
        order_id: str,
        side: OrderSide,
        quantity: Decimal,
        fill_price: Decimal,
        notional: Money,
        costs: CostBreakdown,
        timestamp: datetime,
        created_at: datetime,
        order_type: OrderType,
        reason: str | None,
        client_tag: str | None,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
        limit_price: Decimal | None = None,
        order_index: int | None = None,
    ) -> Order:
        fill = Fill(
            order_id=order_id,
            instrument_id=self._instrument.id,
            side=side,
            quantity=quantity,
            price=fill_price,
            timestamp=timestamp,
            costs=costs,
        )
        self._apply_fill(
            fill,
            notional_amount=notional.amount,
            reason=reason,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )
        order = Order(
            order_id=order_id,
            instrument_id=self._instrument.id,
            side=side,
            quantity=quantity,
            order_type=order_type,
            created_at=created_at,
            status=OrderStatus.FILLED,
            limit_price=limit_price,
            filled_quantity=quantity,
            avg_fill_price=fill_price,
            reason=reason,
            client_tag=client_tag,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )
        self._store_order(order, order_index)
        self._fills.append(fill)
        return order

    def _store_order(self, order: Order, order_index: int | None) -> None:
        if order_index is None:
            self._orders.append(order)
        else:
            self._orders[order_index] = order

    def _money(self, amount: Decimal) -> Money:
        return Money(_quantize(amount), self._quote_currency)

    def _apply_fill(
        self,
        fill: Fill,
        *,
        notional_amount: Decimal,
        reason: str | None,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
    ) -> None:
        cash_costs_amount = fill.costs.cash_costs.amount
        pos = self._position
        if fill.side is OrderSide.BUY:
            if pos is not None and pos.quantity < 0:
                self._cover_short(fill, pos, notional_amount, cash_costs_amount, reason)
            else:
                self._open_or_add_long(
                    fill, pos, notional_amount, cash_costs_amount, reason, stop_loss, take_profit
                )
        elif pos is not None and pos.quantity > 0:
            self._close_long(fill, pos, notional_amount, cash_costs_amount, reason)
        else:
            self._open_or_add_short(
                fill, pos, notional_amount, cash_costs_amount, reason, stop_loss, take_profit
            )

    def _open_or_add_long(
        self,
        fill: Fill,
        pos: SimulatedPosition | None,
        notional_amount: Decimal,
        cash_costs_amount: Decimal,
        reason: str | None,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
    ) -> None:
        self._cash = self._money(self._cash.amount - notional_amount - cash_costs_amount)
        if pos is None:
            self._position = SimulatedPosition(
                instrument_id=self._instrument.id,
                quantity=fill.quantity,
                avg_price=fill.price,
                entry_time=fill.timestamp,
                entry_reason=reason,
                stop_loss=stop_loss,
                take_profit=take_profit,
                entry_costs=fill.costs.cash_costs,
            )
            return
        new_quantity = pos.quantity + fill.quantity
        new_avg = _quantize(
            (pos.quantity * pos.avg_price + fill.quantity * fill.price) / new_quantity
        )
        self._position = pos.model_copy(
            update={
                "quantity": new_quantity,
                "avg_price": new_avg,
                "entry_costs": self._money(pos.entry_costs.amount + cash_costs_amount),
            }
        )

    def _open_or_add_short(
        self,
        fill: Fill,
        pos: SimulatedPosition | None,
        notional_amount: Decimal,
        cash_costs_amount: Decimal,
        reason: str | None,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
    ) -> None:
        self._cash = self._money(self._cash.amount + notional_amount - cash_costs_amount)
        if pos is None:
            self._position = SimulatedPosition(
                instrument_id=self._instrument.id,
                quantity=-fill.quantity,
                avg_price=fill.price,
                entry_time=fill.timestamp,
                entry_reason=reason,
                stop_loss=stop_loss,
                take_profit=take_profit,
                entry_costs=fill.costs.cash_costs,
            )
            return
        old_abs = -pos.quantity
        new_abs = old_abs + fill.quantity
        new_avg = _quantize((old_abs * pos.avg_price + fill.quantity * fill.price) / new_abs)
        self._position = pos.model_copy(
            update={
                "quantity": -new_abs,
                "avg_price": new_avg,
                "entry_costs": self._money(pos.entry_costs.amount + cash_costs_amount),
            }
        )

    def _close_long(
        self,
        fill: Fill,
        pos: SimulatedPosition,
        notional_amount: Decimal,
        cash_costs_amount: Decimal,
        reason: str | None,
    ) -> None:
        before = pos.quantity
        closed = fill.quantity
        gross = _quantize((fill.price - pos.avg_price) * closed)
        attributed = _quantize(pos.entry_costs.amount * closed / before)
        trade_costs = _quantize(attributed + cash_costs_amount)
        self._cash = self._money(self._cash.amount + notional_amount - cash_costs_amount)
        remaining = before - closed
        if remaining == 0:
            self._position = None
        else:
            self._position = pos.model_copy(
                update={
                    "quantity": remaining,
                    "entry_costs": self._money(pos.entry_costs.amount - attributed),
                }
            )
        self._trades.append(
            Trade(
                instrument_id=self._instrument.id,
                side=OrderSide.BUY,
                entry_time=pos.entry_time,
                exit_time=fill.timestamp,
                entry_price=pos.avg_price,
                exit_price=fill.price,
                quantity=closed,
                gross_pnl=self._money(gross),
                costs=self._money(trade_costs),
                pnl=self._money(gross - trade_costs),
                entry_reason=pos.entry_reason,
                exit_reason=reason,
            )
        )

    def _cover_short(
        self,
        fill: Fill,
        pos: SimulatedPosition,
        notional_amount: Decimal,
        cash_costs_amount: Decimal,
        reason: str | None,
    ) -> None:
        before_abs = -pos.quantity
        covered = fill.quantity
        gross = _quantize((pos.avg_price - fill.price) * covered)
        attributed = _quantize(pos.entry_costs.amount * covered / before_abs)
        trade_costs = _quantize(attributed + cash_costs_amount)
        self._cash = self._money(self._cash.amount - notional_amount - cash_costs_amount)
        remaining = pos.quantity + covered
        if remaining == 0:
            self._position = None
        else:
            self._position = pos.model_copy(
                update={
                    "quantity": remaining,
                    "entry_costs": self._money(pos.entry_costs.amount - attributed),
                }
            )
        self._trades.append(
            Trade(
                instrument_id=self._instrument.id,
                side=OrderSide.SELL,
                entry_time=pos.entry_time,
                exit_time=fill.timestamp,
                entry_price=pos.avg_price,
                exit_price=fill.price,
                quantity=covered,
                gross_pnl=self._money(gross),
                costs=self._money(trade_costs),
                pnl=self._money(gross - trade_costs),
                entry_reason=pos.entry_reason,
                exit_reason=reason,
            )
        )

    def apply_corporate_action(self, action: CorporateAction) -> None:
        """Apply a dividend or split to an open position.

        Actions targeting another instrument raise :class:`DomainError`.
        Dividend currency must match the instrument quote currency. When flat
        the action is validated but leaves state unchanged; no trade is
        recorded for dividends. A dividend that would make cash negative
        (e.g. a short position with insufficient cash) raises
        :class:`DomainError` before any state is mutated.
        """
        if action.instrument_id != self._instrument.id:
            raise DomainError(
                f"corporate action {action.id} targets {action.instrument_id}, "
                f"expected {self._instrument.id}"
            )
        if action.action_type is CorporateActionType.DIVIDEND:
            if action.currency != self._quote_currency:
                raise CurrencyMismatchError(
                    f"dividend currency {action.currency} does not match quote currency "
                    f"{self._quote_currency}"
                )
            if self._position is None:
                return
            delta = _quantize(self._position.quantity * action.value)
            new_cash = self._cash.amount + delta
            if new_cash < 0:
                raise DomainError(
                    "insufficient_cash_for_dividend: dividend charge "
                    f"{abs(delta)} {self._quote_currency} would make cash negative "
                    f"(current cash {self._cash.amount} {self._quote_currency})"
                )
            self._cash = self._money(new_cash)
            return
        if action.action_type is CorporateActionType.SPLIT:
            if self._position is None:
                return
            ratio = action.value
            pos = self._position
            update: dict[str, object] = {
                "quantity": _quantize(pos.quantity * ratio),
                "avg_price": _quantize(pos.avg_price / ratio),
            }
            if pos.stop_loss is not None:
                update["stop_loss"] = _quantize(pos.stop_loss / ratio)
            if pos.take_profit is not None:
                update["take_profit"] = _quantize(pos.take_profit / ratio)
            self._position = pos.model_copy(update=update)
            return
        raise DomainError(f"unsupported corporate action type {action.action_type!r}")

    def mark_to_market(self, close: Decimal, timestamp: datetime) -> EquityPoint:
        """Return a mark-to-market equity snapshot; no state is mutated."""
        ts = _require_aware_utc(timestamp)
        if not close.is_finite() or close <= 0:
            raise DomainError(f"mark price must be finite and positive, got {close!r}")
        position_quantity = (
            self._position.quantity if self._position is not None else Decimal("0")
        )
        market_value = self._money(position_quantity * close)
        equity = self._cash + market_value
        return EquityPoint(
            timestamp=ts,
            cash=self._cash,
            position_quantity=position_quantity,
            close=close,
            equity=equity,
        )
