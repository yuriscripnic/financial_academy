"""Configuration and result models for single-instrument backtests.

Both models are immutable Pydantic value objects with no hidden defaults:
``BacktestConfig`` carries the caller's initial cash and explicit risk
configuration, and ``BacktestResult`` captures the complete, auditable output
of a run (orders, fills, trades, equity curve, data provenance and the
resolved cost model with its fallback flag).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from marketlab.backtest.costs import CostModel
from marketlab.backtest.risk import RiskConfig
from marketlab.domain.execution import EquityPoint, Fill, Order, Trade
from marketlab.domain.instruments import Instrument
from marketlab.domain.market_data import DataProvenance
from marketlab.domain.money import Money


class BacktestConfig(BaseModel):
    """Immutable configuration of a backtest run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    initial_cash: Money
    risk: RiskConfig = RiskConfig()


class BacktestResult(BaseModel):
    """Immutable, auditable output of a single-instrument backtest."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instrument: Instrument
    strategy_name: str
    params: dict[str, Any]
    bars_count: int
    initial_cash: Money
    orders: list[Order]
    fills: list[Fill]
    trades: list[Trade]
    equity_curve: list[EquityPoint]
    provenance: list[DataProvenance]
    cost_model: CostModel
    cost_is_default: bool
