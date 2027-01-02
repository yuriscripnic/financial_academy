import json
from dataclasses import FrozenInstanceError, is_dataclass
from decimal import Decimal

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from marketlab.domain.signals import SignalReason, SignalType, StrategyDecision
from marketlab.strategies import STRATEGIES, get_strategy, list_strategies, register
from marketlab.strategies.base import (
    PositionState,
    Strategy,
    StrategyContext,
    StrategyInfo,
)
from marketlab.strategies.rsi_reversion import RsiReversionParams, RsiReversionStrategy
from marketlab.strategies.sma_cross import SmaCrossParams, SmaCrossStrategy


def test_registry_lists_and_validates_params():
    assert {"sma_cross", "rsi_reversion"} <= {i.name for i in list_strategies()}
    assert get_strategy("sma_cross", {"fast_period": 5, "slow_period": 10}).params.fast_period == 5
    with pytest.raises(KeyError):
        get_strategy("nope")


def test_list_strategies_is_sorted_with_metadata_and_schema():
    infos = list_strategies()
    names = [i.name for i in infos]
    assert names == sorted(names)
    assert {"sma_cross", "rsi_reversion"} <= set(names)
    by_name = {i.name: i for i in infos}
    sma = by_name["sma_cross"]
    rsi = by_name["rsi_reversion"]
    assert isinstance(sma, StrategyInfo)
    assert (
        sma.title_pt
        == "Moving Average Crossover with ATR Stop (Cruzamento de Médias com Stop ATR)"
    )
    assert (
        rsi.title_pt
        == "RSI Mean Reversion with Fixed Targets (Reversão ao RSI com Alvos Fixos)"
    )
    for info in infos:
        assert info.description_pt.strip() != ""
        assert info.params_schema["type"] == "object"
        assert "properties" in info.params_schema
        json.dumps(info.params_schema)
    assert set(sma.params_schema["properties"]) == {
        "fast_period",
        "slow_period",
        "atr_period",
        "atr_stop_multiple",
    }
    assert set(rsi.params_schema["properties"]) == {
        "period",
        "oversold",
        "overbought",
        "exit_level",
        "stop_loss_pct",
        "take_profit_pct",
        "allow_short",
    }
    with pytest.raises(ValidationError):
        sma.name = "other"  # type: ignore[misc]


def test_get_strategy_defaults_and_rejects_unknown_params():
    sma = get_strategy("sma_cross")
    assert isinstance(sma, SmaCrossStrategy)
    assert isinstance(sma.params, SmaCrossParams)
    assert (
        sma.params.fast_period,
        sma.params.slow_period,
        sma.params.atr_period,
        sma.params.atr_stop_multiple,
    ) == (20, 50, 14, 2.0)
    rsi = get_strategy("rsi_reversion")
    assert isinstance(rsi, RsiReversionStrategy)
    assert isinstance(rsi.params, RsiReversionParams)
    assert rsi.params.period == 14
    custom = get_strategy(
        "rsi_reversion",
        {"period": 2, "oversold": 30.0, "exit_level": 50.0, "allow_short": True},
    )
    assert isinstance(custom.params, RsiReversionParams)
    assert custom.params.period == 2 and custom.params.allow_short is True
    with pytest.raises(ValidationError):
        get_strategy("sma_cross", {"unknown_key": 1})
    with pytest.raises(ValidationError):
        get_strategy("sma_cross", {"fast_period": 50, "slow_period": 20})


def test_required_indicators_per_strategy():
    assert SmaCrossStrategy().required_indicators() == ("sma", "atr")
    assert RsiReversionStrategy().required_indicators() == ("rsi",)


def test_strategy_instance_validates_params_type():
    s = SmaCrossStrategy()
    assert isinstance(s.params, SmaCrossParams)
    explicit = SmaCrossParams(fast_period=2, slow_period=3)
    s2 = SmaCrossStrategy(explicit)
    assert s2.params is explicit
    with pytest.raises(TypeError):
        SmaCrossStrategy(RsiReversionParams())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        SmaCrossStrategy({"fast_period": 2})  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Strategy()  # type: ignore[abstract]


def test_strategy_on_bar_rejects_mismatched_context_params():
    s = SmaCrossStrategy()
    ctx = StrategyContext(instrument=None, bars=(), position=None, params=RsiReversionParams())
    with pytest.raises(TypeError):
        s.on_bar(ctx)


def test_context_and_decisions_are_frozen_value_objects():
    params = SmaCrossParams()
    pos = PositionState(quantity=Decimal("1"), avg_price=Decimal("10"), bars_held=2)
    ctx = StrategyContext(instrument=None, bars=(), position=pos, params=params)
    assert is_dataclass(ctx) and not isinstance(ctx, BaseModel)
    assert is_dataclass(pos)
    with pytest.raises(FrozenInstanceError):
        ctx.position = None  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        pos.quantity = Decimal("2")  # type: ignore[misc]
    assert [m.value for m in SignalType] == ["enter_long", "enter_short", "exit", "hold"]
    r1 = SignalReason(code="c", message="m")
    r2 = SignalReason(code="c", message="m")
    assert r1.values == {} and r1.values is not r2.values
    with pytest.raises(ValidationError):
        SignalReason(code="c", message="m", extra=1)  # type: ignore[call-arg]
    d = StrategyDecision(signal_type=SignalType.HOLD, reason=r1)
    assert d.stop_loss is None and d.take_profit is None
    with pytest.raises(ValidationError):
        d.signal_type = SignalType.EXIT  # type: ignore[misc]
    with pytest.raises(ValidationError):
        StrategyDecision(signal_type=SignalType.HOLD, reason=r1, unknown=True)  # type: ignore[call-arg]


class _DummyParams(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    value: int = 1


class _DummyStrategy(Strategy):
    name = "dummy_test"
    title_pt = "Estratégia de teste"
    description_pt = "Apenas para testar o registro."
    params_model = _DummyParams

    def required_indicators(self) -> tuple[str, ...]:
        return ()

    def on_bar(self, ctx: StrategyContext) -> StrategyDecision:
        return StrategyDecision(
            signal_type=SignalType.HOLD,
            reason=SignalReason(code="no_signal", message="sem sinal"),
        )


def test_register_adds_unique_and_rejects_duplicate_names():
    with pytest.raises(ValueError):
        register(SmaCrossStrategy)
    register(_DummyStrategy)
    try:
        assert STRATEGIES["dummy_test"] is _DummyStrategy
        inst = get_strategy("dummy_test", {"value": 7})
        assert isinstance(inst, _DummyStrategy)
        assert isinstance(inst.params, _DummyParams)
        assert inst.params.value == 7
        assert isinstance(_DummyStrategy().params, _DummyParams)
        with pytest.raises(ValidationError):
            get_strategy("dummy_test", {"unknown_key": 1})
    finally:
        STRATEGIES.pop("dummy_test", None)
    assert "dummy_test" not in STRATEGIES
