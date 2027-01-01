# ruff: noqa: E702, I001  # brief tests kept verbatim
from decimal import Decimal

import pytest
from pydantic import ValidationError

from marketlab.backtest.risk import RiskDecision, RiskGuard, size_position
from marketlab.domain.execution import OrderSide
from marketlab.domain.instruments import AssetClass, Instrument, InstrumentSpec, Venue
from marketlab.domain.money import Money
from marketlab.domain.risk import RiskConfig, SizingRule


def _inst(fractional=False, lot=None, shortable=False):
    spec = InstrumentSpec(is_fractional=fractional, lot_size=Decimal(str(lot)) if lot else None)
    return Instrument(id="B3:X", symbol="X", name="X", asset_class=AssetClass.STOCK, quote_currency="BRL",
                      venue=Venue(code="B3", name="B3", timezone="UTC", calendar_name="24/7"), spec=spec)


def _spec_inst(*, fractional=False, lot=None, point_value=None, contract_multiplier=None,
               shortable=False):
    spec = InstrumentSpec(
        is_fractional=fractional,
        lot_size=Decimal(str(lot)) if lot else None,
        point_value=Decimal(str(point_value)) if point_value is not None else None,
        contract_multiplier=(
            Decimal(str(contract_multiplier)) if contract_multiplier is not None else None
        ),
        shortable=shortable,
        borrow_cost_annual=Decimal("0") if shortable else None,
        margin_requirement=Decimal("0.5") if shortable else None,
    )
    return Instrument(id="B3:X", symbol="X", name="X", asset_class=AssetClass.STOCK, quote_currency="BRL",
                      venue=Venue(code="B3", name="B3", timezone="UTC", calendar_name="24/7"), spec=spec)


def test_sizing_rules_and_lot_flooring():
    eq = Money(Decimal("1000"), "BRL")
    assert size_position(RiskConfig(sizing_rule=SizingRule.FIXED_FRACTION, sizing_value=Decimal("0.5")),
                         equity=eq, price=Decimal("10"), instrument=_inst()) == Decimal("50")
    assert size_position(RiskConfig(sizing_rule=SizingRule.FIXED_FRACTION, sizing_value=Decimal("0.5")),
                         equity=eq, price=Decimal("10"), instrument=_inst(lot=100)) == Decimal("0")
    assert size_position(RiskConfig(sizing_rule=SizingRule.FIXED_CASH, sizing_value=Decimal("250")),
                         equity=eq, price=Decimal("10"), instrument=_inst()) == Decimal("25")
    assert size_position(RiskConfig(sizing_rule=SizingRule.RISK_PER_TRADE, sizing_value=Decimal("0.01")),
                         equity=eq, price=Decimal("10"), instrument=_inst(), stop_loss=Decimal("9.5")) == Decimal("20")
    assert size_position(RiskConfig(sizing_rule=SizingRule.RISK_PER_TRADE, sizing_value=Decimal("0.01")),
                         equity=eq, price=Decimal("10"), instrument=_inst()) == Decimal("0")
    assert size_position(RiskConfig(sizing_rule=SizingRule.FIXED_FRACTION, sizing_value=Decimal("1")),
                         equity=eq, price=Decimal("3"), instrument=_inst(fractional=True)) == Decimal("333.33333333")


def test_guard_rejections_and_resize():
    g = RiskGuard(RiskConfig(max_position_weight=Decimal("0.5"), max_drawdown=Decimal("0.2"),
                             max_daily_loss=Decimal("0.05"), allow_short=False))
    eq = Money(Decimal("1000"), "BRL"); peak = Money(Decimal("1000"), "BRL"); day = Money(Decimal("1000"), "BRL")
    kw = dict(equity=eq, price=Decimal("10"), instrument=_inst(), peak_equity=peak, day_start_equity=day)
    assert g.approve_entry(OrderSide.SELL, Decimal("10"), **kw).reason == "short_disabled"
    d = g.approve_entry(OrderSide.BUY, Decimal("100"), **kw)
    assert d.allowed and d.quantity == Decimal("50") and d.reason == "resized_to_limit"
    halt = g.approve_entry(OrderSide.BUY, Decimal("10"), **{**kw, "equity": Money(Decimal("790"), "BRL")})
    assert not halt.allowed and halt.reason == "max_drawdown_halt"
    dayloss = g.approve_entry(OrderSide.BUY, Decimal("10"), **{**kw, "equity": Money(Decimal("940"), "BRL"),
                                                               "day_start_equity": Money(Decimal("1000"), "BRL")})
    assert not dayloss.allowed and dayloss.reason == "max_daily_loss_halt"


def test_sizing_rule_values_are_lowercase():
    assert SizingRule.FIXED_FRACTION.value == "fixed_fraction"
    assert SizingRule.FIXED_CASH.value == "fixed_cash"
    assert SizingRule.RISK_PER_TRADE.value == "risk_per_trade"


def test_risk_config_defaults_and_validation():
    cfg = RiskConfig()
    assert cfg.sizing_rule is SizingRule.FIXED_FRACTION
    assert cfg.sizing_value == Decimal("0.95")
    assert cfg.max_position_weight is None
    assert cfg.max_exposure is None
    assert cfg.max_daily_loss is None
    assert cfg.max_drawdown is None
    assert cfg.allow_short is False
    for bad in (Decimal("0"), Decimal("-0.1"), Decimal("NaN"), Decimal("Infinity")):
        with pytest.raises(ValidationError):
            RiskConfig(sizing_value=bad)
    for field in ("max_position_weight", "max_exposure", "max_daily_loss", "max_drawdown"):
        for bad in (Decimal("0"), Decimal("-0.1"), Decimal("1.01"), Decimal("NaN"),
                    Decimal("Infinity")):
            with pytest.raises(ValidationError):
                RiskConfig(**{field: bad})
        assert getattr(RiskConfig(**{field: Decimal("1")}), field) == Decimal("1")
    with pytest.raises(ValidationError):
        RiskConfig(unknown_field=1)


def test_risk_config_reexported_from_backtest_risk():
    from marketlab.backtest.risk import RiskConfig as BacktestRiskConfig

    assert BacktestRiskConfig is RiskConfig


def test_risk_decision_is_frozen_and_forbids_extra():
    decision = RiskDecision(allowed=True, quantity=Decimal("1"))
    assert decision.reason is None
    with pytest.raises(ValidationError):
        RiskDecision(allowed=True, quantity=Decimal("1"), extra_field=1)


def test_lot_flooring_with_lot_100():
    eq = Money(Decimal("1000"), "BRL")
    # 2500 / 10 = 250 units -> floored to 200 for lot size 100
    assert size_position(RiskConfig(sizing_rule=SizingRule.FIXED_CASH, sizing_value=Decimal("2500")),
                         equity=eq, price=Decimal("10"), instrument=_inst(lot=100)) == Decimal("200")


def test_risk_per_trade_point_value_and_contract_multiplier():
    eq = Money(Decimal("1000"), "BRL")
    cfg = RiskConfig(sizing_rule=SizingRule.RISK_PER_TRADE, sizing_value=Decimal("0.01"))
    # risk 10 / (0.5 * 10) = 2 contracts
    assert size_position(cfg, equity=eq, price=Decimal("10"), instrument=_spec_inst(point_value=10),
                         stop_loss=Decimal("9.5")) == Decimal("2")
    # point_value unset -> contract_multiplier: 10 / (0.5 * 5) = 4
    assert size_position(cfg, equity=eq, price=Decimal("10"),
                         instrument=_spec_inst(contract_multiplier=5),
                         stop_loss=Decimal("9.5")) == Decimal("4")
    # point_value takes precedence over contract_multiplier
    assert size_position(cfg, equity=eq, price=Decimal("10"),
                         instrument=_spec_inst(point_value=10, contract_multiplier=5),
                         stop_loss=Decimal("9.5")) == Decimal("2")
    # stop at entry price -> no size
    assert size_position(cfg, equity=eq, price=Decimal("10"), instrument=_inst(),
                         stop_loss=Decimal("10")) == Decimal("0")


@pytest.mark.parametrize("price", [Decimal("0"), Decimal("-1"), Decimal("NaN"), Decimal("Infinity")])
def test_size_position_rejects_invalid_price(price):
    with pytest.raises(ValueError):
        size_position(RiskConfig(), equity=Money(Decimal("1000"), "BRL"), price=price,
                      instrument=_inst())


def test_size_position_rejects_non_finite_inputs():
    cfg = RiskConfig(sizing_rule=SizingRule.RISK_PER_TRADE, sizing_value=Decimal("0.01"))
    with pytest.raises(ValueError):
        size_position(RiskConfig(), equity=Money(Decimal("NaN"), "BRL"), price=Decimal("10"),
                      instrument=_inst())
    with pytest.raises(ValueError):
        size_position(cfg, equity=Money(Decimal("1000"), "BRL"), price=Decimal("10"),
                      instrument=_inst(), stop_loss=Decimal("NaN"))


def test_guard_resize_limits_and_fractional_rounding():
    eq = Money(Decimal("1000"), "BRL")
    kw = dict(equity=eq, price=Decimal("10"), instrument=_inst(), peak_equity=eq,
              day_start_equity=eq)
    # max_exposure (0.2) is stricter than max_position_weight (0.5)
    g = RiskGuard(RiskConfig(max_position_weight=Decimal("0.5"), max_exposure=Decimal("0.2")))
    assert g.approve_entry(OrderSide.BUY, Decimal("100"), **kw) == RiskDecision(
        allowed=True, quantity=Decimal("20"), reason="resized_to_limit"
    )
    # Within limits -> unchanged
    assert g.approve_entry(OrderSide.BUY, Decimal("10"), **kw) == RiskDecision(
        allowed=True, quantity=Decimal("10"), reason=None
    )
    # Fractional resize: 500 / 3 quantized down to 8 decimal places
    gf = RiskGuard(RiskConfig(max_position_weight=Decimal("0.5")))
    resized = gf.approve_entry(OrderSide.BUY, Decimal("1000"), equity=eq, price=Decimal("3"),
                               instrument=_inst(fractional=True), peak_equity=eq,
                               day_start_equity=eq)
    assert resized == RiskDecision(
        allowed=True, quantity=Decimal("166.66666666"), reason="resized_to_limit"
    )


def test_guard_below_min_size_and_invalid_quantity():
    eq = Money(Decimal("1000"), "BRL")
    g = RiskGuard(RiskConfig(max_position_weight=Decimal("0.5")))
    kw = dict(equity=eq, price=Decimal("10"), instrument=_inst(lot=100), peak_equity=eq,
              day_start_equity=eq)
    # 1000 notional > 500 limit -> resize to 50 units -> below lot of 100
    assert g.approve_entry(OrderSide.BUY, Decimal("100"), **kw) == RiskDecision(
        allowed=False, quantity=Decimal("0"), reason="below_min_size"
    )
    g2 = RiskGuard(RiskConfig())
    kw2 = dict(equity=eq, price=Decimal("10"), instrument=_inst(), peak_equity=eq,
               day_start_equity=eq)
    assert g2.approve_entry(OrderSide.BUY, Decimal("0"), **kw2) == RiskDecision(
        allowed=False, quantity=Decimal("0"), reason="invalid_quantity"
    )
    assert g2.approve_entry(OrderSide.BUY, Decimal("-5"), **kw2) == RiskDecision(
        allowed=False, quantity=Decimal("0"), reason="invalid_quantity"
    )
    with pytest.raises(ValueError):
        g2.approve_entry(OrderSide.BUY, Decimal("NaN"), **kw2)
    with pytest.raises(ValueError):
        g2.approve_entry(OrderSide.BUY, Decimal("10"),
                         equity=Money(Decimal("1000"), "BRL"), price=Decimal("0"),
                         instrument=_inst(), peak_equity=eq, day_start_equity=eq)


def test_guard_short_permissions():
    eq = Money(Decimal("1000"), "BRL")
    kw = dict(equity=eq, price=Decimal("10"), peak_equity=eq, day_start_equity=eq)
    allow = RiskGuard(RiskConfig(allow_short=True))
    # allow_short enabled but instrument is not shortable
    assert allow.approve_entry(OrderSide.SELL, Decimal("10"), instrument=_inst(), **kw) == (
        RiskDecision(allowed=False, quantity=Decimal("0"), reason="not_shortable")
    )
    # allow_short enabled and instrument is shortable
    assert allow.approve_entry(OrderSide.SELL, Decimal("10"),
                               instrument=_spec_inst(shortable=True), **kw) == RiskDecision(
        allowed=True, quantity=Decimal("10"), reason=None
    )
    # short_disabled takes precedence over not_shortable
    disallow = RiskGuard(RiskConfig(allow_short=False))
    assert disallow.approve_entry(OrderSide.SELL, Decimal("10"),
                                  instrument=_spec_inst(shortable=True), **kw) == RiskDecision(
        allowed=False, quantity=Decimal("0"), reason="short_disabled"
    )


def test_guard_drawdown_boundary():
    g = RiskGuard(RiskConfig(max_drawdown=Decimal("0.2")))
    kw = dict(price=Decimal("10"), instrument=_inst(), peak_equity=Money(Decimal("1000"), "BRL"),
              day_start_equity=Money(Decimal("1000"), "BRL"))
    # equity 800 -> drawdown exactly 20% -> halt
    assert g.approve_entry(OrderSide.BUY, Decimal("10"),
                           equity=Money(Decimal("800"), "BRL"), **kw) == RiskDecision(
        allowed=False, quantity=Decimal("0"), reason="max_drawdown_halt"
    )
    # equity 801 -> drawdown below 20% -> allowed
    assert g.approve_entry(OrderSide.BUY, Decimal("10"),
                           equity=Money(Decimal("801"), "BRL"), **kw) == RiskDecision(
        allowed=True, quantity=Decimal("10"), reason=None
    )


def test_guard_daily_loss_boundary():
    g = RiskGuard(RiskConfig(max_daily_loss=Decimal("0.05")))
    kw = dict(price=Decimal("10"), instrument=_inst(), peak_equity=Money(Decimal("1000"), "BRL"),
              day_start_equity=Money(Decimal("1000"), "BRL"))
    # equity 950 <= 1000 * 0.95 -> halt
    assert g.approve_entry(OrderSide.BUY, Decimal("10"),
                           equity=Money(Decimal("950"), "BRL"), **kw) == RiskDecision(
        allowed=False, quantity=Decimal("0"), reason="max_daily_loss_halt"
    )
    # equity 951 > 950 -> allowed
    assert g.approve_entry(OrderSide.BUY, Decimal("10"),
                           equity=Money(Decimal("951"), "BRL"), **kw) == RiskDecision(
        allowed=True, quantity=Decimal("10"), reason=None
    )


def test_guard_check_order_and_zero_equity_bases():
    peak = Money(Decimal("1000"), "BRL")
    # short_disabled wins even when drawdown would also halt
    g = RiskGuard(RiskConfig(max_drawdown=Decimal("0.2"), allow_short=False))
    assert g.approve_entry(OrderSide.SELL, Decimal("10"), equity=Money(Decimal("500"), "BRL"),
                           price=Decimal("10"), instrument=_inst(), peak_equity=peak,
                           day_start_equity=peak).reason == "short_disabled"
    # drawdown checked before daily loss when both trigger
    g2 = RiskGuard(RiskConfig(max_drawdown=Decimal("0.2"), max_daily_loss=Decimal("0.05")))
    assert g2.approve_entry(OrderSide.BUY, Decimal("10"), equity=Money(Decimal("250"), "BRL"),
                            price=Decimal("10"), instrument=_inst(), peak_equity=peak,
                            day_start_equity=peak).reason == "max_drawdown_halt"
    # zero peak skips the drawdown check; positive equity sits above the zero
    # day-start threshold (0 * 0.95 = 0)
    g3 = RiskGuard(RiskConfig(max_drawdown=Decimal("0.2"), max_daily_loss=Decimal("0.05")))
    zero = Money(Decimal("0"), "BRL")
    assert g3.approve_entry(OrderSide.BUY, Decimal("10"), equity=Money(Decimal("100"), "BRL"),
                            price=Decimal("10"), instrument=_inst(), peak_equity=zero,
                            day_start_equity=zero) == RiskDecision(
        allowed=True, quantity=Decimal("10"), reason=None
    )
    # halt checks come before invalid quantity
    g4 = RiskGuard(RiskConfig(max_drawdown=Decimal("0.2")))
    assert g4.approve_entry(OrderSide.BUY, Decimal("0"), equity=Money(Decimal("500"), "BRL"),
                            price=Decimal("10"), instrument=_inst(), peak_equity=peak,
                            day_start_equity=peak).reason == "max_drawdown_halt"


def test_guard_resize_fails_closed_on_zero_or_negative_equity():
    g = RiskGuard(RiskConfig(max_position_weight=Decimal("0.5")))
    for equity in (Decimal("0"), Decimal("-100")):
        d = g.approve_entry(OrderSide.BUY, Decimal("100"), equity=Money(equity, "BRL"),
                            price=Decimal("10"), instrument=_inst(),
                            peak_equity=Money(Decimal("1000"), "BRL"),
                            day_start_equity=Money(Decimal("1000"), "BRL"))
        assert d == RiskDecision(allowed=False, quantity=Decimal("0"), reason="below_min_size")
    # Without a limit configured, a blown account is not resized by this guard
    g_open = RiskGuard(RiskConfig())
    d = g_open.approve_entry(OrderSide.BUY, Decimal("10"), equity=Money(Decimal("0"), "BRL"),
                             price=Decimal("10"), instrument=_inst(),
                             peak_equity=Money(Decimal("1000"), "BRL"),
                             day_start_equity=Money(Decimal("1000"), "BRL"))
    assert d == RiskDecision(allowed=True, quantity=Decimal("10"), reason=None)


def test_guard_daily_loss_halts_with_zero_or_negative_day_start_equity():
    g = RiskGuard(RiskConfig(max_daily_loss=Decimal("0.05")))
    zero = Money(Decimal("0"), "BRL")
    peak = Money(Decimal("1000"), "BRL")
    # day_start 0, equity -1 <= 0 * 0.95 = 0 -> halt
    assert g.approve_entry(OrderSide.BUY, Decimal("10"), equity=Money(Decimal("-1"), "BRL"),
                           price=Decimal("10"), instrument=_inst(), peak_equity=peak,
                           day_start_equity=zero) == RiskDecision(
        allowed=False, quantity=Decimal("0"), reason="max_daily_loss_halt"
    )
    # day_start -100: threshold -95; equity -150 <= -95 -> halt
    neg_day = Money(Decimal("-100"), "BRL")
    assert g.approve_entry(OrderSide.BUY, Decimal("10"), equity=Money(Decimal("-150"), "BRL"),
                           price=Decimal("10"), instrument=_inst(), peak_equity=peak,
                           day_start_equity=neg_day) == RiskDecision(
        allowed=False, quantity=Decimal("0"), reason="max_daily_loss_halt"
    )
    # day_start -100: equity -50 > -95 -> allowed
    assert g.approve_entry(OrderSide.BUY, Decimal("10"), equity=Money(Decimal("-50"), "BRL"),
                           price=Decimal("10"), instrument=_inst(), peak_equity=peak,
                           day_start_equity=neg_day) == RiskDecision(
        allowed=True, quantity=Decimal("10"), reason=None
    )
