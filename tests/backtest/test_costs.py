from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from marketlab.backtest.costs import (
    CostModel,
    CostRule,
    CostSchedule,
    ResolvedCost,
    apply_slippage,
    calculate_costs,
    load_cost_schedule,
)
from marketlab.domain.errors import CurrencyMismatchError, MissingCostModelError
from marketlab.domain.execution import CostBreakdown, OrderSide
from marketlab.domain.instruments import AssetClass, Instrument, Venue
from marketlab.domain.money import Money


def _m(venue="B3"):
    return CostModel(
        model_id="x",
        commission_bps=Decimal("10"),
        exchange_fee_bps=Decimal("2"),
        slippage_bps=Decimal("5"),
        source="test",
        effective_date=date(2024, 1, 1),
    )


def _inst(ns="B3", ac=AssetClass.STOCK):
    return Instrument(
        id=f"{ns}:X",
        symbol="X",
        name="X",
        asset_class=ac,
        quote_currency="BRL",
        venue=Venue(code=ns, name=ns, timezone="UTC", calendar_name="24/7"),
    )


def test_resolve_specificity_default_flag_and_missing():
    sched = CostSchedule(
        rules=[CostRule(venue_code="B3", asset_class=None, model=_m())],
        fallback=CostModel(model_id="fb", source="assumption", effective_date=date(2024, 1, 1)),
    )
    assert sched.resolve(_inst()).is_default is False
    r = sched.resolve(_inst("CRYPTO", AssetClass.CRYPTO))
    assert r.is_default is True and r.model.model_id == "fb"
    with pytest.raises(MissingCostModelError):
        CostSchedule(rules=[]).resolve(_inst())


def test_cost_math_and_slippage_direction():
    m = CostModel(
        model_id="m",
        commission_fixed=Decimal("1"),
        commission_bps=Decimal("10"),
        exchange_fee_bps=Decimal("2"),
        slippage_bps=Decimal("5"),
        source="s",
        effective_date=date(2024, 1, 1),
    )
    b = calculate_costs(Money(Decimal("1000"), "BRL"), m)
    assert b.commission == Money(Decimal("2"), "BRL") and b.exchange_fees == Money(
        Decimal("0.2"), "BRL"
    )
    assert b.total == Money(Decimal("2.7"), "BRL") and b.cash_costs == Money(Decimal("2.2"), "BRL")
    assert apply_slippage(Decimal("10"), OrderSide.BUY, m) == Decimal("10.005")
    assert apply_slippage(Decimal("10"), OrderSide.SELL, m) == Decimal("9.995")


def test_model_requires_source_and_non_negative():
    with pytest.raises(ValueError):
        CostModel(model_id="m", source=" ", effective_date=date(2024, 1, 1))
    with pytest.raises(ValueError):
        CostModel(
            model_id="m",
            commission_bps=Decimal("-1"),
            source="s",
            effective_date=date(2024, 1, 1),
        )


def _model(model_id="m", **kwargs: Any) -> CostModel:
    defaults: dict[str, Any] = {
        "model_id": model_id,
        "source": "source",
        "effective_date": date(2024, 1, 1),
    }
    defaults.update(kwargs)
    return CostModel(**defaults)


def test_order_side_and_breakdown_currencies_and_cash_costs():
    assert OrderSide.BUY == "buy" and OrderSide.SELL == "sell"
    breakdown = CostBreakdown(
        commission=Money(Decimal("1"), "BRL"),
        exchange_fees=Money(Decimal("0.25"), "BRL"),
        slippage_cost=Money(Decimal("0.5"), "BRL"),
        total=Money(Decimal("1.75"), "BRL"),
    )
    assert breakdown.cash_costs == Money(Decimal("1.25"), "BRL")
    assert breakdown.cash_costs + breakdown.slippage_cost == breakdown.total
    with pytest.raises(CurrencyMismatchError):
        CostBreakdown(
            commission=Money(Decimal("1"), "BRL"),
            exchange_fees=Money(Decimal("0.25"), "USD"),
            slippage_cost=Money(Decimal("0.5"), "BRL"),
            total=Money(Decimal("1.75"), "BRL"),
        )


@pytest.mark.parametrize(
    "field",
    ["commission_fixed", "commission_bps", "exchange_fee_bps", "slippage_bps"],
)
def test_cost_model_rejects_negative_and_non_finite_rates(field):
    with pytest.raises(ValueError):
        _model(**{field: Decimal("-0.01")})
    with pytest.raises(ValueError):
        _model(**{field: Decimal("NaN")})
    with pytest.raises(ValueError):
        _model(**{field: Decimal("Infinity")})


def test_cost_model_validation_defaults_and_immutability():
    m = _model()
    assert m.commission_fixed == Decimal("0")
    assert m.commission_bps == Decimal("0")
    assert m.exchange_fee_bps == Decimal("0")
    assert m.slippage_bps == Decimal("0")
    with pytest.raises(ValueError):
        _model(model_id=" ")
    with pytest.raises(ValidationError):
        m.commission_bps = Decimal("1")  # type: ignore[misc]
    with pytest.raises(ValidationError):
        _model(extra="x")  # type: ignore[arg-type]


def test_cost_rule_requires_matcher_and_non_blank_venue():
    with pytest.raises(ValueError):
        CostRule(venue_code=None, asset_class=None, model=_model())
    with pytest.raises(ValueError):
        CostRule(venue_code=" ", asset_class=None, model=_model())
    rule = CostRule(venue_code=None, asset_class=AssetClass.ETF, model=_model())
    assert rule.venue_code is None and rule.asset_class is AssetClass.ETF


def test_resolve_prefers_exact_then_venue_then_asset_and_first_same_specificity():
    exact = _model("exact")
    venue = _model("venue")
    asset = _model("asset")
    venue2 = _model("venue2")
    schedule = CostSchedule(
        rules=[
            CostRule(venue_code=None, asset_class=AssetClass.STOCK, model=asset),
            CostRule(venue_code="B3", asset_class=None, model=venue),
            CostRule(venue_code="B3", asset_class=AssetClass.STOCK, model=exact),
            CostRule(venue_code="B3", asset_class=None, model=venue2),
        ]
    )
    resolved = schedule.resolve(_inst("B3", AssetClass.STOCK))
    assert resolved == ResolvedCost(model=exact, is_default=False)

    # Asset-only rule matches when the venue does not match any venue rule.
    asset_only = schedule.resolve(_inst("NYSE", AssetClass.STOCK))
    assert asset_only.model == asset and asset_only.is_default is False

    # Same specificity: first rule wins.
    schedule2 = CostSchedule(
        rules=[
            CostRule(venue_code="NYSE", asset_class=None, model=venue),
            CostRule(venue_code="NYSE", asset_class=None, model=venue2),
        ]
    )
    assert schedule2.resolve(_inst("NYSE", AssetClass.CRYPTO)).model == venue


def test_resolve_exact_rule_does_not_match_wrong_asset_or_venue():
    exact = _model("exact")
    fallback = _model("fb")
    schedule = CostSchedule(
        rules=[CostRule(venue_code="B3", asset_class=AssetClass.ETF, model=exact)],
        fallback=fallback,
    )
    resolved = schedule.resolve(_inst("B3", AssetClass.STOCK))
    assert resolved.model == fallback and resolved.is_default is True
    resolved_wrong_venue = schedule.resolve(_inst("NYSE", AssetClass.ETF))
    assert resolved_wrong_venue.model == fallback and resolved_wrong_venue.is_default is True


def test_missing_cost_model_message_mentions_instrument():
    with pytest.raises(MissingCostModelError, match="B3:X"):
        CostSchedule(rules=[]).resolve(_inst())


def test_calculate_costs_quantizes_8dp_half_up_and_preserves_currency():
    m = _model(commission_bps=Decimal("1"))
    breakdown = calculate_costs(Money(Decimal("0.00005"), "USD"), m)
    assert breakdown.commission == Money(Decimal("0.00000001"), "USD")
    assert breakdown.total == Money(Decimal("0.00000001"), "USD")
    assert breakdown.commission.currency == "USD"

    zero = calculate_costs(Money(Decimal("100"), "BRL"), _model())
    assert zero.total == Money(Decimal("0"), "BRL")
    assert zero.cash_costs == Money(Decimal("0"), "BRL")


def test_calculate_costs_rejects_negative_or_non_finite_notional():
    with pytest.raises(ValueError):
        calculate_costs(Money(Decimal("-1"), "BRL"), _model())
    with pytest.raises(ValueError):
        calculate_costs(Money(Decimal("NaN"), "BRL"), _model())


def test_apply_slippage_quantizes_and_validates():
    m = _model(slippage_bps=Decimal("5"))
    assert apply_slippage(Decimal("10"), OrderSide.BUY, m) == Decimal("10.005")
    assert apply_slippage(Decimal("10"), OrderSide.SELL, m) == Decimal("9.995")

    tiny = _model(slippage_bps=Decimal("0.00015"))
    assert apply_slippage(Decimal("1"), OrderSide.BUY, tiny) == Decimal("1.00000002")
    assert apply_slippage(Decimal("1"), OrderSide.SELL, tiny) == Decimal("0.99999999")

    for bad_price in (Decimal("0"), Decimal("-1"), Decimal("NaN"), Decimal("Infinity")):
        with pytest.raises(ValueError):
            apply_slippage(bad_price, OrderSide.BUY, m)
    absurd = _model(slippage_bps=Decimal("20000"))
    with pytest.raises(ValueError):
        apply_slippage(Decimal("10"), OrderSide.SELL, absurd)


def test_load_cost_schedule_parses_rules_fallback_and_defaults(tmp_path: Path):
    path = tmp_path / "costs.toml"
    path.write_text(
        """
[[rules]]
model_id = "b3_stock"
venue_code = "B3"
asset_class = "STOCK"
commission_fixed = "1"
commission_bps = "10"
exchange_fee_bps = "2"
slippage_bps = "5"
source = "test source"
effective_date = "2024-01-01"

[[rules]]
venue_code = "BINANCE"
asset_class = "CRYPTO"
source = "test source 2"
effective_date = "2024-02-02"

[fallback]
source = "fallback assumption"
effective_date = "2024-03-03"
""",
        encoding="utf-8",
    )
    schedule = load_cost_schedule(path)
    first = schedule.resolve(_inst("B3", AssetClass.STOCK))
    assert first.is_default is False
    assert first.model.model_id == "b3_stock"
    assert first.model.commission_fixed == Decimal("1")
    assert first.model.commission_bps == Decimal("10")
    assert first.model.exchange_fee_bps == Decimal("2")
    assert first.model.slippage_bps == Decimal("5")
    assert first.model.source == "test source"
    assert first.model.effective_date == date(2024, 1, 1)

    second = schedule.resolve(_inst("BINANCE", AssetClass.CRYPTO))
    assert second.model.model_id == "rule_1"
    assert second.model.commission_bps == Decimal("0")

    fallback = schedule.resolve(_inst("OTHER", AssetClass.STOCK))
    assert fallback.is_default is True
    assert fallback.model.model_id == "fallback"
    assert fallback.model.source == "fallback assumption"
    assert fallback.model.effective_date == date(2024, 3, 3)


def test_load_cost_schedule_missing_file(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        load_cost_schedule(tmp_path / "missing.toml")


@pytest.mark.parametrize(
    "content",
    [
        "[[rules]\nbroken",
        """
[[rules]]
venue_code = "B3"
source = "s"
effective_date = "2024-01-01"
commission_bps = "-1"
""",
        """
[[rules]]
venue_code = "B3"
asset_class = "NOT_AN_ASSET"
source = "s"
effective_date = "2024-01-01"
""",
        """
[[rules]]
venue_code = "B3"
source = "s"
effective_date = "not-a-date"
""",
        """
[[rules]]
venue_code = "B3"
asset_class = "STOCK"
source = " "
effective_date = "2024-01-01"
""",
        """
[[rules]]
venue_code = "B3"
asset_class = "STOCK"
effective_date = "2024-01-01"
""",
        """
[[rules]]
venue_code = "B3"
source = "s"
effective_date = "2024-01-01"
typo_key = "1"
""",
        """
[fallback]
source = "s"
effective_date = "2024-01-01"
venue_code = "B3"
""",
        """
[[rules]]
model_id = "r"
source = "s"
effective_date = "2024-01-01"
""",
        """
[[rules]]
venue_code = "B3"
source = "s"
effective_date = "2024-01-01"
commission_fixed = 1.5
exchange_fee_bps = "not-a-number"
""",
    ],
)
def test_load_cost_schedule_rejects_invalid_content(tmp_path: Path, content: str):
    path = tmp_path / "costs.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        load_cost_schedule(path)


def test_load_cost_schedule_accepts_numeric_toml_amounts(tmp_path: Path):
    path = tmp_path / "costs.toml"
    path.write_text(
        """
[fallback]
commission_fixed = 1
commission_bps = 10.5
source = "numeric"
effective_date = "2024-01-01"
""",
        encoding="utf-8",
    )
    schedule = load_cost_schedule(path)
    fallback = schedule.resolve(_inst())
    assert fallback.model.commission_fixed == Decimal("1")
    assert fallback.model.commission_bps == Decimal("10.5")


def test_repository_costs_config_models_have_source_and_effective_date():
    config_path = Path(__file__).resolve().parents[2] / "config" / "costs.toml"
    schedule = load_cost_schedule(config_path)
    models = [rule.model for rule in schedule.rules]
    if schedule.fallback is not None:
        models.append(schedule.fallback)
    assert models, "config/costs.toml must define at least one cost model"
    for model in models:
        assert model.source.strip()
        assert isinstance(model.effective_date, date)

    resolved = schedule.resolve(_inst("CRYPTO", AssetClass.CRYPTO))
    assert resolved.model.source.strip()
