"""Deterministic position sizing and account-level entry risk guards.

Formulas (all exact :class:`~decimal.Decimal` arithmetic):

* ``fixed_fraction``: ``equity * sizing_value / price``
* ``fixed_cash``: ``sizing_value / price``
* ``risk_per_trade``:
  ``(equity * sizing_value) / (abs(price - stop_loss) * multiplier)`` where
  ``multiplier`` is the instrument's ``point_value``, else its
  ``contract_multiplier``, else ``1``. Without a stop (or when the stop equals
  the entry price) the size is zero because the per-unit risk is undefined.

Non-fractional instruments floor the result to a whole number of lots
(``lot_size``, default 1); fractional instruments quantize down to 8 decimal
places with ``ROUND_DOWN``. Quantities that round to zero are returned as
zero.

The guard rejects entries in a fixed order — ``short_disabled``,
``not_shortable``, ``max_drawdown_halt``, ``max_daily_loss_halt``,
``invalid_quantity`` — then resizes oversized entries to the stricter of
``max_position_weight`` and ``max_exposure`` (fractions of equity) using the
same rounding rule, rejecting ``below_min_size`` when the rounded size is
zero. A configured weight/exposure limit with zero or negative equity caps
the notional at a non-positive value and therefore fails closed with
``below_min_size``.
"""

from decimal import ROUND_DOWN, ROUND_FLOOR, Decimal

from pydantic import BaseModel, ConfigDict

from marketlab.domain.execution import OrderSide
from marketlab.domain.instruments import Instrument
from marketlab.domain.money import Money
from marketlab.domain.risk import RiskConfig, SizingRule

__all__ = ["RiskConfig", "RiskDecision", "RiskGuard", "SizingRule", "size_position"]

_QUANTUM = Decimal("0.00000001")


def _require_finite(value: Decimal, field: str) -> Decimal:
    if not value.is_finite():
        raise ValueError(f"{field} must be finite, got {value!r}")
    return value


def _require_price(value: Decimal, field: str = "price") -> Decimal:
    if not value.is_finite() or value <= 0:
        raise ValueError(f"{field} must be finite and positive, got {value!r}")
    return value


def _multiplier(instrument: Instrument) -> Decimal:
    spec = instrument.spec
    if spec.point_value is not None:
        return spec.point_value
    if spec.contract_multiplier is not None:
        return spec.contract_multiplier
    return Decimal("1")


def _round_quantity(quantity: Decimal, instrument: Instrument) -> Decimal:
    spec = instrument.spec
    if spec.is_fractional:
        rounded = quantity.quantize(_QUANTUM, rounding=ROUND_DOWN)
    else:
        lot = spec.lot_size if spec.lot_size is not None else Decimal("1")
        rounded = (quantity / lot).to_integral_value(rounding=ROUND_FLOOR) * lot
    if rounded <= 0:
        return Decimal("0")
    return rounded


class RiskDecision(BaseModel):
    """Result of a risk-guard evaluation with an explicit reason code."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed: bool
    quantity: Decimal
    reason: str | None = None


def size_position(
    config: RiskConfig,
    *,
    equity: Money,
    price: Decimal,
    instrument: Instrument,
    stop_loss: Decimal | None = None,
) -> Decimal:
    """Compute the entry quantity in instrument units for ``config``.

    Raises :class:`ValueError` when ``price`` is not finite and positive,
    ``equity.amount`` or ``stop_loss`` is not finite, or ``stop_loss`` is not
    positive.
    """
    _require_finite(equity.amount, "equity")
    _require_price(price)
    if stop_loss is not None:
        _require_price(stop_loss, "stop_loss")

    if config.sizing_rule is SizingRule.FIXED_FRACTION:
        raw = equity.amount * config.sizing_value / price
    elif config.sizing_rule is SizingRule.FIXED_CASH:
        raw = config.sizing_value / price
    else:
        if stop_loss is None or stop_loss == price:
            return Decimal("0")
        risk_per_unit = abs(price - stop_loss) * _multiplier(instrument)
        raw = (equity.amount * config.sizing_value) / risk_per_unit
    return _round_quantity(raw, instrument)


class RiskGuard:
    """Evaluates entry orders against account-level risk limits."""

    def __init__(self, config: RiskConfig) -> None:
        self._config = config

    @property
    def config(self) -> RiskConfig:
        """The configuration this guard enforces."""
        return self._config

    def approve_entry(
        self,
        side: OrderSide,
        quantity: Decimal,
        *,
        equity: Money,
        price: Decimal,
        instrument: Instrument,
        peak_equity: Money,
        day_start_equity: Money,
    ) -> RiskDecision:
        """Approve, resize or reject an entry order.

        Raises :class:`ValueError` for non-finite quantities or equity values
        and for a price that is not finite and positive.
        """
        _require_finite(quantity, "quantity")
        _require_price(price)
        _require_finite(equity.amount, "equity")
        _require_finite(peak_equity.amount, "peak_equity")
        _require_finite(day_start_equity.amount, "day_start_equity")

        config = self._config
        if side is OrderSide.SELL and not config.allow_short:
            return RiskDecision(allowed=False, quantity=Decimal("0"), reason="short_disabled")
        if side is OrderSide.SELL and not instrument.spec.shortable:
            return RiskDecision(allowed=False, quantity=Decimal("0"), reason="not_shortable")
        if (
            config.max_drawdown is not None
            and peak_equity.amount > 0
            and (peak_equity.amount - equity.amount) / peak_equity.amount >= config.max_drawdown
        ):
            return RiskDecision(allowed=False, quantity=Decimal("0"), reason="max_drawdown_halt")
        if (
            config.max_daily_loss is not None
            and equity.amount <= day_start_equity.amount * (Decimal(1) - config.max_daily_loss)
        ):
            return RiskDecision(allowed=False, quantity=Decimal("0"), reason="max_daily_loss_halt")
        if quantity <= 0:
            return RiskDecision(allowed=False, quantity=Decimal("0"), reason="invalid_quantity")

        limits = [
            limit
            for limit in (config.max_position_weight, config.max_exposure)
            if limit is not None
        ]
        if limits:
            limit = min(limits)
            current_notional = quantity * price
            max_notional = equity.amount * limit
            if current_notional > max_notional:
                resized = _round_quantity(max_notional / price, instrument)
                if resized <= 0:
                    return RiskDecision(
                        allowed=False, quantity=Decimal("0"), reason="below_min_size"
                    )
                return RiskDecision(
                    allowed=True, quantity=resized, reason="resized_to_limit"
                )
        return RiskDecision(allowed=True, quantity=quantity, reason=None)
