"""Tests for SQLAlchemy persistence repositories."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from marketlab.backtest.costs import CostBreakdown
from marketlab.domain.execution import Fill, Order, OrderSide, OrderStatus, OrderType
from marketlab.domain.money import Money
from marketlab.mentor.models import JournalEntry, LearningProfile, ReviewPacket
from marketlab.storage.db import init_db, make_engine, make_session_factory
from marketlab.storage.models import (
    LearningProfileRow,
    MentorChatRow,
    MentorReviewRow,
    PaperAccountRow,
    PaperOrderRow,
    StrategyCursorRow,
)
from marketlab.storage.repositories import (
    ChatRecord,
    MentorRepository,
    MentorReviewRecord,
    PaperAccount,
    PaperRepository,
)

_TS = datetime(2024, 1, 2, 13, tzinfo=UTC)
_TS2 = datetime(2024, 1, 3, 14, 30, tzinfo=UTC)


def _factory(tmp_path: Path):
    engine = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    init_db(engine)
    return make_session_factory(engine)


def _costs(
    commission: str = "1",
    exchange_fees: str = "0.2",
    slippage: str = "0.5",
    total: str = "1.7",
    currency: str = "BRL",
) -> CostBreakdown:
    return CostBreakdown(
        commission=Money(Decimal(commission), currency),
        exchange_fees=Money(Decimal(exchange_fees), currency),
        slippage_cost=Money(Decimal(slippage), currency),
        total=Money(Decimal(total), currency),
    )


def _order(
    order_id: str = "o1",
    *,
    status: OrderStatus = OrderStatus.FILLED,
    side: OrderSide = OrderSide.BUY,
    order_type: OrderType = OrderType.MARKET,
    quantity: str = "10",
    created_at: datetime = _TS,
    filled_quantity: str = "10",
    avg_fill_price: str | None = "10.12345678",
    limit_price: str | None = None,
    reason: str | None = "manual",
    client_tag: str | None = None,
    stop_loss: str | None = None,
    take_profit: str | None = None,
) -> Order:
    return Order(
        order_id=order_id,
        instrument_id="B3:PETR4",
        side=side,
        quantity=Decimal(quantity),
        order_type=order_type,
        created_at=created_at,
        status=status,
        filled_quantity=Decimal(filled_quantity),
        avg_fill_price=None if avg_fill_price is None else Decimal(avg_fill_price),
        limit_price=None if limit_price is None else Decimal(limit_price),
        reason=reason,
        client_tag=client_tag,
        stop_loss=None if stop_loss is None else Decimal(stop_loss),
        take_profit=None if take_profit is None else Decimal(take_profit),
    )


def _fill(
    order_id: str = "o1",
    *,
    quantity: str = "10",
    price: str = "10.12345678",
    timestamp: datetime = _TS,
    costs: CostBreakdown | None = None,
    side: OrderSide = OrderSide.BUY,
) -> Fill:
    return Fill(
        order_id=order_id,
        instrument_id="B3:PETR4",
        side=side,
        quantity=Decimal(quantity),
        price=Decimal(price),
        timestamp=timestamp,
        costs=costs or _costs(),
    )


def _packet(subject: str = "backtest", subject_id: str = "x") -> ReviewPacket:
    return ReviewPacket(
        subject=subject,
        subject_id=subject_id,
        generated_at=_TS,
        facts={},
        observations=[],
        limitations=[],
    )


# --- Brief tests verbatim -------------------------------------------------


def test_paper_roundtrip_preserves_decimals_and_fills(tmp_path):
    f = _factory(tmp_path)
    repo = PaperRepository(f)
    acc = repo.create_account("Conta", "B3:PETR4", "BRL", Money(Decimal("1000.12345678"), "BRL"))
    ts = datetime(2024, 1, 2, 13, tzinfo=UTC)
    order = Order(order_id="o1", instrument_id="B3:PETR4", side=OrderSide.BUY, quantity=Decimal("10"),
                  order_type=OrderType.MARKET, created_at=ts, status=OrderStatus.FILLED, filled_quantity=Decimal("10"),
                  avg_fill_price=Decimal("10.12345678"), reason="manual")
    costs = CostBreakdown(commission=Money(Decimal("1"), "BRL"), exchange_fees=Money(Decimal("0.2"), "BRL"),
                          slippage_cost=Money(Decimal("0.5"), "BRL"), total=Money(Decimal("1.7"), "BRL"))
    fill = Fill(order_id="o1", instrument_id="B3:PETR4", side=OrderSide.BUY, quantity=Decimal("10"),
                price=Decimal("10.12345678"), timestamp=ts, costs=costs)
    repo.add_order(acc.id, order, fill, source="manual")
    assert repo.get_account(acc.id).initial_cash == Money(Decimal("1000.12345678"), "BRL")
    got = repo.list_orders(acc.id)[0]
    assert got.status is OrderStatus.FILLED and got.avg_fill_price == Decimal("10.12345678")
    assert repo.list_fills(acc.id)[0].costs.cash_costs == Money(Decimal("1.2"), "BRL")
    assert repo.get_cursor(acc.id, "sma_cross", "B3:PETR4") is None
    repo.set_cursor(acc.id, "sma_cross", "B3:PETR4", ts)
    assert repo.get_cursor(acc.id, "sma_cross", "B3:PETR4") == ts


def test_mentor_repository_roundtrip(tmp_path):
    repo = MentorRepository(_factory(tmp_path))
    assert repo.get_profile().experience_level == "beginner"
    repo.save_profile(LearningProfile(experience_level="intermediate", goals=["aprender"], self_declared_risk_tolerance="low"))
    assert repo.get_profile().goals == ["aprender"]
    entry = repo.add_journal("strategy", "sma_cross", "escolhi médias curtas")
    assert entry.note == "escolhi médias curtas" and repo.list_journal()[0].id == entry.id
    rid = repo.add_review(packet=_packet(), response_text="ok", context_snapshot="ctx", used_llm=False, warnings=[])
    assert repo.list_reviews()[0].id == rid and repo.list_reviews()[0].used_llm is False
    repo.add_chat(rid, "user", "pergunta")
    assert repo.list_chat()[-1].content == "pergunta"


# --- PaperRepository ------------------------------------------------------


def test_accounts_roundtrip_and_deterministic_order(tmp_path):
    f = _factory(tmp_path)
    repo = PaperRepository(f)
    a1 = repo.create_account("Primeira", "B3:PETR4", "BRL", Money(Decimal("100"), "BRL"))
    a2 = repo.create_account("Segunda", "B3:VALE3", "BRL", Money(Decimal("200"), "BRL"))
    assert isinstance(a1, PaperAccount)
    assert a1.name == "Primeira" and a1.base_currency == "BRL"
    assert a1.initial_cash == Money(Decimal("100"), "BRL")
    assert a1.created_at.tzinfo is not None
    assert a1.created_at.utcoffset() == timedelta(0)
    assert a1.id != a2.id
    with f() as session:
        session.get(PaperAccountRow, a1.id).created_at = _TS2
        session.get(PaperAccountRow, a2.id).created_at = _TS
        session.commit()
    assert [a.id for a in repo.list_accounts()] == [a2.id, a1.id]
    with f() as session:
        session.get(PaperAccountRow, a1.id).created_at = _TS
        session.get(PaperAccountRow, a2.id).created_at = _TS
        session.commit()
    assert [a.id for a in repo.list_accounts()] == sorted([a1.id, a2.id])


def test_get_account_missing_raises_key_error(tmp_path):
    repo = PaperRepository(_factory(tmp_path))
    with pytest.raises(KeyError):
        repo.get_account("missing")


def test_list_orders_preserves_insertion_order_and_fields(tmp_path):
    f = _factory(tmp_path)
    repo = PaperRepository(f)
    acc = repo.create_account("Conta", "B3:PETR4", "BRL", Money(Decimal("1000"), "BRL"))
    other = repo.create_account("Outra", "B3:VALE3", "BRL", Money(Decimal("1000"), "BRL"))
    # Non-monotonic timestamps: insertion order (seq) must win
    o1 = _order("o1", status=OrderStatus.PENDING, order_type=OrderType.LIMIT, quantity="5",
                filled_quantity="0", avg_fill_price=None, limit_price="9.5", reason=None,
                client_tag="tag-1", created_at=_TS2)
    o2 = _order("o2", status=OrderStatus.REJECTED, quantity="7", filled_quantity="0",
                avg_fill_price=None, reason="insufficient_cash", client_tag="tag-2", created_at=_TS)
    o3 = _order("o3", status=OrderStatus.PENDING, side=OrderSide.SELL, order_type=OrderType.LIMIT,
                quantity="3", filled_quantity="0", avg_fill_price=None, limit_price="12",
                stop_loss="8", take_profit="15", reason=None, created_at=_TS)
    repo.add_order(acc.id, o1, None, source="manual")
    repo.add_order(acc.id, o2, None, source="strategy:sma_cross")
    repo.add_order(acc.id, o3, None, source="manual")
    repo.add_order(other.id, _order("ox"), None, source="manual")

    orders = repo.list_orders(acc.id)
    assert [o.order_id for o in orders] == ["o1", "o2", "o3"]
    assert orders[0].status is OrderStatus.PENDING
    assert orders[0].order_type is OrderType.LIMIT
    assert orders[0].limit_price == Decimal("9.5")
    assert orders[0].filled_quantity == Decimal("0")
    assert orders[0].avg_fill_price is None
    assert orders[0].client_tag == "tag-1"
    assert orders[0].created_at == _TS2
    assert orders[0].reason is None
    assert orders[1].status is OrderStatus.REJECTED
    assert orders[1].reason == "insufficient_cash"
    assert orders[1].created_at == _TS
    assert orders[2].side is OrderSide.SELL
    assert orders[2].stop_loss == Decimal("8")
    assert orders[2].take_profit == Decimal("15")
    assert [o.order_id for o in repo.list_orders(other.id)] == ["ox"]
    with f() as session:
        rows = session.scalars(select(PaperOrderRow).order_by(PaperOrderRow.seq)).all()
        assert rows[0].source == "manual"
        assert rows[1].source == "strategy:sma_cross"
        assert rows[1].seq < rows[2].seq
    assert repo.list_orders("missing-account") == []


def test_update_order_pending_to_filled_and_cancel(tmp_path):
    f = _factory(tmp_path)
    repo = PaperRepository(f)
    acc = repo.create_account("Conta", "B3:PETR4", "BRL", Money(Decimal("1000"), "BRL"))
    pending = _order("o1", status=OrderStatus.PENDING, order_type=OrderType.LIMIT, quantity="10",
                     filled_quantity="0", avg_fill_price=None, limit_price="9.5", reason=None,
                     client_tag="c1", created_at=_TS)
    repo.add_order(acc.id, pending, None, source="manual")
    assert repo.list_fills(acc.id) == []

    fill = _fill("o1", price="9.4", timestamp=_TS2)
    filled = _order("o1", status=OrderStatus.FILLED, order_type=OrderType.LIMIT, quantity="10",
                    filled_quantity="10", avg_fill_price="9.4", limit_price="9.5",
                    reason="filled", client_tag="c1", created_at=_TS)
    repo.update_order("o1", filled, fill)
    got = repo.list_orders(acc.id)[0]
    assert got.status is OrderStatus.FILLED
    assert got.filled_quantity == Decimal("10")
    assert got.avg_fill_price == Decimal("9.4")
    assert got.limit_price == Decimal("9.5")
    assert got.reason == "filled"
    assert got.client_tag == "c1"
    assert got.created_at == _TS
    fills = repo.list_fills(acc.id)
    assert len(fills) == 1
    assert fills[0].price == Decimal("9.4")
    assert fills[0].timestamp == _TS2
    assert fills[0].quantity == Decimal("10")

    pending2 = _order("o2", status=OrderStatus.PENDING, order_type=OrderType.LIMIT, quantity="4",
                      filled_quantity="0", avg_fill_price=None, limit_price="8", reason=None,
                      created_at=_TS)
    repo.add_order(acc.id, pending2, None, source="manual")
    cancelled = pending2.model_copy(update={"status": OrderStatus.CANCELLED, "reason": "cancelled"})
    repo.update_order("o2", cancelled)
    got2 = repo.list_orders(acc.id)[1]
    assert got2.status is OrderStatus.CANCELLED
    assert got2.reason == "cancelled"
    assert got2.limit_price == Decimal("8")
    assert len(repo.list_fills(acc.id)) == 1

    # Updating without a fill leaves existing fill columns intact
    repo.update_order("o1", filled.model_copy(update={"reason": "adjusted"}))
    assert len(repo.list_fills(acc.id)) == 1
    assert repo.list_fills(acc.id)[0].price == Decimal("9.4")
    assert repo.list_orders(acc.id)[0].reason == "adjusted"


def test_update_order_errors(tmp_path):
    f = _factory(tmp_path)
    repo = PaperRepository(f)
    acc = repo.create_account("Conta", "B3:PETR4", "BRL", Money(Decimal("1000"), "BRL"))
    order = _order("o1", status=OrderStatus.PENDING, filled_quantity="0", avg_fill_price=None)
    repo.add_order(acc.id, order, None, source="manual")
    with pytest.raises(KeyError):
        repo.update_order("missing", order)
    with pytest.raises(ValueError):
        repo.update_order("o1", order, _fill("other"))
    with pytest.raises(ValueError):
        repo.update_order("o1", order.model_copy(update={"order_id": "other"}))


def test_add_order_validation_and_source(tmp_path):
    f = _factory(tmp_path)
    repo = PaperRepository(f)
    acc = repo.create_account("Conta", "B3:PETR4", "BRL", Money(Decimal("1000"), "BRL"))
    order = _order("o1")
    with pytest.raises(KeyError):
        repo.add_order("missing", order, _fill("o1"), source="manual")
    with pytest.raises(ValueError):
        repo.add_order(acc.id, order, _fill("other"), source="manual")
    repo.add_order(acc.id, order, _fill("o1"), source="strategy:sma_cross")
    with f() as session:
        row = session.scalars(select(PaperOrderRow)).one()
        assert row.source == "strategy:sma_cross"
        assert row.account_id == acc.id
        assert row.side == "buy"
        assert row.order_type == "market"
        assert row.status == "filled"
        assert row.fill_price == Decimal("10.12345678")
        assert row.commission == Decimal("1")
        assert row.exchange_fees == Decimal("0.2")
        assert row.slippage_cost == Decimal("0.5")
        assert row.costs_total == Decimal("1.7")


def test_list_fills_currency_costs_and_fallback_quantity(tmp_path):
    f = _factory(tmp_path)
    repo = PaperRepository(f)
    acc = repo.create_account("USD Conta", "NASDAQ:AAPL", "USD", Money(Decimal("5000"), "USD"))
    costs = _costs("0.12345678", "0.00000001", "0.5", "0.62345679", currency="USD")
    order = _order("o1", quantity="2.5", filled_quantity="2.5", avg_fill_price="100.12345678")
    fill = _fill("o1", quantity="2.5", price="100.12345678", costs=costs)
    repo.add_order(acc.id, order, fill, source="manual")
    got = repo.list_fills(acc.id)[0]
    assert got.costs.commission == Money(Decimal("0.12345678"), "USD")
    assert got.costs.exchange_fees == Money(Decimal("0.00000001"), "USD")
    assert got.costs.slippage_cost == Money(Decimal("0.5"), "USD")
    assert got.costs.total == Money(Decimal("0.62345679"), "USD")
    assert got.costs.cash_costs == Money(Decimal("0.12345679"), "USD")
    assert got.quantity == Decimal("2.5")

    # Fill present with stored filled_quantity == 0 -> fallback to order quantity
    pending = _order("o2", status=OrderStatus.PENDING, quantity="7", filled_quantity="0",
                     avg_fill_price=None)
    repo.add_order(acc.id, pending, _fill("o2", quantity="7", price="5"), source="manual")
    fills = repo.list_fills(acc.id)
    assert [fl.order_id for fl in fills] == ["o1", "o2"]
    assert fills[1].quantity == Decimal("7")
    assert fills[1].costs.commission == Money(Decimal("1"), "USD")
    # list_orders reconstructs filled row from fill columns
    orders = repo.list_orders(acc.id)
    assert orders[1].status is OrderStatus.FILLED
    assert orders[1].filled_quantity == Decimal("7")
    assert orders[1].avg_fill_price == Decimal("5")
    assert repo.list_fills("missing") == []


def test_sqlite_naive_datetimes_returned_aware_utc(tmp_path):
    f = _factory(tmp_path)
    repo = PaperRepository(f)
    acc = repo.create_account("Conta", "B3:PETR4", "BRL", Money(Decimal("1000"), "BRL"))
    assert acc.created_at.tzinfo is not None
    assert acc.created_at.utcoffset() == timedelta(0)
    repo.add_order(acc.id, _order("o1"), _fill("o1"), source="manual")
    got_order = repo.list_orders(acc.id)[0]
    got_fill = repo.list_fills(acc.id)[0]
    got_account = repo.get_account(acc.id)
    for dt in (got_order.created_at, got_fill.timestamp, got_account.created_at):
        assert dt.tzinfo is not None
        assert dt.utcoffset() == timedelta(0)
    assert got_order.created_at == _TS
    assert got_fill.timestamp == _TS


def test_cursor_isolation_and_upsert(tmp_path):
    f = _factory(tmp_path)
    repo = PaperRepository(f)
    a1 = repo.create_account("A1", "B3:PETR4", "BRL", Money(Decimal("100"), "BRL"))
    a2 = repo.create_account("A2", "B3:VALE3", "BRL", Money(Decimal("100"), "BRL"))
    assert repo.get_cursor(a1.id, "sma", "B3:PETR4") is None
    repo.set_cursor(a1.id, "sma", "B3:PETR4", _TS)
    repo.set_cursor(a2.id, "sma", "B3:PETR4", _TS2)
    repo.set_cursor(a1.id, "rsi", "B3:PETR4", _TS2)
    repo.set_cursor(a1.id, "sma", "B3:VALE3", _TS2)
    assert repo.get_cursor(a1.id, "sma", "B3:PETR4") == _TS
    assert repo.get_cursor(a2.id, "sma", "B3:PETR4") == _TS2
    assert repo.get_cursor(a1.id, "rsi", "B3:PETR4") == _TS2
    assert repo.get_cursor(a1.id, "sma", "B3:VALE3") == _TS2
    assert repo.get_cursor(a1.id, "rsi", "B3:VALE3") is None
    for cursor_dt in (
        repo.get_cursor(a1.id, "sma", "B3:PETR4"),
        repo.get_cursor(a2.id, "sma", "B3:PETR4"),
    ):
        assert cursor_dt is not None
        assert cursor_dt.tzinfo is not None
        assert cursor_dt.utcoffset() == timedelta(0)
    # Upsert existing composite key
    newer = _TS2 + timedelta(hours=1)
    repo.set_cursor(a1.id, "sma", "B3:PETR4", newer)
    assert repo.get_cursor(a1.id, "sma", "B3:PETR4") == newer
    with f() as session:
        rows = session.scalars(select(StrategyCursorRow)).all()
        assert len(rows) == 4
    # Non-UTC aware input normalizes to UTC
    offset_ts = datetime(2024, 1, 2, 10, tzinfo=timezone(timedelta(hours=-3)))
    repo.set_cursor(a1.id, "tz", "B3:PETR4", offset_ts)
    assert repo.get_cursor(a1.id, "tz", "B3:PETR4") == datetime(
        2024, 1, 2, 13, tzinfo=UTC
    )
    # Naive datetime rejected
    with pytest.raises(ValueError):
        repo.set_cursor(a1.id, "naive", "B3:PETR4", datetime(2024, 1, 2, 13))


# --- MentorRepository -----------------------------------------------------


def test_profile_default_and_save(tmp_path):
    f = _factory(tmp_path)
    repo = MentorRepository(f)
    default = repo.get_profile()
    assert default == LearningProfile()
    assert default.experience_level == "beginner"
    assert default.self_declared_risk_tolerance == "medium"
    assert default.goals == []
    assert default.topics_studied == []
    profile = LearningProfile(
        experience_level="advanced",
        goals=["aprender risco", "backtest"],
        self_declared_risk_tolerance="high",
        topics_studied=["rsi", "atr"],
    )
    repo.save_profile(profile)
    assert repo.get_profile() == profile
    updated = profile.model_copy(update={"goals": ["novo"]})
    repo.save_profile(updated)
    assert repo.get_profile() == updated
    with f() as session:
        rows = session.scalars(select(LearningProfileRow)).all()
        assert len(rows) == 1
        assert rows[0].id == "default"
        assert json.loads(rows[0].goals) == ["novo"]


def test_journal_ordering_and_validation(tmp_path):
    f = _factory(tmp_path)
    repo = MentorRepository(f)
    assert repo.list_journal() == []
    e1 = repo.add_journal("strategy", "sma_cross", "primeira")
    e2 = repo.add_journal("backtest", "bt1", "segunda")
    e3 = repo.add_journal("strategy", "rsi_reversion", "terceira")
    assert all(isinstance(e, JournalEntry) for e in (e1, e2, e3))
    assert e1.created_at.tzinfo is not None
    assert e1.created_at.utcoffset() == timedelta(0)
    assert e1.subject_type == "strategy" and e1.subject_id == "sma_cross"
    assert e1.note == "primeira"
    assert len({e.id for e in (e1, e2, e3)}) == 3
    listed = repo.list_journal()
    assert [e.id for e in listed] == [e3.id, e2.id, e1.id]
    assert [e.id for e in repo.list_journal(limit=2)] == [e3.id, e2.id]
    assert repo.list_journal(limit=1)[0].id == e3.id


def test_journal_entry_model_validation():
    entry = JournalEntry(
        id="j1",
        created_at=datetime(2024, 1, 2, 10, tzinfo=timezone(timedelta(hours=-3))),
        subject_type="strategy",
        subject_id="s",
        note="n",
    )
    assert entry.created_at == datetime(2024, 1, 2, 13, tzinfo=UTC)
    with pytest.raises(ValueError):
        JournalEntry(
            id="j1",
            created_at=datetime(2024, 1, 2, 10),
            subject_type="strategy",
            subject_id="s",
            note="n",
        )
    with pytest.raises(ValueError):
        JournalEntry(
            id="j1",
            created_at=_TS,
            subject_type="strategy",
            subject_id="s",
            note="n",
            extra_field="x",  # type: ignore[call-arg]
        )


def test_models_are_frozen_and_learning_profile_defaults():
    profile = LearningProfile()
    assert profile.experience_level == "beginner"
    assert profile.goals == [] and profile.topics_studied == []
    assert profile.self_declared_risk_tolerance == "medium"
    with pytest.raises(ValueError):
        profile.experience_level = "expert"  # type: ignore[misc]
    with pytest.raises(ValueError):
        LearningProfile(experience_level="expert")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        LearningProfile(self_declared_risk_tolerance="extreme")  # type: ignore[arg-type]
    p1 = LearningProfile()
    p2 = LearningProfile()
    assert p1.goals is not p2.goals


def test_review_roundtrip_warnings_and_ordering(tmp_path):
    f = _factory(tmp_path)
    repo = MentorRepository(f)
    assert repo.list_reviews() == []
    packet = _packet("backtest", "bt-1")
    rid1 = repo.add_review(
        packet=packet,
        response_text="resposta 1",
        context_snapshot="ctx 1",
        used_llm=False,
        warnings=["aviso 1", "aviso 2"],
    )
    rid2 = repo.add_review(
        packet=_packet("strategy", "sma_cross"),
        response_text="resposta 2",
        context_snapshot="ctx 2",
        used_llm=True,
        warnings=[],
    )
    assert isinstance(rid1, str) and rid1 != rid2
    reviews = repo.list_reviews()
    assert [r.id for r in reviews] == [rid2, rid1]
    assert isinstance(reviews[0], MentorReviewRecord)
    assert reviews[0].subject == "strategy" and reviews[0].subject_id == "sma_cross"
    assert reviews[0].response_text == "resposta 2"
    assert reviews[0].used_llm is True
    assert reviews[0].warnings == []
    assert reviews[0].created_at.tzinfo is not None
    assert reviews[0].created_at.utcoffset() == timedelta(0)
    assert reviews[1].subject == "backtest" and reviews[1].subject_id == "bt-1"
    assert reviews[1].used_llm is False
    assert reviews[1].warnings == ["aviso 1", "aviso 2"]
    assert len(repo.list_reviews(limit=1)) == 1
    assert repo.list_reviews(limit=1)[0].id == rid2
    with f() as session:
        row = session.get(MentorReviewRow, rid1)
        assert row is not None
        assert json.loads(row.packet_json)["subject"] == "backtest"
        assert row.packet_json == packet.model_dump_json()
        assert row.context_snapshot == "ctx 1"
        assert json.loads(row.warnings_json) == ["aviso 1", "aviso 2"]
        assert row.used_llm is False


def test_chat_ordering_and_links(tmp_path):
    f = _factory(tmp_path)
    repo = MentorRepository(f)
    assert repo.list_chat() == []
    rid = repo.add_review(
        packet=_packet("backtest", "c1"),
        response_text="r",
        context_snapshot="ctx",
        used_llm=False,
        warnings=[],
    )
    repo.add_chat(rid, "user", "pergunta 1")
    repo.add_chat(rid, "assistant", "resposta 1")
    repo.add_chat(None, "user", "pergunta 2")
    chat = repo.list_chat()
    assert [c.content for c in chat] == ["pergunta 1", "resposta 1", "pergunta 2"]
    assert all(isinstance(c, ChatRecord) for c in chat)
    assert chat[-1].content == "pergunta 2"
    assert chat[0].role == "user" and chat[1].role == "assistant"
    assert all(c.created_at.tzinfo is not None for c in chat)
    assert all(c.created_at.utcoffset() == timedelta(0) for c in chat)
    assert [c.content for c in repo.list_chat(limit=2)] == ["resposta 1", "pergunta 2"]
    with f() as session:
        rows = session.scalars(select(MentorChatRow)).all()
        by_content = {row.content: row for row in rows}
        assert len(rows) == 3
        assert by_content["pergunta 1"].review_id == rid
        assert by_content["resposta 1"].review_id == rid
        assert by_content["pergunta 1"].role == "user"
        assert by_content["resposta 1"].role == "assistant"
        assert by_content["pergunta 2"].review_id is None


def test_mentor_sqlite_naive_datetime_is_utc(tmp_path):
    f = _factory(tmp_path)
    repo = MentorRepository(f)
    entry = repo.add_journal("strategy", "s", "n")
    assert entry.created_at.tzinfo is not None
    assert entry.created_at.utcoffset() == timedelta(0)
    repo.add_review(_packet(), "ok", "ctx", False, [])
    review = repo.list_reviews()[0]
    assert review.created_at.tzinfo is not None
    assert review.created_at.utcoffset() == timedelta(0)


def test_add_chat_unknown_review_id_rejected(tmp_path):
    f = _factory(tmp_path)
    repo = MentorRepository(f)
    with pytest.raises(KeyError):
        repo.add_chat("nonexistent", "user", "oi")
    assert repo.list_chat() == []


def test_sqlite_foreign_keys_enabled(tmp_path):
    f = _factory(tmp_path)
    with f() as session:
        session.add(
            MentorChatRow(
                id="orphan",
                review_id="missing-review",
                created_at=_TS,
                role="user",
                content="oi",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_sqlite_decimal_precision_exact_roundtrip(tmp_path):
    f = _factory(tmp_path)
    repo = PaperRepository(f)
    high_cash = Money(Decimal("9999999999.99999999"), "BRL")
    acc = repo.create_account("Conta", "B3:PETR4", "BRL", high_cash)
    assert acc.initial_cash == high_cash
    re_read = repo.get_account(acc.id)
    assert re_read.initial_cash == acc.initial_cash
    assert re_read.initial_cash.amount == Decimal("9999999999.99999999")

    big = "1234567890.12345678"
    costs = _costs(big, "0.00000001", "0.5", "1234567891.12345679")
    order = _order("o1", quantity=big, filled_quantity=big, avg_fill_price=big)
    fill = _fill("o1", quantity=big, price=big, costs=costs)
    repo.add_order(acc.id, order, fill, source="manual")
    got_order = repo.list_orders(acc.id)[0]
    assert got_order.quantity == Decimal(big)
    assert got_order.filled_quantity == Decimal(big)
    assert got_order.avg_fill_price == Decimal(big)
    got_fill = repo.list_fills(acc.id)[0]
    assert got_fill.quantity == Decimal(big)
    assert got_fill.price == Decimal(big)
    assert got_fill.costs.commission.amount == Decimal(big)
    assert got_fill.costs.exchange_fees.amount == Decimal("0.00000001")
    assert got_fill.costs.slippage_cost.amount == Decimal("0.5")
    assert got_fill.costs.total.amount == Decimal("1234567891.12345679")

