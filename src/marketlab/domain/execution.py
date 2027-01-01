"""Execution-domain primitives shared by backtesting and paper trading."""

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from marketlab.domain.errors import CurrencyMismatchError
from marketlab.domain.money import Money


class OrderSide(StrEnum):
    """Direction of an order: buying or selling an instrument."""

    BUY = "buy"
    SELL = "sell"


class OrderType(StrEnum):
    """Execution style of an order."""

    MARKET = "market"
    LIMIT = "limit"


class OrderStatus(StrEnum):
    """Lifecycle state of an order."""

    PENDING = "pending"
    FILLED = "filled"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


def _validate_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return value.astimezone(UTC)


def _require_finite_positive(value: Decimal, field: str) -> Decimal:
    if not value.is_finite() or value <= 0:
        raise ValueError(f"{field} must be finite and positive, got {value!r}")
    return value


def _require_non_blank(value: str, field: str) -> str:
    if not value.strip():
        raise ValueError(f"{field} must not be blank")
    return value


class CostBreakdown(BaseModel):
    """Itemized simulated trading costs, cash costs and total cost.

    ``cash_costs`` are the explicit cash outflows (commission plus exchange
    fees). ``slippage_cost`` is a notional cost representing the adverse price
    difference versus the reference price and is included in ``total``.
    All amounts must share the same currency.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    commission: Money
    exchange_fees: Money
    slippage_cost: Money
    total: Money

    @model_validator(mode="after")
    def _check_same_currency(self) -> Self:
        currencies = {
            self.commission.currency,
            self.exchange_fees.currency,
            self.slippage_cost.currency,
            self.total.currency,
        }
        if len(currencies) != 1:
            raise CurrencyMismatchError(
                f"cost breakdown components must share one currency, got {sorted(currencies)}"
            )
        return self

    @property
    def cash_costs(self) -> Money:
        """Commission plus exchange fees actually paid in cash."""
        return self.commission + self.exchange_fees


class Order(BaseModel):
    """An order submitted to the simulated broker.

    ``reason`` holds the rejection reason code when the order is ``REJECTED``
    and otherwise the strategy or exit reason code. Rejected orders preserve
    the submitted quantity (including invalid values) for audit purposes, so
    the quantity is only constrained to be positive and finite for non-rejected
    orders.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=True)

    order_id: str
    instrument_id: str
    side: OrderSide
    quantity: Decimal
    order_type: OrderType
    created_at: datetime
    status: OrderStatus
    limit_price: Decimal | None = None
    filled_quantity: Decimal = Decimal("0")
    avg_fill_price: Decimal | None = None
    reason: str | None = None
    client_tag: str | None = None
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None

    @field_validator("order_id", "instrument_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return _require_non_blank(value, "order_id/instrument_id")

    @field_validator("created_at")
    @classmethod
    def _check_created_at(cls, value: datetime) -> datetime:
        return _validate_aware_utc(value)

    @field_validator("limit_price", "avg_fill_price")
    @classmethod
    def _check_price(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return _require_finite_positive(value, "price")

    @field_validator("filled_quantity")
    @classmethod
    def _check_filled_quantity(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value < 0:
            raise ValueError(f"filled_quantity must be finite and non-negative, got {value!r}")
        return value

    @model_validator(mode="after")
    def _check_state_invariants(self) -> Self:
        if self.status is not OrderStatus.REJECTED:
            if not self.quantity.is_finite() or self.quantity <= 0:
                raise ValueError(f"quantity must be finite and positive, got {self.quantity!r}")
            for value in (self.stop_loss, self.take_profit):
                if value is not None:
                    _require_finite_positive(value, "stop_loss/take_profit")
        if self.status is OrderStatus.FILLED:
            if self.filled_quantity <= 0 or self.filled_quantity > self.quantity:
                raise ValueError("filled_quantity must be in (0, quantity] for a filled order")
            if self.avg_fill_price is None:
                raise ValueError("avg_fill_price is required for a filled order")
        return self


class Fill(BaseModel):
    """A confirmed execution of an order at a single price with its costs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    order_id: str
    instrument_id: str
    side: OrderSide
    quantity: Decimal
    price: Decimal
    timestamp: datetime
    costs: CostBreakdown

    @field_validator("order_id", "instrument_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return _require_non_blank(value, "order_id/instrument_id")

    @field_validator("quantity")
    @classmethod
    def _check_quantity(cls, value: Decimal) -> Decimal:
        return _require_finite_positive(value, "quantity")

    @field_validator("price")
    @classmethod
    def _check_price(cls, value: Decimal) -> Decimal:
        return _require_finite_positive(value, "price")

    @field_validator("timestamp")
    @classmethod
    def _check_timestamp(cls, value: datetime) -> datetime:
        return _validate_aware_utc(value)


class SimulatedPosition(BaseModel):
    """An open simulated position; ``quantity`` is positive long and negative short."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instrument_id: str
    quantity: Decimal
    avg_price: Decimal
    entry_time: datetime
    entry_reason: str | None = None
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    entry_costs: Money

    @field_validator("instrument_id")
    @classmethod
    def _check_instrument_id(cls, value: str) -> str:
        return _require_non_blank(value, "instrument_id")

    @field_validator("quantity")
    @classmethod
    def _check_quantity(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value == 0:
            raise ValueError(f"position quantity must be finite and non-zero, got {value!r}")
        return value

    @field_validator("avg_price")
    @classmethod
    def _check_avg_price(cls, value: Decimal) -> Decimal:
        return _require_finite_positive(value, "avg_price")

    @field_validator("entry_time")
    @classmethod
    def _check_entry_time(cls, value: datetime) -> datetime:
        return _validate_aware_utc(value)

    @field_validator("stop_loss", "take_profit")
    @classmethod
    def _check_stop(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return _require_finite_positive(value, "stop_loss/take_profit")

    @field_validator("entry_costs")
    @classmethod
    def _check_entry_costs(cls, value: Money) -> Money:
        if not value.amount.is_finite() or value.amount < 0:
            raise ValueError(f"entry_costs must be finite and non-negative, got {value.amount!r}")
        return value


class Trade(BaseModel):
    """A completed round trip; ``side`` is the entry side (BUY for long, SELL for short)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instrument_id: str
    side: OrderSide
    entry_time: datetime
    exit_time: datetime
    entry_price: Decimal
    exit_price: Decimal
    quantity: Decimal
    gross_pnl: Money
    costs: Money
    pnl: Money
    entry_reason: str | None = None
    exit_reason: str | None = None

    @field_validator("instrument_id")
    @classmethod
    def _check_instrument_id(cls, value: str) -> str:
        return _require_non_blank(value, "instrument_id")

    @field_validator("entry_time", "exit_time")
    @classmethod
    def _check_times(cls, value: datetime) -> datetime:
        return _validate_aware_utc(value)

    @field_validator("entry_price", "exit_price")
    @classmethod
    def _check_price(cls, value: Decimal) -> Decimal:
        return _require_finite_positive(value, "price")

    @field_validator("quantity")
    @classmethod
    def _check_quantity(cls, value: Decimal) -> Decimal:
        return _require_finite_positive(value, "quantity")

    @model_validator(mode="after")
    def _check_consistent(self) -> Self:
        if self.exit_time < self.entry_time:
            raise ValueError("exit_time must not precede entry_time")
        currencies = {self.gross_pnl.currency, self.costs.currency, self.pnl.currency}
        if len(currencies) != 1:
            raise CurrencyMismatchError(
                f"trade money fields must share one currency, got {sorted(currencies)}"
            )
        return self


class EquityPoint(BaseModel):
    """A mark-to-market snapshot of cash, position and total equity."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timestamp: datetime
    cash: Money
    position_quantity: Decimal
    close: Decimal
    equity: Money

    @field_validator("timestamp")
    @classmethod
    def _check_timestamp(cls, value: datetime) -> datetime:
        return _validate_aware_utc(value)

    @field_validator("position_quantity")
    @classmethod
    def _check_position_quantity(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError(f"position_quantity must be finite, got {value!r}")
        return value

    @field_validator("close")
    @classmethod
    def _check_close(cls, value: Decimal) -> Decimal:
        return _require_finite_positive(value, "close")

    @model_validator(mode="after")
    def _check_currency(self) -> Self:
        if self.cash.currency != self.equity.currency:
            raise CurrencyMismatchError(
                f"equity currency {self.equity.currency} does not match cash currency "
                f"{self.cash.currency}"
            )
        return self
