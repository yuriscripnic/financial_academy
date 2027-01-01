# ruff: noqa: UP017, I001, E741, E702, F841, B017  # brief tests verbatim
from datetime import datetime, timezone, date
from decimal import Decimal
import pytest
from marketlab.backtest.broker import BrokerSimulator
from marketlab.backtest.costs import CostModel
from marketlab.domain.errors import DomainError
from marketlab.domain.execution import OrderSide, OrderStatus, OrderType
from marketlab.domain.instruments import AssetClass, Instrument, InstrumentSpec, Venue
from marketlab.domain.market_data import Bar, Timeframe
from marketlab.domain.money import Money
from marketlab.domain.sessions import get_calendar

ZERO = CostModel(model_id="z", source="t", effective_date=date(2024, 1, 1))
def _inst(shortable=False):
    spec = InstrumentSpec(shortable=True, borrow_cost_annual=Decimal("0"), margin_requirement=Decimal("0.5")) if shortable else InstrumentSpec()
    return Instrument(id="B3:X", symbol="X", name="X", asset_class=AssetClass.STOCK, quote_currency="BRL",
                      venue=Venue(code="B3", name="B3", timezone="America/Sao_Paulo", calendar_name="BVMF"), spec=spec)
def _dt(day, h=13): return datetime(2024, 1, day, h, tzinfo=timezone.utc)
def _bar(day, o, h, l, c):
    return Bar(instrument_id="B3:X", timeframe=Timeframe.D1, open_time=_dt(day), open=Decimal(str(o)),
               high=Decimal(str(h)), low=Decimal(str(l)), close=Decimal(str(c)), volume=Decimal("1"))
def _mk(shortable=False):
    return BrokerSimulator(_inst(shortable), ZERO, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))

def test_limit_orders_fill_rules_and_no_same_bar_fill():
    b = _mk()
    o = b.place_limit_order(OrderSide.BUY, Decimal("10"), Decimal("9"), _dt(2, 19))
    assert o.status is OrderStatus.PENDING and b.process_open_orders(_bar(3, 10, 11, 9.5, 10)) == []  # not touched
    b.process_open_orders(_bar(4, 9.8, 10, 9.6, 10))   # low 9.6 > 9 -> no fill
    assert b.open_orders[0].status is OrderStatus.PENDING
    b.process_open_orders(_bar(5, 8.5, 9, 8, 8.5))     # gap below limit -> fills at open 8.5
    assert b.position is not None and b.position.avg_price == Decimal("8.5") and b.open_orders == []
    same = _mk(); o2 = same.place_limit_order(OrderSide.BUY, Decimal("1"), Decimal("9"), _dt(2))
    assert same.process_open_orders(_bar(2, 8, 9, 8, 8.5)) == []  # created_at not < bar open

def test_long_stops_targets_and_both_hit_policy():
    b = _mk()
    b.submit_market_order(OrderSide.BUY, Decimal("10"), Decimal("10"), _dt(2), stop_loss=Decimal("9.5"), take_profit=Decimal("12"))
    assert b.check_stops(_bar(3, 10, 11, 9.8, 10.5)) == []
    b.check_stops(_bar(4, 10, 10.6, 9.2, 9.3))
    assert b.position is None and b.trades[-1].exit_price == Decimal("9.5") and b.trades[-1].exit_reason == "stop_loss"
    t = _mk(); t.submit_market_order(OrderSide.BUY, Decimal("10"), Decimal("10"), _dt(2), stop_loss=Decimal("9.5"), take_profit=Decimal("12"))
    t.check_stops(_bar(3, 10, 13, 9.0, 11))  # both touched -> stop wins
    assert t.trades[-1].exit_price == Decimal("9.5")
    g = _mk(); g.submit_market_order(OrderSide.BUY, Decimal("10"), Decimal("10"), _dt(2), stop_loss=Decimal("9.5"))
    g.check_stops(_bar(3, 9.0, 9.2, 8.8, 8.9))  # gaps through stop -> open
    assert g.trades[-1].exit_price == Decimal("9.0")
    tp = _mk(); tp.submit_market_order(OrderSide.BUY, Decimal("10"), Decimal("10"), _dt(2), take_profit=Decimal("12"))
    tp.check_stops(_bar(3, 10, 12.2, 9.9, 12.1))
    assert tp.trades[-1].exit_price == Decimal("12") and tp.trades[-1].exit_reason == "take_profit"
    gt = _mk(); gt.submit_market_order(OrderSide.BUY, Decimal("10"), Decimal("10"), _dt(2), take_profit=Decimal("12"))
    gt.check_stops(_bar(3, 13, 13.5, 12.5, 13))  # gaps above target -> open
    assert gt.trades[-1].exit_price == Decimal("13")

def test_short_stops_targets_and_cancel():
    s = _mk(shortable=True)
    s.submit_market_order(OrderSide.SELL, Decimal("10"), Decimal("10"), _dt(2), stop_loss=Decimal("10.5"), take_profit=Decimal("9"))
    s.check_stops(_bar(3, 10, 10.7, 8.8, 9.5))  # both -> stop at max(open, stop)=10.5
    assert s.trades[-1].exit_price == Decimal("10.5") and s.trades[-1].exit_reason == "stop_loss"
    t = _mk(shortable=True)
    t.submit_market_order(OrderSide.SELL, Decimal("10"), Decimal("10"), _dt(2), take_profit=Decimal("9"))
    t.check_stops(_bar(3, 9.5, 9.6, 8.8, 9.0))
    assert t.trades[-1].exit_price == Decimal("9")
    c = _mk(); o = c.place_limit_order(OrderSide.BUY, Decimal("1"), Decimal("5"), _dt(2))
    assert c.cancel_order(o.order_id, _dt(3)).status is OrderStatus.CANCELLED
    with pytest.raises(Exception):
        c.cancel_order(o.order_id, _dt(3))


def test_placement_validation_and_open_orders_exclude_rejected_cancelled():
    b = _mk()
    pending = b.place_limit_order(OrderSide.BUY, Decimal("1"), Decimal("5"), _dt(2), reason="entry")
    assert pending.order_type is OrderType.LIMIT and pending.limit_price == Decimal("5")
    assert pending.reason == "entry" and b.open_orders == [pending]
    bad_qty = b.place_limit_order(OrderSide.BUY, Decimal("0"), Decimal("5"), _dt(2))
    assert bad_qty.status is OrderStatus.REJECTED and bad_qty.reason == "invalid_quantity"
    bad_price = b.place_limit_order(OrderSide.BUY, Decimal("1"), Decimal("-5"), _dt(2))
    assert bad_price.status is OrderStatus.REJECTED and bad_price.reason == "invalid_price"
    weekend = b.place_limit_order(
        OrderSide.BUY, Decimal("1"), Decimal("5"), datetime(2024, 1, 6, 13, tzinfo=timezone.utc)
    )
    assert weekend.status is OrderStatus.REJECTED and weekend.reason == "outside_session"
    short = b.place_limit_order(OrderSide.SELL, Decimal("1"), Decimal("5"), _dt(2, 19))
    assert short.status is OrderStatus.REJECTED and short.reason == "not_shortable"
    assert b.open_orders == [pending]
    cancelled = b.cancel_order(pending.order_id, _dt(3))
    assert cancelled.status is OrderStatus.CANCELLED
    assert b.open_orders == []
    assert [o.status for o in b.orders] == [
        OrderStatus.CANCELLED,
        OrderStatus.REJECTED,
        OrderStatus.REJECTED,
        OrderStatus.REJECTED,
        OrderStatus.REJECTED,
    ]
    with pytest.raises(DomainError):
        b.cancel_order("missing-order", _dt(3))


def test_naive_timestamp_raises_domain_error():
    b = _mk()
    with pytest.raises(DomainError):
        b.place_limit_order(OrderSide.BUY, Decimal("1"), Decimal("5"), datetime(2024, 1, 2, 13))
    assert b.orders == []
    o = b.place_limit_order(OrderSide.BUY, Decimal("1"), Decimal("5"), _dt(2))
    with pytest.raises(DomainError):
        b.cancel_order(o.order_id, datetime(2024, 1, 3, 13))
    assert b.open_orders == [o]


def test_limit_fill_time_insufficient_cash_rejects_and_leaves_state():
    b = _mk()
    limit = b.place_limit_order(
        OrderSide.BUY, Decimal("10"), Decimal("9"), _dt(2, 19), reason="entry", client_tag="tag"
    )
    b.submit_market_order(OrderSide.BUY, Decimal("95"), Decimal("10"), _dt(3))
    assert b.cash == Money(Decimal("50"), "BRL")
    touched = b.process_open_orders(_bar(4, 8.5, 9, 8, 8.5))
    assert [o.order_id for o in touched] == [limit.order_id]
    rejected = touched[0]
    assert rejected.status is OrderStatus.REJECTED and rejected.reason == "insufficient_cash"
    assert rejected.created_at == _dt(2, 19) and rejected.client_tag == "tag"
    assert rejected.limit_price == Decimal("9")
    assert b.cash == Money(Decimal("50"), "BRL") and b.position is not None
    assert b.position.quantity == Decimal("95")
    assert len(b.fills) == 1 and b.open_orders == []
    assert b.orders[0] == rejected and len(b.orders) == 2


def test_limit_fill_time_insufficient_position_rejects():
    b = _mk()
    b.submit_market_order(OrderSide.BUY, Decimal("5"), Decimal("10"), _dt(2))
    sell = b.place_limit_order(OrderSide.SELL, Decimal("10"), Decimal("11"), _dt(2, 19))
    assert sell.status is OrderStatus.PENDING
    touched = b.process_open_orders(_bar(3, 10.5, 12, 10, 11))
    assert [o.order_id for o in touched] == [sell.order_id]
    assert touched[0].status is OrderStatus.REJECTED
    assert touched[0].reason == "insufficient_position"
    assert b.position is not None and b.position.quantity == Decimal("5")
    assert b.cash == Money(Decimal("950"), "BRL") and len(b.fills) == 1
    assert b.open_orders == []


def test_sell_limit_fill_when_flat_non_shortable_rejects():
    b = _mk()
    b.submit_market_order(OrderSide.BUY, Decimal("5"), Decimal("10"), _dt(2))
    sell = b.place_limit_order(OrderSide.SELL, Decimal("5"), Decimal("11"), _dt(2, 19))
    b.submit_market_order(OrderSide.SELL, Decimal("5"), Decimal("10"), _dt(3))
    touched = b.process_open_orders(_bar(4, 11, 11.5, 10.5, 11))
    assert [o.order_id for o in touched] == [sell.order_id]
    assert touched[0].status is OrderStatus.REJECTED
    assert touched[0].reason == "not_shortable"
    assert b.position is None and len(b.fills) == 2 and b.open_orders == []


def test_sell_limit_gap_fill_preserves_order_metadata():
    b = _mk()
    b.submit_market_order(OrderSide.BUY, Decimal("10"), Decimal("10"), _dt(2))
    sell = b.place_limit_order(
        OrderSide.SELL, Decimal("10"), Decimal("11"), _dt(2, 19), reason="exit", client_tag="tag"
    )
    touched = b.process_open_orders(_bar(3, 12, 12.5, 11.8, 12.2))
    assert len(touched) == 1
    filled = touched[0]
    assert filled.order_id == sell.order_id and filled.status is OrderStatus.FILLED
    assert filled.filled_quantity == Decimal("10") and filled.avg_fill_price == Decimal("12")
    assert filled.created_at == _dt(2, 19) and filled.limit_price == Decimal("11")
    assert filled.reason == "exit" and filled.client_tag == "tag"
    assert b.position is None and b.open_orders == []
    assert len(b.orders) == 2 and b.orders[1] == filled
    assert len(b.fills) == 2 and b.fills[-1].timestamp == _dt(3)
    assert b.trades[-1].exit_price == Decimal("12") and b.trades[-1].exit_reason == "exit"


def test_limit_boundary_touch_fills_and_near_touch_stays_pending():
    b = _mk()
    buy = b.place_limit_order(OrderSide.BUY, Decimal("1"), Decimal("9"), _dt(2, 19))
    assert b.process_open_orders(_bar(3, 10, 11, Decimal("9.01"), 10)) == []
    assert b.open_orders == [buy]
    touched = b.process_open_orders(_bar(4, 10, 11, 9, 10))
    assert [o.order_id for o in touched] == [buy.order_id]
    assert touched[0].status is OrderStatus.FILLED
    assert touched[0].avg_fill_price == Decimal("9")
    assert b.position is not None and b.position.avg_price == Decimal("9")


def test_limit_fill_applies_slippage_and_costs():
    model = CostModel(
        model_id="m",
        commission_fixed=Decimal("1"),
        slippage_bps=Decimal("5"),
        source="t",
        effective_date=date(2024, 1, 1),
    )
    b = BrokerSimulator(_inst(), model, get_calendar("BVMF"), Money(Decimal("1000"), "BRL"))
    b.place_limit_order(OrderSide.BUY, Decimal("10"), Decimal("9"), _dt(2, 19))
    touched = b.process_open_orders(_bar(3, 8.5, 9, 8, 8.5))
    order = touched[0]
    assert order.status is OrderStatus.FILLED
    assert order.avg_fill_price == Decimal("8.50425")
    assert b.position is not None and b.position.avg_price == Decimal("8.50425")
    assert b.cash == Money(Decimal("913.9575"), "BRL")


def test_stop_order_rejected_outside_session_keeps_position():
    b = _mk()
    b.submit_market_order(
        OrderSide.BUY, Decimal("10"), Decimal("10"), _dt(2), stop_loss=Decimal("9.5")
    )
    touched = b.check_stops(_bar(6, 9.0, 9.2, 8.8, 8.9))  # Saturday, outside BVMF session
    assert len(touched) == 1
    assert touched[0].status is OrderStatus.REJECTED
    assert touched[0].reason == "outside_session" and touched[0].order_type is OrderType.MARKET
    assert b.position is not None and b.position.stop_loss == Decimal("9.5")
    assert b.trades == [] and b.open_orders == []
    assert b.check_stops(_bar(8, 10, 11, 9.8, 10.5)) == []


def test_stops_allowed_on_entry_bar_and_no_duplicate_exit():
    b = _mk()
    entry = b.submit_market_order(
        OrderSide.BUY,
        Decimal("10"),
        Decimal("10"),
        _dt(2),
        stop_loss=Decimal("9.5"),
        take_profit=Decimal("12"),
    )
    touched = b.check_stops(_bar(2, 10, 10.5, 9.0, 9.2))
    assert len(touched) == 1 and touched[0].status is OrderStatus.FILLED
    assert touched[0].reason == "stop_loss"
    assert b.position is None
    assert b.trades[-1].exit_price == Decimal("9.5")
    assert b.trades[-1].exit_reason == "stop_loss"
    assert b.trades[-1].exit_time == entry.created_at == _dt(2)
    assert b.check_stops(_bar(3, 8, 8.5, 7, 8)) == []
    assert len(b.trades) == 1
    early = _mk()
    early.submit_market_order(
        OrderSide.BUY, Decimal("10"), Decimal("10"), _dt(2), stop_loss=Decimal("9.5")
    )
    assert early.check_stops(_bar(1, 10, 10.5, 8, 9)) == []
    assert early.position is not None


def test_short_gap_reference_prices():
    stop = _mk(shortable=True)
    stop.submit_market_order(
        OrderSide.SELL, Decimal("10"), Decimal("10"), _dt(2), stop_loss=Decimal("10.5")
    )
    stop.check_stops(_bar(3, 11, 11.5, 10.8, 11.2))  # gaps above stop -> open 11
    assert stop.trades[-1].exit_price == Decimal("11")
    assert stop.trades[-1].exit_reason == "stop_loss"
    take = _mk(shortable=True)
    take.submit_market_order(
        OrderSide.SELL, Decimal("10"), Decimal("10"), _dt(2), take_profit=Decimal("9")
    )
    take.check_stops(_bar(3, 8.5, 8.8, 8.2, 8.4))  # gaps below target -> open 8.5
    assert take.trades[-1].exit_price == Decimal("8.5")
    assert take.trades[-1].exit_reason == "take_profit"
