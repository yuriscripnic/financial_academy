"""Strategy contract, runtime context and strategy registry.

Strategies are deliberately UI- and broker-independent: they only observe a
:class:`StrategyContext` (history up to the current bar, current position and
validated parameters) and return an explicit :class:`StrategyDecision`. They
never place orders or mutate state, which keeps rule evaluation deterministic
and prevents look-ahead when the caller passes only past bars.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict

from marketlab.domain.instruments import Instrument
from marketlab.domain.market_data import Bar
from marketlab.domain.signals import StrategyDecision

_PRICE_QUANTUM = Decimal("0.00000001")


def quantize_price(value: Decimal) -> Decimal:
    """Round a price level to 8 decimal places using ``ROUND_HALF_UP``."""
    return value.quantize(_PRICE_QUANTUM, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class PositionState:
    """Open position as seen by a strategy (signed ``quantity``)."""

    quantity: Decimal
    avg_price: Decimal
    bars_held: int


@dataclass(frozen=True)
class StrategyContext:
    """Inputs available to a strategy on the current bar.

    ``bars`` holds only completed history up to and including the current bar.
    ``instrument`` is pass-through metadata and may be ``None`` in pure rule
    tests. ``params`` is the validated parameter model for this call.
    """

    instrument: Instrument | None
    bars: Sequence[Bar]
    position: PositionState | None
    params: BaseModel


class Strategy(ABC):
    """Common interface for trading strategies."""

    name: ClassVar[str]
    title_pt: ClassVar[str]
    description_pt: ClassVar[str]
    params_model: ClassVar[type[BaseModel]]

    def __init__(self, params: BaseModel | None = None) -> None:
        if params is None:
            validated = self.params_model()
        elif isinstance(params, self.params_model):
            validated = params
        else:
            raise TypeError(
                f"{type(self).__name__} expects params of type "
                f"{self.params_model.__name__}, got {type(params).__name__}"
            )
        self._params: BaseModel = validated

    @property
    def params(self) -> BaseModel:
        """Validated parameter model configured on this strategy."""
        return self._params

    @abstractmethod
    def required_indicators(self) -> tuple[str, ...]:
        """Names of the indicators consumed by this strategy."""

    @abstractmethod
    def on_bar(self, ctx: StrategyContext) -> StrategyDecision:
        """Return the decision for the latest bar in ``ctx.bars``."""


class StrategyInfo(BaseModel):
    """Registry metadata for a strategy, including its parameter JSON schema."""

    model_config = ConfigDict(frozen=True)

    name: str
    title_pt: str
    description_pt: str
    params_schema: dict[str, Any]


STRATEGIES: dict[str, type[Strategy]] = {}


def register(cls: type[Strategy]) -> type[Strategy]:
    """Register a strategy class under its ``name``.

    Returns ``cls`` so it can be used as a decorator. Duplicate names raise
    ``ValueError`` to keep registry lookup deterministic.
    """
    name = cls.name
    if name in STRATEGIES:
        raise ValueError(f"strategy {name!r} is already registered")
    STRATEGIES[name] = cls
    return cls


def get_strategy(name: str, params: dict[str, Any] | None = None) -> Strategy:
    """Instantiate the registered strategy ``name`` with optional parameters.

    ``params`` is validated by the strategy's ``params_model`` (which forbids
    unknown keys). Unknown strategy names raise ``KeyError``.
    """
    try:
        cls = STRATEGIES[name]
    except KeyError:
        raise KeyError(f"unknown strategy {name!r}") from None
    if params is None:
        return cls()
    return cls(cls.params_model(**params))


def list_strategies() -> list[StrategyInfo]:
    """Return registry metadata sorted deterministically by strategy name."""
    return [
        StrategyInfo(
            name=name,
            title_pt=cls.title_pt,
            description_pt=cls.description_pt,
            params_schema=cls.params_model.model_json_schema(),
        )
        for name, cls in sorted(STRATEGIES.items())
    ]
