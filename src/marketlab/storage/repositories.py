"""Transactional repositories over the SQLAlchemy models.

Repositories own the session lifecycle (one short-lived session per call) and
translate between ORM rows and domain/DTO models. Money, quantity and price
values are read back through ``Decimal(str(value))``; every datetime returned
from storage is timezone-aware UTC (SQLite returns naive wall-clock values,
which are interpreted as UTC because writers always persist UTC).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from marketlab.domain.execution import CostBreakdown, Fill, Order, OrderSide, OrderStatus, OrderType
from marketlab.domain.money import Money
from marketlab.mentor.models import JournalEntry, LearningProfile, ReviewPacket
from marketlab.storage.models import (
    JournalEntryRow,
    LearningProfileRow,
    MentorChatRow,
    MentorReviewRow,
    PaperAccountRow,
    PaperOrderRow,
    StrategyCursorRow,
)

_DEFAULT_PROFILE_ID = "default"


class PaperAccount(BaseModel):
    """Stored paper-trading account."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    name: str
    instrument_id: str
    base_currency: str
    initial_cash: Money
    created_at: datetime


class MentorReviewRecord(BaseModel):
    """Stored mentor review metadata (the packet itself stays in the database)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    created_at: datetime
    subject: str
    subject_id: str
    response_text: str
    used_llm: bool
    warnings: list[str]


class ChatRecord(BaseModel):
    """Stored mentor chat message."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    created_at: datetime
    role: str
    content: str


def _new_id() -> str:
    return str(uuid4())


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


def _to_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _require_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(UTC)


def _money(value: Decimal | None, currency: str) -> Money:
    return Money(_dec(value) if value is not None else Decimal("0"), currency)


def _apply_order_fields(row: PaperOrderRow, order: Order) -> None:
    row.status = order.status.value
    row.filled_quantity = order.filled_quantity
    row.avg_fill_price = order.avg_fill_price
    row.reason = order.reason
    row.limit_price = order.limit_price
    row.client_tag = order.client_tag
    row.stop_loss = order.stop_loss
    row.take_profit = order.take_profit


def _apply_fill_fields(row: PaperOrderRow, fill: Fill) -> None:
    row.fill_price = fill.price
    row.fill_timestamp = _require_aware_utc(fill.timestamp)
    row.commission = fill.costs.commission.amount
    row.exchange_fees = fill.costs.exchange_fees.amount
    row.slippage_cost = fill.costs.slippage_cost.amount
    row.costs_total = fill.costs.total.amount


def _order_from_row(row: PaperOrderRow) -> Order:
    quantity = _dec(row.quantity)
    fill_price = _dec(row.fill_price) if row.fill_price is not None else None
    if fill_price is not None and row.fill_timestamp is not None:
        status = OrderStatus.FILLED
        filled_quantity = quantity
        avg_fill_price: Decimal | None = fill_price
    else:
        status = OrderStatus(row.status)
        filled_quantity = _dec(row.filled_quantity)
        avg_fill_price = _dec(row.avg_fill_price) if row.avg_fill_price is not None else None
    created_at = _to_utc(row.created_at)
    assert created_at is not None
    return Order(
        order_id=row.order_id,
        instrument_id=row.instrument_id,
        side=OrderSide(row.side),
        quantity=quantity,
        order_type=OrderType(row.order_type),
        created_at=created_at,
        status=status,
        limit_price=_dec(row.limit_price) if row.limit_price is not None else None,
        filled_quantity=filled_quantity,
        avg_fill_price=avg_fill_price,
        reason=row.reason,
        client_tag=row.client_tag,
        stop_loss=_dec(row.stop_loss) if row.stop_loss is not None else None,
        take_profit=_dec(row.take_profit) if row.take_profit is not None else None,
    )


def _fill_from_row(row: PaperOrderRow, currency: str) -> Fill:
    assert row.fill_price is not None
    timestamp = _to_utc(row.fill_timestamp)
    assert timestamp is not None
    stored_filled = _dec(row.filled_quantity)
    quantity = stored_filled if stored_filled != 0 else _dec(row.quantity)
    costs = CostBreakdown(
        commission=_money(row.commission, currency),
        exchange_fees=_money(row.exchange_fees, currency),
        slippage_cost=_money(row.slippage_cost, currency),
        total=_money(row.costs_total, currency),
    )
    return Fill(
        order_id=row.order_id,
        instrument_id=row.instrument_id,
        side=OrderSide(row.side),
        quantity=quantity,
        price=_dec(row.fill_price),
        timestamp=timestamp,
        costs=costs,
    )


class PaperRepository:
    """Persistence for paper accounts, orders, fills and strategy cursors."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create_account(
        self,
        name: str,
        instrument_id: str,
        base_currency: str,
        initial_cash: Money,
    ) -> PaperAccount:
        if initial_cash.currency != base_currency:
            raise ValueError(
                f"initial_cash currency {initial_cash.currency!r} does not match "
                f"base_currency {base_currency!r}"
            )
        now = datetime.now(UTC)
        account = PaperAccount(
            id=_new_id(),
            name=name,
            instrument_id=instrument_id,
            base_currency=base_currency,
            initial_cash=Money(initial_cash.amount, base_currency),
            created_at=now,
        )
        with self._session_factory() as session:
            session.add(
                PaperAccountRow(
                    id=account.id,
                    name=account.name,
                    instrument_id=account.instrument_id,
                    base_currency=account.base_currency,
                    initial_cash=account.initial_cash.amount,
                    created_at=now,
                )
            )
            session.commit()
        return account

    def get_account(self, account_id: str) -> PaperAccount:
        with self._session_factory() as session:
            row = session.get(PaperAccountRow, account_id)
            if row is None:
                raise KeyError(account_id)
            return self._account_from_row(row)

    def list_accounts(self) -> list[PaperAccount]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(PaperAccountRow).order_by(
                    PaperAccountRow.created_at, PaperAccountRow.id
                )
            ).all()
            return [self._account_from_row(row) for row in rows]

    @staticmethod
    def _account_from_row(row: PaperAccountRow) -> PaperAccount:
        created_at = _to_utc(row.created_at)
        assert created_at is not None
        return PaperAccount(
            id=row.id,
            name=row.name,
            instrument_id=row.instrument_id,
            base_currency=row.base_currency,
            initial_cash=Money(_dec(row.initial_cash), row.base_currency),
            created_at=created_at,
        )

    def add_order(
        self,
        account_id: str,
        order: Order,
        fill: Fill | None,
        *,
        source: str,
    ) -> None:
        """Persist a new order and, when present, its fill columns.

        ``source`` is ``"manual"`` or ``"strategy:<name>"``. Raises
        ``KeyError`` when the account does not exist and ``ValueError`` when a
        fill belongs to a different order.
        """
        created_at = _require_aware_utc(order.created_at)
        with self._session_factory() as session:
            if session.get(PaperAccountRow, account_id) is None:
                raise KeyError(account_id)
            if fill is not None and fill.order_id != order.order_id:
                raise ValueError(
                    f"fill order_id {fill.order_id!r} does not match order {order.order_id!r}"
                )
            row = PaperOrderRow(
                order_id=order.order_id,
                account_id=account_id,
                instrument_id=order.instrument_id,
                side=order.side.value,
                order_type=order.order_type.value,
                quantity=order.quantity,
                created_at=created_at,
                source=source,
            )
            _apply_order_fields(row, order)
            if fill is not None:
                _apply_fill_fields(row, fill)
            session.add(row)
            session.commit()

    def update_order(
        self,
        order_id: str,
        order: Order,
        fill: Fill | None = None,
    ) -> None:
        """Update mutable order fields and optionally attach fill columns.

        Fill columns are written only when ``fill`` is supplied; otherwise any
        previously stored fill data is preserved (so pending -> filled and
        pending -> cancelled transitions both work without erasing execution
        records). Raises ``KeyError`` for an unknown ``order_id`` and
        ``ValueError`` when ``order``/``fill`` reference another order.
        """
        with self._session_factory() as session:
            row = session.scalars(
                select(PaperOrderRow).where(PaperOrderRow.order_id == order_id)
            ).one_or_none()
            if row is None:
                raise KeyError(order_id)
            if order.order_id != order_id:
                raise ValueError(f"order_id {order.order_id!r} does not match {order_id!r}")
            if fill is not None and fill.order_id != order_id:
                raise ValueError(
                    f"fill order_id {fill.order_id!r} does not match order {order_id!r}"
                )
            _apply_order_fields(row, order)
            # Fill columns are only rewritten when a fill is supplied, so
            # later status/reason updates never erase execution data.
            if fill is not None:
                _apply_fill_fields(row, fill)
            session.commit()


    def list_orders(self, account_id: str) -> list[Order]:
        """Return orders in insertion order.

        A row with fill columns set is reconstructed as ``FILLED`` with
        ``filled_quantity=quantity`` and ``avg_fill_price=fill_price``.
        """
        with self._session_factory() as session:
            rows = session.scalars(
                select(PaperOrderRow)
                .where(PaperOrderRow.account_id == account_id)
                .order_by(PaperOrderRow.seq)
            ).all()
            return [_order_from_row(row) for row in rows]

    def list_fills(self, account_id: str) -> list[Fill]:
        """Return fills in insertion order, with costs in the account currency."""
        with self._session_factory() as session:
            rows = session.scalars(
                select(PaperOrderRow)
                .where(
                    PaperOrderRow.account_id == account_id,
                    PaperOrderRow.fill_price.is_not(None),
                    PaperOrderRow.fill_timestamp.is_not(None),
                )
                .order_by(PaperOrderRow.seq)
            ).all()
            if not rows:
                return []
            account = session.get(PaperAccountRow, account_id)
            if account is None:
                return []
            return [_fill_from_row(row, account.base_currency) for row in rows]

    def get_cursor(
        self,
        account_id: str,
        strategy_name: str,
        instrument_id: str,
    ) -> datetime | None:
        key = (account_id, strategy_name, instrument_id)
        with self._session_factory() as session:
            row = session.get(StrategyCursorRow, key)
            if row is None:
                return None
            return _to_utc(row.last_bar_open_time)

    def set_cursor(
        self,
        account_id: str,
        strategy_name: str,
        instrument_id: str,
        last_bar_open_time: datetime,
    ) -> None:
        normalized = _require_aware_utc(last_bar_open_time)
        key = (account_id, strategy_name, instrument_id)
        with self._session_factory() as session:
            row = session.get(StrategyCursorRow, key)
            if row is None:
                session.add(
                    StrategyCursorRow(
                        account_id=account_id,
                        strategy_name=strategy_name,
                        instrument_id=instrument_id,
                        last_bar_open_time=normalized,
                    )
                )
            else:
                row.last_bar_open_time = normalized
            session.commit()


class MentorRepository:
    """Persistence for the learning profile, journal, reviews and chat."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def get_profile(self) -> LearningProfile:
        with self._session_factory() as session:
            row = session.get(LearningProfileRow, _DEFAULT_PROFILE_ID)
            if row is None:
                return LearningProfile()
            return LearningProfile(
                experience_level=row.experience_level,  # type: ignore[arg-type]
                goals=json.loads(row.goals),
                self_declared_risk_tolerance=row.risk_tolerance,  # type: ignore[arg-type]
                topics_studied=json.loads(row.topics_studied),
            )

    def save_profile(self, profile: LearningProfile) -> None:
        with self._session_factory() as session:
            row = session.get(LearningProfileRow, _DEFAULT_PROFILE_ID)
            if row is None:
                row = LearningProfileRow(id=_DEFAULT_PROFILE_ID)
                session.add(row)
            row.experience_level = profile.experience_level
            row.goals = json.dumps(profile.goals, ensure_ascii=False)
            row.risk_tolerance = profile.self_declared_risk_tolerance
            row.topics_studied = json.dumps(profile.topics_studied, ensure_ascii=False)
            row.updated_at = datetime.now(UTC)
            session.commit()

    def add_journal(self, subject_type: str, subject_id: str, note: str) -> JournalEntry:
        entry = JournalEntry(
            id=_new_id(),
            created_at=datetime.now(UTC),
            subject_type=subject_type,
            subject_id=subject_id,
            note=note,
        )
        with self._session_factory() as session:
            session.add(
                JournalEntryRow(
                    id=entry.id,
                    created_at=entry.created_at,
                    subject_type=entry.subject_type,
                    subject_id=entry.subject_id,
                    note=entry.note,
                )
            )
            session.commit()
        return entry

    def list_journal(self, limit: int = 50) -> list[JournalEntry]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(JournalEntryRow)
                .order_by(JournalEntryRow.created_at.desc(), JournalEntryRow.id.desc())
                .limit(limit)
            ).all()
            entries: list[JournalEntry] = []
            for row in rows:
                created_at = _to_utc(row.created_at)
                assert created_at is not None
                entries.append(
                    JournalEntry(
                        id=row.id,
                        created_at=created_at,
                        subject_type=row.subject_type,
                        subject_id=row.subject_id,
                        note=row.note,
                    )
                )
            return entries

    def add_review(
        self,
        packet: ReviewPacket,
        response_text: str,
        context_snapshot: str,
        used_llm: bool,
        warnings: list[str],
    ) -> str:
        review_id = _new_id()
        with self._session_factory() as session:
            session.add(
                MentorReviewRow(
                    id=review_id,
                    created_at=datetime.now(UTC),
                    subject=packet.subject,
                    subject_id=packet.subject_id,
                    packet_json=packet.model_dump_json(),
                    context_snapshot=context_snapshot,
                    response_text=response_text,
                    used_llm=used_llm,
                    warnings_json=json.dumps(list(warnings), ensure_ascii=False),
                )
            )
            session.commit()
        return review_id


    def list_reviews(self, limit: int = 20) -> list[MentorReviewRecord]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(MentorReviewRow)
                .order_by(MentorReviewRow.created_at.desc(), MentorReviewRow.id.desc())
                .limit(limit)
            ).all()
            records: list[MentorReviewRecord] = []
            for row in rows:
                created_at = _to_utc(row.created_at)
                assert created_at is not None
                warnings = json.loads(row.warnings_json)
                records.append(
                    MentorReviewRecord(
                        id=row.id,
                        created_at=created_at,
                        subject=row.subject,
                        subject_id=row.subject_id,
                        response_text=row.response_text,
                        used_llm=row.used_llm,
                        warnings=[str(item) for item in warnings],
                    )
                )
            return records

    def add_chat(self, review_id: str | None, role: str, content: str) -> None:
        """Persist one chat message, validating ``review_id`` when provided."""
        with self._session_factory() as session:
            if review_id is not None and session.get(MentorReviewRow, review_id) is None:
                raise KeyError(review_id)
            session.add(
                MentorChatRow(
                    id=_new_id(),
                    review_id=review_id,
                    created_at=datetime.now(UTC),
                    role=role,
                    content=content,
                )
            )
            session.commit()

    def list_chat(self, limit: int = 20) -> list[ChatRecord]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(MentorChatRow)
                .order_by(MentorChatRow.created_at.desc(), MentorChatRow.id.desc())
                .limit(limit)
            ).all()
            records: list[ChatRecord] = []
            for row in reversed(rows):
                created_at = _to_utc(row.created_at)
                assert created_at is not None
                records.append(
                    ChatRecord(
                        id=row.id,
                        created_at=created_at,
                        role=row.role,
                        content=row.content,
                    )
                )
            return records
