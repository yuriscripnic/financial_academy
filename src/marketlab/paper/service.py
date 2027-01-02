"""Persistent paper trading service built on the shared broker simulator.

The service reuses the backtesting execution engine end to end: orders are
simulated by :class:`~marketlab.backtest.broker.BrokerSimulator` with the same
explicit cost model, risk guards and accounting. State is never kept in
memory between calls: every operation rebuilds the broker from the fills
persisted for the account (``BrokerSimulator.replay_fill``), so restarting the
process reproduces cash, positions, trades and open stop levels exactly.

MVP limitation: one account tracks a single instrument and a single currency
(the instrument's quote currency). No real order execution occurs and no price
is fabricated: every fill uses the latest quote or a completed daily bar
supplied by the market data provider.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict

from marketlab.backtest.broker import BrokerSimulator
from marketlab.backtest.costs import CostSchedule
from marketlab.backtest.risk import RiskGuard, size_position
from marketlab.domain.errors import (
    CurrencyMismatchError,
    DomainError,
    InsufficientDataError,
)
from marketlab.domain.execution import (
    Fill,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    Trade,
)
from marketlab.domain.instruments import Instrument
from marketlab.domain.market_data import AdjustmentPolicy, Quote, Timeframe
from marketlab.domain.money import Money
from marketlab.domain.risk import RiskConfig
from marketlab.domain.sessions import get_calendar
from marketlab.domain.signals import SignalType
from marketlab.ports.market_data import (
    MarketDataProvider,
    UnsupportedInstrumentError,
)
from marketlab.storage.repositories import PaperAccount, PaperRepository
from marketlab.strategies import PositionState, StrategyContext, get_strategy


class PaperPosition(BaseModel):
    """Open paper position marked at the latest available quote."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instrument_id: str
    quantity: Decimal
    avg_price: Decimal
    market_price: Decimal
    market_value: Money
    unrealized_pnl: Money


class PaperSnapshot(BaseModel):
    """Immutable point-in-time paper portfolio snapshot with its quote."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    account_id: str
    base_currency: str
    initial_cash: Money
    cash: Money
    positions: list[PaperPosition]
    orders: list[Order]
    trades: list[Trade]
    equity: Money
    realized_pnl: Money
    unrealized_pnl: Money
    quote: Quote


class PaperTradingService:
    """Account, order, strategy and snapshot operations for paper trading."""

    def __init__(
        self,
        repository: PaperRepository,
        provider: MarketDataProvider,
        cost_schedule: CostSchedule,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repository = repository
        self._provider = provider
        self._cost_schedule = cost_schedule
        self._clock = clock

    def create_account(
        self,
        name: str,
        instrument_id: str,
        initial_cash: Money,
    ) -> PaperAccount:
        """Create an account bound to one instrument and its quote currency."""
        instrument = self._load_instrument(instrument_id)
        if initial_cash.currency != instrument.quote_currency:
            raise CurrencyMismatchError(
                f"initial cash currency {initial_cash.currency} does not match "
                f"instrument quote currency {instrument.quote_currency}"
            )
        return self._repository.create_account(
            name, instrument_id, instrument.quote_currency, initial_cash
        )

    def _load_instrument(self, instrument_id: str) -> Instrument:
        instrument = self._provider.get_instrument(instrument_id)
        if instrument is None:
            raise UnsupportedInstrumentError(
                f"instrument {instrument_id!r} is not supported by the provider"
            )
        return instrument

    def _now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise DomainError("paper trading clock must return a timezone-aware datetime")
        return now.astimezone(UTC)

    def _replay(
        self,
        account: PaperAccount,
        instrument: Instrument | None = None,
    ) -> tuple[BrokerSimulator, Instrument]:
        """Rebuild broker state from the account's persisted fills."""
        resolved_instrument = (
            instrument
            if instrument is not None
            else self._load_instrument(account.instrument_id)
        )
        resolved_cost = self._cost_schedule.resolve(resolved_instrument)
        calendar = get_calendar(resolved_instrument.venue.calendar_name)
        broker = BrokerSimulator(
            resolved_instrument,
            resolved_cost.model,
            calendar,
            account.initial_cash,
            # Paper trading is an educational simulator: users can submit
            # orders outside exchange hours and they fill against the latest
            # available quote (the snapshot shows the quote provenance/delay).
            enforce_session=False,
        )
        orders = self._repository.list_orders(account.id)
        fills = self._repository.list_fills(account.id)
        filled_orders = [order for order in orders if order.status is OrderStatus.FILLED]
        if len(filled_orders) != len(fills):
            raise DomainError(
                f"stored state is inconsistent for account {account.id}: "
                f"{len(filled_orders)} filled orders but {len(fills)} fills"
            )
        for order, fill in zip(filled_orders, fills, strict=True):
            if fill.order_id != order.order_id:
                raise DomainError(
                    f"stored fill {fill.order_id!r} does not match "
                    f"order {order.order_id!r}"
                )
            broker.replay_fill(
                fill,
                reason=order.reason,
                stop_loss=order.stop_loss,
                take_profit=order.take_profit,
            )
        return broker, resolved_instrument

    @staticmethod
    def _fill_for(broker: BrokerSimulator, order: Order) -> Fill | None:
        if order.status is not OrderStatus.FILLED:
            return None
        for fill in broker.fills:
            if fill.order_id == order.order_id:
                return fill
        raise DomainError(f"filled order {order.order_id} has no matching fill")

    def _persist(
        self,
        broker: BrokerSimulator,
        account_id: str,
        order: Order,
        source: str,
    ) -> Order:
        self._repository.add_order(
            account_id,
            order,
            self._fill_for(broker, order),
            source=source,
        )
        return order

    @staticmethod
    def _is_marketable(
        side: OrderSide,
        limit_price: Decimal | None,
        market_price: Decimal,
    ) -> bool:
        if limit_price is None:
            return False
        if side is OrderSide.BUY:
            return limit_price >= market_price
        return limit_price <= market_price

    def place_order(
        self,
        account_id: str,
        side: OrderSide,
        quantity: Decimal,
        order_type: OrderType = OrderType.MARKET,
        limit_price: Decimal | None = None,
    ) -> Order:
        """Submit a manual market or limit order at the latest quote.

        Market orders execute immediately at the quote price. Limit orders
        rest as ``PENDING`` unless marketable against the quote, in which case
        they fill immediately at the quote price. Broker rejections are
        persisted and returned with their reason code.
        """
        account = self._repository.get_account(account_id)
        instrument = self._load_instrument(account.instrument_id)
        quote = self._provider.get_latest_quote(account.instrument_id)
        now = self._now()
        broker, _ = self._replay(account, instrument)
        if order_type is OrderType.MARKET:
            order = broker.submit_market_order(
                side,
                quantity,
                quote.price,
                now,
                reason="manual",
                client_tag=None,
            )
            return self._persist(broker, account.id, order, "manual")
        if order_type is OrderType.LIMIT:
            if limit_price is None or not limit_price.is_finite() or limit_price <= 0:
                raise ValueError(
                    "limit_price must be finite and positive for a LIMIT order, "
                    f"got {limit_price!r}"
                )
            order = broker.place_limit_order(
                side,
                quantity,
                limit_price,
                now,
                reason="manual",
            )
            if order.status is OrderStatus.PENDING and self._is_marketable(
                side, order.limit_price, quote.price
            ):
                order = broker.fill_open_order(order.order_id, quote.price, now)
            return self._persist(broker, account.id, order, "manual")
        raise ValueError(f"unsupported order type {order_type!r}")

    def process_open_orders(self, account_id: str) -> list[Order]:
        """Fill pending limit orders that are marketable at the latest quote.

        Orders are processed in persistence order so each fill sees the state
        left by earlier ones. Returns the orders touched by this call (filled
        or rejected); non-marketable orders stay ``PENDING`` untouched.
        """
        account = self._repository.get_account(account_id)
        instrument = self._load_instrument(account.instrument_id)
        quote = self._provider.get_latest_quote(account.instrument_id)
        now = self._now()
        broker, _ = self._replay(account, instrument)
        pending = [
            order
            for order in self._repository.list_orders(account.id)
            if order.status is OrderStatus.PENDING
        ]
        touched: list[Order] = []
        for order in pending:
            limit_price = order.limit_price
            if limit_price is None:
                continue
            if not self._is_marketable(order.side, limit_price, quote.price):
                continue
            temp = broker.place_limit_order(
                order.side,
                order.quantity,
                limit_price,
                order.created_at,
                reason=order.reason,
                client_tag=order.client_tag,
            )
            if temp.status is OrderStatus.REJECTED:
                updated = temp.model_copy(update={"order_id": order.order_id})
                self._repository.update_order(order.order_id, updated)
                touched.append(updated)
                continue
            executed = broker.fill_open_order(temp.order_id, quote.price, now)
            updated = executed.model_copy(update={"order_id": order.order_id})
            fill = self._fill_for(broker, executed)
            remapped_fill = (
                fill.model_copy(update={"order_id": order.order_id})
                if fill is not None
                else None
            )
            self._repository.update_order(order.order_id, updated, remapped_fill)
            touched.append(updated)
        return touched

    def cancel_order(self, account_id: str, order_id: str) -> Order:
        """Cancel a pending order; filled, rejected or unknown orders raise."""
        orders = self._repository.list_orders(account_id)
        target = next((order for order in orders if order.order_id == order_id), None)
        if target is None:
            raise DomainError(f"order {order_id} not found for account {account_id}")
        if target.status is not OrderStatus.PENDING:
            raise DomainError(
                f"cannot cancel order {order_id} in status {target.status.value}"
            )
        updated = target.model_copy(update={"status": OrderStatus.CANCELLED})
        self._repository.update_order(order_id, updated, None)
        return updated

    def evaluate_strategy(
        self,
        account_id: str,
        strategy_name: str,
        params: dict[str, Any] | None = None,
        risk: RiskConfig | None = None,
    ) -> list[Order]:
        """Evaluate a registered strategy on the latest completed daily bar.

        Stops and targets are checked first, then the strategy runs on the
        completed daily history. The stored cursor (per account, strategy and
        instrument) prevents the same bar from being evaluated twice. Orders
        created in the evaluation are persisted with ``source`` set to
        ``"strategy:<name>"`` and returned, including rejected ones.
        """
        account = self._repository.get_account(account_id)
        instrument = self._load_instrument(account.instrument_id)
        now = self._now()
        bars = self._provider.get_bars(
            account.instrument_id,
            Timeframe.D1,
            now - timedelta(days=500),
            now,
            AdjustmentPolicy.RAW,
        )
        completed = tuple(
            bar for bar in bars.bars if bar.open_time + timedelta(days=1) <= now
        )
        if not completed:
            raise InsufficientDataError(
                f"no completed daily bars available for {account.instrument_id}"
            )
        last_bar = completed[-1]
        cursor = self._repository.get_cursor(
            account.id, strategy_name, account.instrument_id
        )
        if cursor is not None and cursor >= last_bar.open_time:
            return []
        broker, _ = self._replay(account, instrument)
        source = f"strategy:{strategy_name}"
        created: list[Order] = []

        for stop_order in broker.check_stops(last_bar):
            self._persist(broker, account.id, stop_order, source)
            created.append(stop_order)

        strategy = get_strategy(strategy_name, params)
        position = broker.position
        position_state: PositionState | None
        if position is not None:
            bars_held = sum(
                1 for bar in completed if bar.open_time > position.entry_time
            )
            position_state = PositionState(
                quantity=position.quantity,
                avg_price=position.avg_price,
                bars_held=bars_held,
            )
        else:
            position_state = None
        decision = strategy.on_bar(
            StrategyContext(
                instrument=instrument,
                bars=completed,
                position=position_state,
                params=strategy.params,
            )
        )
        signal = decision.signal_type
        if signal is SignalType.ENTER_LONG or signal is SignalType.ENTER_SHORT:
            side = (
                OrderSide.BUY
                if signal is SignalType.ENTER_LONG
                else OrderSide.SELL
            )
            if broker.position is not None:
                rejected = broker.record_rejection(
                    side, Decimal("0"), now, "position_already_open"
                )
                self._persist(broker, account.id, rejected, source)
                created.append(rejected)
            else:
                quote = self._provider.get_latest_quote(account.instrument_id)
                config = risk if risk is not None else RiskConfig()
                quantity = size_position(
                    config,
                    equity=broker.cash,
                    price=quote.price,
                    instrument=instrument,
                    stop_loss=decision.stop_loss,
                )
                peak_equity = Money(
                    max(account.initial_cash.amount, broker.cash.amount),
                    account.base_currency,
                )
                approval = RiskGuard(config).approve_entry(
                    side,
                    quantity,
                    equity=broker.cash,
                    price=quote.price,
                    instrument=instrument,
                    peak_equity=peak_equity,
                    day_start_equity=broker.cash,
                )
                if not approval.allowed:
                    rejected = broker.record_rejection(
                        side,
                        quantity,
                        now,
                        approval.reason
                        if approval.reason is not None
                        else "entry_rejected",
                    )
                    self._persist(broker, account.id, rejected, source)
                    created.append(rejected)
                else:
                    entry = broker.submit_market_order(
                        side,
                        approval.quantity,
                        quote.price,
                        now,
                        reason=decision.reason.code,
                        stop_loss=decision.stop_loss,
                        take_profit=decision.take_profit,
                        client_tag=source,
                    )
                    self._persist(broker, account.id, entry, source)
                    created.append(entry)
        elif signal is SignalType.EXIT:
            if broker.position is None:
                rejected = broker.record_rejection(
                    OrderSide.SELL, Decimal("0"), now, "no_position"
                )
                self._persist(broker, account.id, rejected, source)
                created.append(rejected)
            else:
                open_position = broker.position
                side = OrderSide.SELL if open_position.quantity > 0 else OrderSide.BUY
                exit_quantity = abs(open_position.quantity)
                quote = self._provider.get_latest_quote(account.instrument_id)
                exit_order = broker.submit_market_order(
                    side,
                    exit_quantity,
                    quote.price,
                    now,
                    reason=decision.reason.code,
                    client_tag=source,
                )
                self._persist(broker, account.id, exit_order, source)
                created.append(exit_order)

        self._repository.set_cursor(
            account.id, strategy_name, account.instrument_id, last_bar.open_time
        )
        return created

    def snapshot(self, account_id: str) -> PaperSnapshot:
        """Mark the account to the latest quote and return a full snapshot."""
        account = self._repository.get_account(account_id)
        instrument = self._load_instrument(account.instrument_id)
        quote = self._provider.get_latest_quote(account.instrument_id)
        broker, _ = self._replay(account, instrument)
        currency = account.base_currency
        positions: list[PaperPosition] = []
        position = broker.position
        if position is not None:
            market_value = Money(position.quantity * quote.price, currency)
            unrealized = Money(
                (quote.price - position.avg_price) * position.quantity, currency
            )
            positions.append(
                PaperPosition(
                    instrument_id=account.instrument_id,
                    quantity=position.quantity,
                    avg_price=position.avg_price,
                    market_price=quote.price,
                    market_value=market_value,
                    unrealized_pnl=unrealized,
                )
            )
        equity = broker.cash
        for paper_position in positions:
            equity = equity + paper_position.market_value
        realized_amount = sum(
            (trade.pnl.amount for trade in broker.trades), Decimal("0")
        )
        unrealized_amount = sum(
            (item.unrealized_pnl.amount for item in positions), Decimal("0")
        )
        return PaperSnapshot(
            account_id=account.id,
            base_currency=currency,
            initial_cash=account.initial_cash,
            cash=broker.cash,
            positions=positions,
            orders=self._repository.list_orders(account.id),
            trades=list(broker.trades),
            equity=equity,
            realized_pnl=Money(realized_amount, currency),
            unrealized_pnl=Money(unrealized_amount, currency),
            quote=quote,
        )
