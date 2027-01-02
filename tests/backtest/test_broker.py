# ruff: noqa: UP017  # brief tests use timezone.utc verbatim
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from marketlab.backtest.broker import BrokerSimulator
from marketlab.backtest.costs import CostModel, calculate_costs
from marketlab.domain.errors import CurrencyMismatchError, DomainError
from marketlab.domain.execution import (
    EquityPoint,
    Fill,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    SimulatedPosition,
    Trade,
)
from marketlab.domain.instruments import AssetClass, Instrument, InstrumentSpec, Venue
from marketlab.domain.market_data import CorporateAction, CorporateActionType
from marketlab.domain.money import Money
from marketlab.domain.sessions import get_calendar


def _ts(day): return datetime(2024, 1, day, 13, tzinfo=timezone.utc)
def _inst(shortable=False):
    spec = InstrumentSpec(shortable=True, borrow_cost_annual=Decimal("0"), margin_requirement=Decimal("0.5")) if shortable else InstrumentSpec()
    return Instrument(id="B3:X", symbol="X", name="X", asset_class=AssetClass.STOCK, quote_currency="BRL",
                      venue=Venue(code="B3", name="B3", timezone="America/Sao_Paulo", calendar_name="BVMF"), spec=spec)
ZERO = CostModel(model_id="z", source="t", effective_date=date(2024, 1, 1))
FEE1 = CostModel(model_id="f1", commission_fixed=Decimal("1"), source="t", effective_date=date(2024, 1, 1))

def test_buy_then_sell_realizes_pnl_net_of_costs():
    b = BrokerSimulator(_inst(), FEE1, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    assert b.submit_market_order(OrderSide.BUY, Decimal("10"), Decimal("10"), _ts(2), reason="entrada").status is OrderStatus.FILLED
    assert b.cash == Money(Decimal("899"), "BRL")
    b.submit_market_order(OrderSide.SELL, Decimal("10"), Decimal("12"), _ts(3), reason="saida")
    assert b.cash == Money(Decimal("1018"), "BRL") and b.position is None
    t = b.trades[0]
    assert (t.gross_pnl, t.costs, t.pnl) == (Money(Decimal("20"), "BRL"), Money(Decimal("2"), "BRL"), Money(Decimal("18"), "BRL"))
    assert t.entry_reason == "entrada" and t.exit_reason == "saida"

def test_rejections_leave_state_unchanged_and_shorts():
    b = BrokerSimulator(_inst(), ZERO, get_calendar("BVMF"), Money(Decimal("50"), "BRL"))
    o = b.submit_market_order(OrderSide.BUY, Decimal("10"), Decimal("10"), _ts(2))
    assert o.status is OrderStatus.REJECTED and o.reason == "insufficient_cash" and b.cash == Money(Decimal("50"), "BRL")
    assert b.submit_market_order(OrderSide.SELL, Decimal("1"), Decimal("10"), _ts(2)).reason == "not_shortable"
    weekend = BrokerSimulator(_inst(), ZERO, get_calendar("BVMF"), Money(Decimal("100"), "BRL"))
    assert weekend.submit_market_order(OrderSide.BUY, Decimal("1"), Decimal("10"),
        datetime(2024, 1, 6, 13, tzinfo=timezone.utc)).reason == "outside_session"
    s = BrokerSimulator(_inst(shortable=True), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    assert s.submit_market_order(OrderSide.SELL, Decimal("10"), Decimal("10"), _ts(2)).status is OrderStatus.FILLED
    assert s.position.quantity == Decimal("-10") and s.cash == Money(Decimal("1100"), "BRL")
    s.submit_market_order(OrderSide.BUY, Decimal("10"), Decimal("8"), _ts(3))
    assert s.trades[0].pnl == Money(Decimal("20"), "BRL") and s.cash == Money(Decimal("1020"), "BRL")

def test_corporate_actions_and_mark_to_market():
    b = BrokerSimulator(_inst(), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    b.submit_market_order(OrderSide.BUY, Decimal("100"), Decimal("10"), _ts(2))
    b.apply_corporate_action(CorporateAction(id="d1", instrument_id="B3:X", action_type=CorporateActionType.DIVIDEND,
        ex_date=date(2024, 1, 3), value=Decimal("0.5"), currency="BRL", source="t"))
    assert b.cash == Money(Decimal("50"), "BRL")
    b.apply_corporate_action(CorporateAction(id="s1", instrument_id="B3:X", action_type=CorporateActionType.SPLIT,
        ex_date=date(2024, 1, 4), value=Decimal("2"), currency=None, source="t"))
    assert b.position.quantity == Decimal("200") and b.position.avg_price == Decimal("5")
    assert b.mark_to_market(Decimal("6"), _ts(4)).equity == Money(Decimal("1250"), "BRL")
    short = BrokerSimulator(_inst(shortable=True), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    short.submit_market_order(OrderSide.SELL, Decimal("100"), Decimal("10"), _ts(2))
    short.apply_corporate_action(CorporateAction(id="d2", instrument_id="B3:X", action_type=CorporateActionType.DIVIDEND,
        ex_date=date(2024, 1, 3), value=Decimal("0.5"), currency="BRL", source="t"))
    assert short.cash == Money(Decimal("1950"), "BRL")


def test_short_dividend_exceeding_cash_raises_and_leaves_state_unchanged():
    s = BrokerSimulator(_inst(shortable=True), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    s.submit_market_order(OrderSide.SELL, Decimal("100"), Decimal("10"), _ts(2))
    assert s.cash == Money(Decimal("2000"), "BRL")
    assert s.position is not None and s.position.quantity == Decimal("-100")
    dividend = CorporateAction(
        id="d-big",
        instrument_id="B3:X",
        action_type=CorporateActionType.DIVIDEND,
        ex_date=date(2024, 1, 3),
        value=Decimal("30"),
        currency="BRL",
        source="t",
    )
    with pytest.raises(DomainError, match="insufficient_cash_for_dividend"):
        s.apply_corporate_action(dividend)
    assert s.cash == Money(Decimal("2000"), "BRL")
    assert s.position is not None and s.position.quantity == Decimal("-100")
    assert s.trades == []


def test_order_and_fill_records_with_slippage_costs():
    model = CostModel(
        model_id="m",
        commission_fixed=Decimal("1"),
        commission_bps=Decimal("10"),
        exchange_fee_bps=Decimal("2"),
        slippage_bps=Decimal("5"),
        source="t",
        effective_date=date(2024, 1, 1),
    )
    b = BrokerSimulator(_inst(), model, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    order = b.submit_market_order(
        OrderSide.BUY,
        Decimal("10"),
        Decimal("10"),
        _ts(2),
        reason="entry",
        client_tag="strategy-a",
        stop_loss=Decimal("9.5"),
        take_profit=Decimal("12"),
    )
    assert order.status is OrderStatus.FILLED
    assert order.order_type is OrderType.MARKET
    assert order.filled_quantity == Decimal("10")
    assert order.avg_fill_price == Decimal("10.005")
    assert order.reason == "entry" and order.client_tag == "strategy-a"
    assert order.stop_loss == Decimal("9.5") and order.take_profit == Decimal("12")
    assert b.orders == [order]

    fill = b.fills[0]
    assert fill.order_id == order.order_id
    assert fill.side is OrderSide.BUY
    assert fill.price == Decimal("10.005") and fill.quantity == Decimal("10")
    assert fill.timestamp == _ts(2)
    assert fill.costs.commission == Money(Decimal("1.10005"), "BRL")
    assert fill.costs.exchange_fees == Money(Decimal("0.02001"), "BRL")
    assert fill.costs.slippage_cost == Money(Decimal("0.050025"), "BRL")
    assert fill.costs.cash_costs == Money(Decimal("1.12006"), "BRL")
    # Slippage is embedded in the fill price and must not be charged again in cash.
    assert b.cash == Money(Decimal("898.82994"), "BRL")
    assert b.position is not None
    assert b.position.avg_price == Decimal("10.005")
    assert b.position.entry_costs == Money(Decimal("1.12006"), "BRL")
    assert b.trades == []


def test_rejected_orders_are_recorded_and_do_not_change_state():
    b = BrokerSimulator(_inst(), ZERO, get_calendar("BVMF"), Money(Decimal("100"), "BRL"))
    for qty in (Decimal("0"), Decimal("-1"), Decimal("NaN")):
        o = b.submit_market_order(OrderSide.BUY, qty, Decimal("10"), _ts(2))
        assert o.status is OrderStatus.REJECTED and o.reason == "invalid_quantity"
    assert b.submit_market_order(OrderSide.BUY, Decimal("1"), Decimal("0"), _ts(2)).reason == "invalid_price"
    assert b.submit_market_order(OrderSide.BUY, Decimal("1"), Decimal("NaN"), _ts(2)).reason == "invalid_price"
    assert b.cash == Money(Decimal("100"), "BRL")
    assert b.position is None and b.fills == [] and b.trades == []
    assert len(b.orders) == 5
    assert all(o.status is OrderStatus.REJECTED for o in b.orders)
    assert len({o.order_id for o in b.orders}) == 5


def test_initial_cash_currency_must_match_instrument():
    with pytest.raises(CurrencyMismatchError):
        BrokerSimulator(_inst(), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "USD"))


def test_partial_close_attributes_entry_costs_to_trade():
    b = BrokerSimulator(_inst(), FEE1, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    b.submit_market_order(
        OrderSide.BUY,
        Decimal("10"),
        Decimal("10"),
        _ts(2),
        reason="entry",
        stop_loss=Decimal("9"),
        take_profit=Decimal("13"),
    )
    order = b.submit_market_order(OrderSide.SELL, Decimal("4"), Decimal("12"), _ts(3), reason="partial")
    assert order.status is OrderStatus.FILLED
    assert b.cash == Money(Decimal("946"), "BRL")
    pos = b.position
    assert pos is not None
    assert pos.quantity == Decimal("6") and pos.avg_price == Decimal("10")
    assert pos.entry_costs == Money(Decimal("0.6"), "BRL")
    assert pos.entry_time == _ts(2) and pos.entry_reason == "entry"
    assert pos.stop_loss == Decimal("9") and pos.take_profit == Decimal("13")
    trade = b.trades[0]
    assert trade.side is OrderSide.BUY
    assert trade.quantity == Decimal("4")
    assert trade.entry_price == Decimal("10") and trade.exit_price == Decimal("12")
    assert trade.entry_time == _ts(2) and trade.exit_time == _ts(3)
    assert trade.gross_pnl == Money(Decimal("8"), "BRL")
    assert trade.costs == Money(Decimal("1.4"), "BRL")
    assert trade.pnl == Money(Decimal("6.6"), "BRL")
    assert trade.entry_reason == "entry" and trade.exit_reason == "partial"

    b.submit_market_order(OrderSide.SELL, Decimal("6"), Decimal("11"), _ts(4), reason="final")
    assert b.position is None
    second = b.trades[1]
    assert second.costs == Money(Decimal("1.6"), "BRL")
    assert second.pnl == Money(Decimal("4.4"), "BRL")
    assert b.cash == Money(Decimal("1011"), "BRL")


def test_partial_cover_of_short_attributes_entry_costs():
    s = BrokerSimulator(_inst(shortable=True), FEE1, get_calendar("BVMF"), Money(Decimal("2000"), "BRL"))
    s.submit_market_order(OrderSide.SELL, Decimal("10"), Decimal("10"), _ts(2), reason="short")
    assert s.cash == Money(Decimal("2099"), "BRL")
    s.submit_market_order(OrderSide.BUY, Decimal("5"), Decimal("8"), _ts(3), reason="cover")
    assert s.cash == Money(Decimal("2058"), "BRL")
    pos = s.position
    assert pos is not None
    assert pos.quantity == Decimal("-5") and pos.avg_price == Decimal("10")
    assert pos.entry_costs == Money(Decimal("0.5"), "BRL")
    trade = s.trades[0]
    assert trade.side is OrderSide.SELL
    assert trade.entry_price == Decimal("10") and trade.exit_price == Decimal("8")
    assert trade.quantity == Decimal("5")
    assert trade.gross_pnl == Money(Decimal("10"), "BRL")
    assert trade.costs == Money(Decimal("1.5"), "BRL")
    assert trade.pnl == Money(Decimal("8.5"), "BRL")
    assert trade.entry_reason == "short" and trade.exit_reason == "cover"


def test_short_margin_and_position_rejections():
    b = BrokerSimulator(_inst(shortable=True), ZERO, get_calendar("BVMF"), Money(Decimal("100"), "BRL"))
    o = b.submit_market_order(OrderSide.SELL, Decimal("30"), Decimal("10"), _ts(2))
    assert o.status is OrderStatus.REJECTED and o.reason == "insufficient_cash"
    assert b.cash == Money(Decimal("100"), "BRL") and b.position is None and b.fills == []
    # Margin requirement exactly met (20 * 10 * 0.5 = 100) is allowed.
    assert b.submit_market_order(OrderSide.SELL, Decimal("20"), Decimal("10"), _ts(2)).status is OrderStatus.FILLED
    assert b.position is not None and b.position.quantity == Decimal("-20")
    over_cover = b.submit_market_order(OrderSide.BUY, Decimal("21"), Decimal("10"), _ts(3))
    assert over_cover.status is OrderStatus.REJECTED and over_cover.reason == "insufficient_position"
    assert b.position.quantity == Decimal("-20")
    long = BrokerSimulator(_inst(), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    long.submit_market_order(OrderSide.BUY, Decimal("5"), Decimal("10"), _ts(2))
    oversell = long.submit_market_order(OrderSide.SELL, Decimal("6"), Decimal("10"), _ts(3))
    assert oversell.status is OrderStatus.REJECTED and oversell.reason == "insufficient_position"
    assert long.position is not None and long.position.quantity == Decimal("5")


def test_weighted_average_and_entry_costs_on_additions():
    b = BrokerSimulator(_inst(), FEE1, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    b.submit_market_order(
        OrderSide.BUY, Decimal("10"), Decimal("10"), _ts(2), reason="first", stop_loss=Decimal("8")
    )
    b.submit_market_order(
        OrderSide.BUY, Decimal("10"), Decimal("14"), _ts(3), reason="second", stop_loss=Decimal("1")
    )
    pos = b.position
    assert pos is not None
    assert pos.quantity == Decimal("20") and pos.avg_price == Decimal("12")
    assert pos.entry_costs == Money(Decimal("2"), "BRL")
    assert pos.entry_time == _ts(2) and pos.entry_reason == "first"
    assert pos.stop_loss == Decimal("8")
    assert b.cash == Money(Decimal("758"), "BRL")

    s = BrokerSimulator(_inst(shortable=True), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    s.submit_market_order(OrderSide.SELL, Decimal("10"), Decimal("10"), _ts(2), reason="first")
    s.submit_market_order(OrderSide.SELL, Decimal("10"), Decimal("20"), _ts(3), reason="add", stop_loss=Decimal("25"))
    short_pos = s.position
    assert short_pos is not None
    assert short_pos.quantity == Decimal("-20") and short_pos.avg_price == Decimal("15")
    assert short_pos.entry_reason == "first" and short_pos.stop_loss is None
    assert s.cash == Money(Decimal("1300"), "BRL")


def test_split_adjusts_stops_and_keeps_costs_and_cash():
    b = BrokerSimulator(_inst(), FEE1, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    b.submit_market_order(
        OrderSide.BUY, Decimal("10"), Decimal("10"), _ts(2), stop_loss=Decimal("9.5"), take_profit=Decimal("12")
    )
    b.apply_corporate_action(
        CorporateAction(
            id="s1",
            instrument_id="B3:X",
            action_type=CorporateActionType.SPLIT,
            ex_date=date(2024, 1, 4),
            value=Decimal("2"),
            currency=None,
            source="t",
        )
    )
    pos = b.position
    assert pos is not None
    assert pos.quantity == Decimal("20") and pos.avg_price == Decimal("5")
    assert pos.stop_loss == Decimal("4.75") and pos.take_profit == Decimal("6")
    assert pos.entry_costs == Money(Decimal("1"), "BRL")
    assert b.cash == Money(Decimal("899"), "BRL")

    r = BrokerSimulator(_inst(), ZERO, get_calendar("BVMF"), Money(Decimal("2000"), "BRL"))
    r.submit_market_order(OrderSide.BUY, Decimal("100"), Decimal("10"), _ts(2))
    r.apply_corporate_action(
        CorporateAction(
            id="s2",
            instrument_id="B3:X",
            action_type=CorporateActionType.SPLIT,
            ex_date=date(2024, 1, 4),
            value=Decimal("3"),
            currency=None,
            source="t",
        )
    )
    assert r.position is not None
    assert r.position.quantity == Decimal("300")
    assert r.position.avg_price == Decimal("3.33333333")


def test_corporate_action_validation_and_flat_noop():
    b = BrokerSimulator(_inst(), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    dividend = CorporateAction(
        id="d0",
        instrument_id="B3:X",
        action_type=CorporateActionType.DIVIDEND,
        ex_date=date(2024, 1, 3),
        value=Decimal("0.5"),
        currency="BRL",
        source="t",
    )
    b.apply_corporate_action(dividend)
    assert b.cash == Money(Decimal("1000"), "BRL")
    with pytest.raises(DomainError):
        b.apply_corporate_action(dividend.model_copy(update={"instrument_id": "B3:Y"}))
    with pytest.raises(DomainError):
        b.apply_corporate_action(dividend.model_copy(update={"currency": "USD"}))

    b.submit_market_order(OrderSide.BUY, Decimal("10"), Decimal("10"), _ts(2))
    with pytest.raises(DomainError):
        b.apply_corporate_action(dividend.model_copy(update={"instrument_id": "B3:Y"}))
    with pytest.raises(CurrencyMismatchError):
        b.apply_corporate_action(dividend.model_copy(update={"currency": "USD"}))
    assert b.cash == Money(Decimal("900"), "BRL")


def test_mark_to_market_long_short_and_flat():
    b = BrokerSimulator(_inst(), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    flat = b.mark_to_market(Decimal("10"), _ts(2))
    assert flat == EquityPoint(
        timestamp=_ts(2),
        cash=Money(Decimal("1000"), "BRL"),
        position_quantity=Decimal("0"),
        close=Decimal("10"),
        equity=Money(Decimal("1000"), "BRL"),
    )

    b.submit_market_order(OrderSide.BUY, Decimal("10"), Decimal("10"), _ts(2))
    point = b.mark_to_market(Decimal("11"), _ts(3))
    assert point.position_quantity == Decimal("10")
    assert point.cash == Money(Decimal("900"), "BRL")
    assert point.equity == Money(Decimal("1010"), "BRL")
    assert b.cash == Money(Decimal("900"), "BRL")

    s = BrokerSimulator(_inst(shortable=True), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    s.submit_market_order(OrderSide.SELL, Decimal("10"), Decimal("10"), _ts(2))
    short_point = s.mark_to_market(Decimal("8"), _ts(3))
    assert short_point.position_quantity == Decimal("-10")
    assert short_point.cash == Money(Decimal("1100"), "BRL")
    assert short_point.equity == Money(Decimal("1020"), "BRL")


def test_naive_timestamps_are_rejected():
    b = BrokerSimulator(_inst(), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    naive = datetime(2024, 1, 2, 13)
    with pytest.raises(DomainError):
        b.submit_market_order(OrderSide.BUY, Decimal("1"), Decimal("10"), naive)
    with pytest.raises(DomainError):
        b.mark_to_market(Decimal("10"), naive)
    assert b.orders == [] and b.cash == Money(Decimal("1000"), "BRL")

    costs = calculate_costs(Money(Decimal("10"), "BRL"), ZERO)
    with pytest.raises(ValidationError):
        Order(
            order_id="o",
            instrument_id="B3:X",
            side=OrderSide.BUY,
            quantity=Decimal("1"),
            order_type=OrderType.MARKET,
            created_at=naive,
            status=OrderStatus.PENDING,
        )
    with pytest.raises(ValidationError):
        Fill(
            order_id="o",
            instrument_id="B3:X",
            side=OrderSide.BUY,
            quantity=Decimal("1"),
            price=Decimal("10"),
            timestamp=naive,
            costs=costs,
        )
    with pytest.raises(ValidationError):
        SimulatedPosition(
            instrument_id="B3:X",
            quantity=Decimal("1"),
            avg_price=Decimal("10"),
            entry_time=naive,
            entry_costs=Money.zero("BRL"),
        )
    with pytest.raises(ValidationError):
        Trade(
            instrument_id="B3:X",
            side=OrderSide.BUY,
            entry_time=naive,
            exit_time=_ts(2),
            entry_price=Decimal("10"),
            exit_price=Decimal("11"),
            quantity=Decimal("1"),
            gross_pnl=Money(Decimal("1"), "BRL"),
            costs=Money.zero("BRL"),
            pnl=Money(Decimal("1"), "BRL"),
        )
    with pytest.raises(ValidationError):
        EquityPoint(
            timestamp=naive,
            cash=Money.zero("BRL"),
            position_quantity=Decimal("0"),
            close=Decimal("10"),
            equity=Money.zero("BRL"),
        )


def test_domain_model_invariants():
    with pytest.raises(ValidationError):
        SimulatedPosition(
            instrument_id="B3:X",
            quantity=Decimal("0"),
            avg_price=Decimal("10"),
            entry_time=_ts(2),
            entry_costs=Money.zero("BRL"),
        )
    with pytest.raises(ValidationError):
        SimulatedPosition(
            instrument_id="B3:X",
            quantity=Decimal("1"),
            avg_price=Decimal("0"),
            entry_time=_ts(2),
            entry_costs=Money.zero("BRL"),
        )
    with pytest.raises(ValidationError):
        Order(
            order_id="o",
            instrument_id="B3:X",
            side=OrderSide.BUY,
            quantity=Decimal("0"),
            order_type=OrderType.MARKET,
            created_at=_ts(2),
            status=OrderStatus.FILLED,
            filled_quantity=Decimal("0"),
            avg_fill_price=Decimal("10"),
        )
    # Rejected orders may record invalid quantities and stop inputs for audit.
    rejected = Order(
        order_id="o",
        instrument_id="B3:X",
        side=OrderSide.BUY,
        quantity=Decimal("0"),
        order_type=OrderType.MARKET,
        created_at=_ts(2),
        status=OrderStatus.REJECTED,
        reason="invalid_quantity",
    )
    assert rejected.quantity == Decimal("0")


def test_overselling_existing_long_rejects_insufficient_position():
    b = BrokerSimulator(_inst(), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    b.submit_market_order(OrderSide.BUY, Decimal("5"), Decimal("10"), _ts(2))
    o = b.submit_market_order(OrderSide.SELL, Decimal("6"), Decimal("10"), _ts(3))
    assert o.status is OrderStatus.REJECTED and o.reason == "insufficient_position"
    assert b.position is not None and b.position.quantity == Decimal("5")
    assert b.cash == Money(Decimal("950"), "BRL")
    assert b.fills[0].side is OrderSide.BUY and len(b.fills) == 1


def test_enforce_session_false_allows_out_of_session_orders():
    market = BrokerSimulator(_inst(), ZERO, get_calendar("BVMF"), Money(Decimal("100"), "BRL"))
    assert market.submit_market_order(OrderSide.BUY, Decimal("1"), Decimal("10"),
        datetime(2024, 1, 6, 13, tzinfo=timezone.utc)).status is OrderStatus.REJECTED

    paper_like = BrokerSimulator(
        _inst(),
        ZERO,
        get_calendar("BVMF"),
        Money(Decimal("100"), "BRL"),
        enforce_session=False,
    )
    order = paper_like.submit_market_order(
        OrderSide.BUY, Decimal("2"), Decimal("10"),
        datetime(2024, 1, 6, 13, tzinfo=timezone.utc), reason="manual",
    )
    assert order.status is OrderStatus.FILLED
    assert paper_like.position is not None and paper_like.position.quantity == Decimal("2")
    assert paper_like.cash == Money(Decimal("80"), "BRL")
