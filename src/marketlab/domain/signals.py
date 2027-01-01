"""Explicit, explainable strategy signals.

A strategy emits a :class:`StrategyDecision` for the latest known bar. Every
decision carries a :class:`SignalReason` with a machine-readable ``code`` and a
human-readable explanation, so results can be audited and taught. Price levels
(``stop_loss`` and ``take_profit``) are exact :class:`~decimal.Decimal` values.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class SignalType(StrEnum):
    """Action recommended by a strategy for the current bar."""

    ENTER_LONG = "enter_long"
    ENTER_SHORT = "enter_short"
    EXIT = "exit"
    HOLD = "hold"


class SignalReason(BaseModel):
    """Machine code plus human-readable explanation and supporting values."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    message: str
    values: dict[str, float | Decimal | str] = Field(default_factory=dict)


class StrategyDecision(BaseModel):
    """A strategy decision: signal type, reason and optional price levels."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    signal_type: SignalType
    reason: SignalReason
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
