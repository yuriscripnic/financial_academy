"""Strategy contracts, built-in strategies and the strategy registry.

Importing this package registers the built-in strategies so that
:func:`get_strategy` and :func:`list_strategies` can discover them.
"""

from marketlab.strategies.base import (
    STRATEGIES,
    PositionState,
    Strategy,
    StrategyContext,
    StrategyInfo,
    get_strategy,
    list_strategies,
    register,
)
from marketlab.strategies.rsi_reversion import RsiReversionParams, RsiReversionStrategy
from marketlab.strategies.sma_cross import SmaCrossParams, SmaCrossStrategy

__all__ = [
    "STRATEGIES",
    "PositionState",
    "RsiReversionParams",
    "RsiReversionStrategy",
    "SmaCrossParams",
    "SmaCrossStrategy",
    "Strategy",
    "StrategyContext",
    "StrategyInfo",
    "get_strategy",
    "list_strategies",
    "register",
]
