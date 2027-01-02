"""RSI mean-reversion strategy with fixed stop-loss and take-profit targets."""

from __future__ import annotations

import math
from decimal import Decimal
from typing import ClassVar

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from marketlab.analysis.indicators import rsi
from marketlab.domain.signals import SignalReason, SignalType, StrategyDecision
from marketlab.strategies.base import (
    Strategy,
    StrategyContext,
    quantize_price,
    register,
)


class RsiReversionParams(BaseModel):
    """Parameters of the RSI mean-reversion strategy."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    period: int = Field(default=14, ge=1)
    oversold: float = Field(default=30.0, allow_inf_nan=False)
    overbought: float = Field(default=70.0, allow_inf_nan=False)
    exit_level: float = Field(default=50.0, allow_inf_nan=False)
    stop_loss_pct: float = Field(default=0.05, gt=0.0, allow_inf_nan=False)
    take_profit_pct: float = Field(default=0.10, gt=0.0, allow_inf_nan=False)
    allow_short: bool = False

    @model_validator(mode="after")
    def _check_thresholds(self) -> RsiReversionParams:
        if not (0 < self.oversold < self.exit_level < self.overbought < 100):
            raise ValueError(
                "RSI thresholds must satisfy 0 < oversold < exit_level < overbought < 100"
            )
        return self


class RsiReversionStrategy(Strategy):
    """Buy oversold exits, optionally short overbought exits, exit at ``exit_level``.

    Stops and targets are fixed percentage levels computed from the entry bar's
    close and quantized to 8 decimal places.
    """

    name: ClassVar[str] = "rsi_reversion"
    title_pt: ClassVar[str] = (
        "RSI Mean Reversion with Fixed Targets (Reversão ao RSI com Alvos Fixos)"
    )
    description_pt: ClassVar[str] = (
        "Mean reversion (reversão à média): buys when the RSI crosses below the "
        "oversold (sobrevendido) zone and, if allow_short is enabled, sells short "
        "when it crosses above the overbought (sobrecomprado) zone; exits at the "
        "exit level with fixed percentage stop-loss (stop de perda) and take-profit "
        "(alvo de lucro) targets."
    )
    params_model: ClassVar[type[BaseModel]] = RsiReversionParams

    @property
    def params(self) -> RsiReversionParams:
        if not isinstance(self._params, RsiReversionParams):
            raise TypeError("RsiReversionStrategy params must be RsiReversionParams")
        return self._params

    def required_indicators(self) -> tuple[str, ...]:
        return ("rsi",)

    def on_bar(self, ctx: StrategyContext) -> StrategyDecision:
        if not isinstance(ctx.params, RsiReversionParams):
            raise TypeError(
                "RsiReversionStrategy requires StrategyContext.params to be "
                f"RsiReversionParams, got {type(ctx.params).__name__}"
            )
        params = ctx.params
        bars = list(ctx.bars)
        if len(bars) <= params.period + 1:
            return _hold(
                "insufficient_history",
                "Insufficient history for the RSI with reliable warm-up.",
                {"history": float(len(bars))},
            )

        closes = pd.Series([float(bar.close) for bar in bars], dtype=float)
        rsi_values = rsi(closes, params.period)
        prev_rsi = float(rsi_values.iloc[-2])
        cur_rsi = float(rsi_values.iloc[-1])
        if math.isnan(prev_rsi) or math.isnan(cur_rsi):
            return _hold(
                "insufficient_history",
                "RSI is still undefined (NaN) for the available history.",
                {"history": float(len(bars))},
            )

        quantity = ctx.position.quantity if ctx.position is not None else Decimal("0")
        close_last = bars[-1].close
        values: dict[str, float | Decimal | str] = {
            "rsi": cur_rsi,
            "prev_rsi": prev_rsi,
            "close": float(close_last),
        }
        stop_pct = Decimal(str(params.stop_loss_pct))
        take_pct = Decimal(str(params.take_profit_pct))
        one = Decimal("1")

        if quantity == 0:
            if prev_rsi >= params.oversold and cur_rsi < params.oversold:
                stop_loss = quantize_price(close_last * (one - stop_pct))
                take_profit = quantize_price(close_last * (one + take_pct))
                return StrategyDecision(
                    signal_type=SignalType.ENTER_LONG,
                    reason=SignalReason(
                        code="rsi_oversold",
                        message=(
                            f"RSI crossed below {params.oversold:g} "
                            f"(from {prev_rsi:.2f} to {cur_rsi:.2f}); "
                            f"mean-reversion buy with stop-loss at {stop_loss} "
                            f"and take-profit at {take_profit}."
                        ),
                        values=values,
                    ),
                    stop_loss=stop_loss,
                    take_profit=take_profit,
                )
            if (
                params.allow_short
                and prev_rsi <= params.overbought
                and cur_rsi > params.overbought
            ):
                stop_loss = quantize_price(close_last * (one + stop_pct))
                take_profit = quantize_price(close_last * (one - take_pct))
                return StrategyDecision(
                    signal_type=SignalType.ENTER_SHORT,
                    reason=SignalReason(
                        code="rsi_overbought",
                        message=(
                            f"RSI crossed above {params.overbought:g} "
                            f"(from {prev_rsi:.2f} to {cur_rsi:.2f}); "
                            f"mean-reversion short sale with stop-loss at "
                            f"{stop_loss} and take-profit at {take_profit}."
                        ),
                        values=values,
                    ),
                    stop_loss=stop_loss,
                    take_profit=take_profit,
                )

        if quantity > 0 and cur_rsi >= params.exit_level:
            return StrategyDecision(
                signal_type=SignalType.EXIT,
                reason=SignalReason(
                    code="rsi_exit",
                    message=(
                        f"RSI at {cur_rsi:.2f} reached the exit level "
                        f"{params.exit_level:g}; close the long position."
                    ),
                    values=values,
                ),
            )
        if quantity < 0 and cur_rsi <= params.exit_level:
            return StrategyDecision(
                signal_type=SignalType.EXIT,
                reason=SignalReason(
                    code="rsi_exit",
                    message=(
                        f"RSI at {cur_rsi:.2f} reached the exit level "
                        f"{params.exit_level:g}; close the short position."
                    ),
                    values=values,
                ),
            )
        return _hold(
            "no_signal",
            "No RSI entry or exit signal for the current position.",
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


register(RsiReversionStrategy)
