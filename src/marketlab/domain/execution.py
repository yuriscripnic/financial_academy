"""Execution-domain primitives shared by backtesting and paper trading."""

from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from marketlab.domain.errors import CurrencyMismatchError
from marketlab.domain.money import Money


class OrderSide(StrEnum):
    """Direction of an order: buying or selling an instrument."""

    BUY = "buy"
    SELL = "sell"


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
