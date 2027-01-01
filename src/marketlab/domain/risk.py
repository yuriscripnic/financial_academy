"""Risk configuration primitives shared by backtesting and paper trading.

``RiskConfig`` holds only explicit, caller-supplied assumptions; it never
reads environment state and carries no hidden defaults beyond the documented
ones. ``sizing_value`` is interpreted according to ``sizing_rule``:

* ``fixed_fraction`` — fraction of equity committed to the position;
* ``fixed_cash`` — cash amount in the instrument quote currency;
* ``risk_per_trade`` — fraction of equity risked between entry and stop.

The limit fields are fractions in ``(0, 1]`` of account equity. A ``None``
limit disables that guard.
"""

from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator


class SizingRule(StrEnum):
    """How position size is derived from equity and price."""

    FIXED_FRACTION = "fixed_fraction"
    FIXED_CASH = "fixed_cash"
    RISK_PER_TRADE = "risk_per_trade"


class RiskConfig(BaseModel):
    """Immutable position-sizing and account risk-guard configuration."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sizing_rule: SizingRule = SizingRule.FIXED_FRACTION
    sizing_value: Decimal = Decimal("0.95")
    max_position_weight: Decimal | None = None
    max_exposure: Decimal | None = None
    max_daily_loss: Decimal | None = None
    max_drawdown: Decimal | None = None
    allow_short: bool = False

    @field_validator("sizing_value")
    @classmethod
    def _check_sizing_value(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value <= 0:
            raise ValueError(f"sizing_value must be finite and positive, got {value!r}")
        return value

    @field_validator("max_position_weight", "max_exposure", "max_daily_loss", "max_drawdown")
    @classmethod
    def _check_limit(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and (
            not value.is_finite() or not (Decimal(0) < value <= Decimal(1))
        ):
            raise ValueError(f"risk limit must be finite and in (0, 1], got {value!r}")
        return value
