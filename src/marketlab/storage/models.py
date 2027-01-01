"""SQLAlchemy ORM models for paper trading and mentor persistence.

Monetary, quantity and price columns use :class:`DecimalNumeric`, which stores
exact decimals as ``NUMERIC(28, 8)`` on PostgreSQL and as numeric text on
SQLite (whose NUMERIC affinity otherwise stores values as binary floats and
silently loses precision). Datetimes are stored with ``DateTime(timezone=True)``
and are always written as UTC; SQLite returns naive datetimes which
repositories convert back to aware UTC.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, Text, text
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


class DecimalNumeric(TypeDecorator[Decimal]):
    """Exact decimal column: ``Numeric(28, 8)`` except text storage on SQLite.

    Values are bound as decimal strings on SQLite and parsed with
    ``Decimal(str(value))`` on read, preserving all 28 integer digits and 8
    fractional digits without binary-float rounding.
    """

    impl = Numeric(28, 8)
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect) -> Any:
        if dialect.name == "sqlite":
            return dialect.type_descriptor(String(64))
        return dialect.type_descriptor(Numeric(28, 8))

    def process_bind_param(self, value: Decimal | None, dialect: Dialect) -> Any:
        if value is None:
            return None
        if dialect.name == "sqlite":
            return str(value)
        return value

    def process_result_value(self, value: Any, dialect: Dialect) -> Decimal | None:
        if value is None:
            return None
        return Decimal(str(value))


class Base(DeclarativeBase):
    """Declarative base for all persistence tables."""


class PaperAccountRow(Base):
    __tablename__ = "paper_accounts"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    instrument_id: Mapped[str] = mapped_column(String, nullable=False)
    base_currency: Mapped[str] = mapped_column(String, nullable=False)
    initial_cash: Mapped[Decimal] = mapped_column(DecimalNumeric(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PaperOrderRow(Base):
    __tablename__ = "paper_orders"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String, unique=True, index=True, nullable=False)
    account_id: Mapped[str] = mapped_column(
        String, ForeignKey("paper_accounts.id"), nullable=False
    )
    instrument_id: Mapped[str] = mapped_column(String, nullable=False)
    side: Mapped[str] = mapped_column(String, nullable=False)
    order_type: Mapped[str] = mapped_column(String, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(DecimalNumeric(), nullable=False)
    limit_price: Mapped[Decimal | None] = mapped_column(DecimalNumeric(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    filled_quantity: Mapped[Decimal] = mapped_column(
        DecimalNumeric(), nullable=False, default=Decimal("0"), server_default=text("0")
    )
    avg_fill_price: Mapped[Decimal | None] = mapped_column(DecimalNumeric(), nullable=True)
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    client_tag: Mapped[str | None] = mapped_column(String, nullable=True)
    stop_loss: Mapped[Decimal | None] = mapped_column(DecimalNumeric(), nullable=True)
    take_profit: Mapped[Decimal | None] = mapped_column(DecimalNumeric(), nullable=True)
    source: Mapped[str] = mapped_column(String, nullable=False)
    fill_price: Mapped[Decimal | None] = mapped_column(DecimalNumeric(), nullable=True)
    fill_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    commission: Mapped[Decimal | None] = mapped_column(DecimalNumeric(), nullable=True)
    exchange_fees: Mapped[Decimal | None] = mapped_column(DecimalNumeric(), nullable=True)
    slippage_cost: Mapped[Decimal | None] = mapped_column(DecimalNumeric(), nullable=True)
    costs_total: Mapped[Decimal | None] = mapped_column(DecimalNumeric(), nullable=True)


class StrategyCursorRow(Base):
    __tablename__ = "strategy_cursors"

    account_id: Mapped[str] = mapped_column(String, primary_key=True)
    strategy_name: Mapped[str] = mapped_column(String, primary_key=True)
    instrument_id: Mapped[str] = mapped_column(String, primary_key=True)
    last_bar_open_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class LearningProfileRow(Base):
    __tablename__ = "learning_profiles"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    experience_level: Mapped[str] = mapped_column(String, nullable=False)
    goals: Mapped[str] = mapped_column(Text, nullable=False)
    risk_tolerance: Mapped[str] = mapped_column(String, nullable=False)
    topics_studied: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class JournalEntryRow(Base):
    __tablename__ = "journal_entries"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    subject_type: Mapped[str] = mapped_column(String, nullable=False)
    subject_id: Mapped[str] = mapped_column(String, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)


class MentorReviewRow(Base):
    __tablename__ = "mentor_reviews"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    subject: Mapped[str] = mapped_column(String, nullable=False)
    subject_id: Mapped[str] = mapped_column(String, nullable=False)
    packet_json: Mapped[str] = mapped_column(Text, nullable=False)
    context_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    response_text: Mapped[str] = mapped_column(Text, nullable=False)
    used_llm: Mapped[bool] = mapped_column(nullable=False)
    warnings_json: Mapped[str] = mapped_column(Text, nullable=False)


class MentorChatRow(Base):
    __tablename__ = "mentor_chat"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    review_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("mentor_reviews.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    role: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
