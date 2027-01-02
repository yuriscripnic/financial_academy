"""SMA crossover trend-following strategy with an ATR-based stop."""

from __future__ import annotations

import math
from decimal import Decimal
from typing import ClassVar

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from marketlab.analysis.indicators import atr, sma
from marketlab.domain.signals import SignalReason, SignalType, StrategyDecision
from marketlab.strategies.base import (
    Strategy,
    StrategyContext,
    quantize_price,
    register,
)


class SmaCrossParams(BaseModel):
    """Parameters of the SMA crossover strategy with an ATR stop."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fast_period: int = Field(default=20, ge=1)
    slow_period: int = Field(default=50, ge=1)
    atr_period: int = Field(default=14, ge=1)
    atr_stop_multiple: float = Field(default=2.0, ge=1.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _check_periods(self) -> SmaCrossParams:
        if self.fast_period >= self.slow_period:
            raise ValueError("fast_period must be strictly less than slow_period")
        return self


class SmaCrossStrategy(Strategy):
    """Long-only trend following: buy on fast-over-slow cross, exit on cross down.

    The initial stop is ``close - atr_stop_multiple * ATR``. On a short position
    neither entry nor exit is signalled (the strategy is long-only).
    """

    name: ClassVar[str] = "sma_cross"
    title_pt: ClassVar[str] = (
        "Moving Average Crossover with ATR Stop (Cruzamento de Médias com Stop ATR)"
    )
    description_pt: ClassVar[str] = (
        "Trend following: buys when the fast SMA crosses above the slow SMA with "
        "the position flat and closes the long position when the fast SMA crosses "
        "below; stop-loss (stop de perda) calculated as the close minus a multiple "
        "of ATR."
    )
    params_model: ClassVar[type[BaseModel]] = SmaCrossParams

    @property
    def params(self) -> SmaCrossParams:
        if not isinstance(self._params, SmaCrossParams):
            raise TypeError("SmaCrossStrategy params must be SmaCrossParams")
        return self._params

    def required_indicators(self) -> tuple[str, ...]:
        return ("sma", "atr")

    def on_bar(self, ctx: StrategyContext) -> StrategyDecision:
        if not isinstance(ctx.params, SmaCrossParams):
            raise TypeError(
                "SmaCrossStrategy requires StrategyContext.params to be SmaCrossParams, "
                f"got {type(ctx.params).__name__}"
            )
        params = ctx.params
        bars = list(ctx.bars)
        if len(bars) <= params.slow_period + params.atr_period:
            return _hold(
                "insufficient_history",
                "Insufficient history for the slow SMA and ATR with reliable warm-up.",
                {"history": float(len(bars))},
            )

        closes = pd.Series([float(bar.close) for bar in bars], dtype=float)
        highs = pd.Series([float(bar.high) for bar in bars], dtype=float)
        lows = pd.Series([float(bar.low) for bar in bars], dtype=float)
        fast = sma(closes, params.fast_period)
        slow = sma(closes, params.slow_period)
        atr_values = atr(highs, lows, closes, params.atr_period)

        fast_prev = float(fast.iloc[-2])
        fast_last = float(fast.iloc[-1])
        slow_prev = float(slow.iloc[-2])
        slow_last = float(slow.iloc[-1])
        atr_last = float(atr_values.iloc[-1])
        if any(
            math.isnan(value)
            for value in (fast_prev, fast_last, slow_prev, slow_last, atr_last)
        ):
            return _hold(
                "insufficient_history",
                "Indicators are still undefined (NaN) for the available history.",
                {"history": float(len(bars))},
            )

        quantity = ctx.position.quantity if ctx.position is not None else Decimal("0")
        close_last = bars[-1].close
        values: dict[str, float | Decimal | str] = {
            "fast": fast_last,
            "slow": slow_last,
            "atr": atr_last,
            "close": float(close_last),
        }
        crossed_up = fast_prev <= slow_prev and fast_last > slow_last
        crossed_down = fast_prev >= slow_prev and fast_last < slow_last

        if quantity == 0 and crossed_up:
            stop_loss = quantize_price(
                close_last
                - Decimal(str(params.atr_stop_multiple)) * Decimal(str(atr_last))
            )
            return StrategyDecision(
                signal_type=SignalType.ENTER_LONG,
                reason=SignalReason(
                    code="sma_cross_up",
                    message=(
                        f"Golden cross (cruzamento de alta): fast SMA "
                        f"({fast_last:.4f}) above slow SMA ({slow_last:.4f}); "
                        f"ATR stop-loss at {stop_loss}."
                    ),
                    values=values,
                ),
                stop_loss=stop_loss,
            )
        if quantity > 0 and crossed_down:
            return StrategyDecision(
                signal_type=SignalType.EXIT,
                reason=SignalReason(
                    code="sma_cross_down",
                    message=(
                        f"Death cross (cruzamento de baixa): fast SMA "
                        f"({fast_last:.4f}) below slow SMA ({slow_last:.4f}); "
                        f"close the long position."
                    ),
                    values=values,
                ),
            )
        return _hold(
            "no_signal",
            "No moving-average crossover applicable to the current position.",
            values,
        )


def _hold(
    code: str,
    message: str,
    values: dict[str, float | Decimal | str] | None = None,
) -> StrategyDecision:
    return StrategyDecision(
        signal_type=SignalType.HOLD,
        reason=SignalReason(code=code, message=message, values=values or {}),
    )


register(SmaCrossStrategy)
