"""Tests for the persistent paper trading service and portfolio review."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import BaseModel
from sqlalchemy import select

from marketlab.backtest.broker import BrokerSimulator
from marketlab.backtest.costs import CostModel, CostSchedule
from marketlab.domain.errors import (
    CurrencyMismatchError,
    DomainError,
    InsufficientDataError,
)
from marketlab.domain.execution import (
    CostBreakdown,
    Fill,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    Trade,
)
from marketlab.domain.instruments import AssetClass, Instrument, InstrumentSpec, Venue
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    Bar,
    BarSeries,
    CorporateAction,
    DataProvenance,
    DelayStatus,
    Quote,
    Timeframe,
)
from marketlab.domain.money import Money
from marketlab.domain.risk import RiskConfig, SizingRule
from marketlab.domain.sessions import get_calendar
from marketlab.domain.signals import SignalReason, SignalType, StrategyDecision
from marketlab.mentor.diagnostics import COMMON_LIMITATIONS, review_paper_portfolio
from marketlab.mentor.models import ObservationKind
from marketlab.paper import PaperPosition, PaperSnapshot, PaperTradingService
from marketlab.ports.market_data import (
    InstrumentSummary,
    ProviderCapabilities,
    UnsupportedInstrumentError,
)
from marketlab.storage.db import init_db, make_engine, make_session_factory
from marketlab.storage.models import PaperOrderRow
from marketlab.storage.repositories import PaperAccount, PaperRepository
from marketlab.strategies import STRATEGIES, StrategyContext
from marketlab.strategies.base import Strategy

NOW = datetime(2024, 1, 10, 12, tzinfo=UTC)
ZERO = CostModel(model_id="zero", source="test-suite", effective_date=date(2024, 1, 1))


class MutableClock:
    """Deterministic clock whose instant can be advanced by tests."""

    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _instrument(
    instrument_id: str = "TEST:X",
    *,
    shortable: bool = False,
    calendar_name: str = "24/7",
    timezone: str = "UTC",
    quote_currency: str = "BRL",
) -> Instrument:
    namespace, symbol = instrument_id.split(":")
    spec = (
        InstrumentSpec(
            shortable=True,
            borrow_cost_annual=Decimal("0"),
            margin_requirement=Decimal("0.5"),
        )
        if shortable
        else InstrumentSpec()
    )
    return Instrument(
        id=instrument_id,
        symbol=symbol,
        name=f"Test {symbol}",
        asset_class=AssetClass.STOCK,
        venue=Venue(
            code=namespace,
            name=f"Venue {namespace}",
            timezone=timezone,
            calendar_name=calendar_name,
        ),
        quote_currency=quote_currency,
        spec=spec,
    )


class FakeProvider:
    """Deterministic in-memory MarketDataProvider for service tests."""

    provider_id = "fake"

    def __init__(
        self,
        instruments: list[Instrument],
        *,
        quote_price: Decimal = Decimal("10"),
        bars: list[Bar] | None = None,
        clock: Callable[[], datetime] = lambda: NOW,
    ) -> None:
        self._instruments = {instrument.id: instrument for instrument in instruments}
        self.quote_price = quote_price
        self.bars = list(bars or [])
        self._clock = clock
        self.quote_calls = 0
        self.bars_calls = 0

    def remove_instrument(self, instrument_id: str) -> None:
        self._instruments.pop(instrument_id, None)

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self.provider_id,
            asset_classes=frozenset({AssetClass.STOCK}),
            timeframes=frozenset({Timeframe.D1}),
            markets=frozenset({"TEST"}),
            supports_quotes=True,
            supports_corporate_actions=False,
        )

    def search_instruments(self, query: str) -> list[InstrumentSummary]:
        return []

    def get_instrument(self, instrument_id: str) -> Instrument | None:
        return self._instruments.get(instrument_id)

    def get_latest_quote(self, instrument_id: str) -> Quote:
        self.quote_calls += 1
        if instrument_id not in self._instruments:
            raise UnsupportedInstrumentError(instrument_id)
        return Quote(
            instrument_id=instrument_id,
            price=self.quote_price,
            timestamp=self._clock(),
            provider_id=self.provider_id,
            delay_status=DelayStatus.REALTIME,
        )

    def get_bars(
        self,
        instrument_id: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
        adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
    ) -> BarSeries:
        self.bars_calls += 1
        selected = tuple(
            bar
            for bar in self.bars
            if bar.instrument_id == instrument_id
            and bar.timeframe is timeframe
            and start <= bar.open_time <= end
        )
        actual_start = selected[0].open_time if selected else start
        actual_end = selected[-1].open_time if selected else end
        provenance = DataProvenance(
            provider_id=self.provider_id,
            fetched_at=self._clock(),
            requested_start=start,
            requested_end=end,
            actual_start=actual_start,
            actual_end=actual_end,
            delay_status=DelayStatus.END_OF_DAY,
            adjustment=adjustment,
        )
        return BarSeries(
            instrument_id=instrument_id,
            timeframe=timeframe,
            bars=selected,
            provenance=provenance,
        )

    def get_corporate_actions(
        self, instrument_id: str, start: date, end: date
    ) -> list[CorporateAction]:
        return []


def _bar(
    day: int,
    close: str,
    *,
    open_price: str | None = None,
    high: str | None = None,
    low: str | None = None,
    instrument_id: str = "TEST:X",
) -> Bar:
    close_value = Decimal(close)
    open_value = close_value if open_price is None else Decimal(open_price)
    high_value = max(open_value, close_value) if high is None else Decimal(high)
    low_value = min(open_value, close_value) if low is None else Decimal(low)
    return Bar(
        instrument_id=instrument_id,
        timeframe=Timeframe.D1,
        open_time=datetime(2024, 1, day, tzinfo=UTC),
        open=open_value,
        high=high_value,
        low=low_value,
        close=close_value,
        volume=Decimal("100"),
    )


def _service(
    tmp_path: Path,
    *,
    instruments: list[Instrument] | None = None,
    quote_price: str = "10",
    bars: list[Bar] | None = None,
    clock: MutableClock | None = None,
    db_name: str = "paper.db",
) -> tuple[PaperTradingService, PaperRepository, FakeProvider, MutableClock]:
    engine = make_engine(f"sqlite:///{tmp_path / db_name}")
    init_db(engine)
    repository = PaperRepository(make_session_factory(engine))
    resolved_clock = clock if clock is not None else MutableClock(NOW)
    provider = FakeProvider(
        instruments if instruments is not None else [_instrument()],
        quote_price=Decimal(quote_price),
        bars=bars,
        clock=lambda: resolved_clock.now,
    )
    service = PaperTradingService(
        repository,
        provider,
        CostSchedule(fallback=ZERO),
        clock=resolved_clock,
    )
    return service, repository, provider, resolved_clock


def _account(
    service: PaperTradingService,
    instrument_id: str = "TEST:X",
    cash: str = "1000",
) -> PaperAccount:
    return service.create_account("Conta", instrument_id, Money(Decimal(cash), "BRL"))


RsiParams = {"period": 2, "oversold": 30.0, "exit_level": 50.0}
RsiShortParams = {
    "period": 2,
    "oversold": 30.0,
    "overbought": 70.0,
    "exit_level": 50.0,
    "allow_short": True,
}
RSI_LONG_BARS = [_bar(2, "10"), _bar(3, "11"), _bar(4, "10"), _bar(5, "10"), _bar(6, "9")]
RSI_SHORT_BARS = [_bar(2, "10"), _bar(3, "10"), _bar(4, "10"), _bar(5, "10"), _bar(6, "11")]


# ---------------------------------------------------------------------------
# Pinned brief scenarios
# ---------------------------------------------------------------------------


def test_market_buy_persists_and_snapshot_marks_to_market(tmp_path):
    service, repository, provider, clock = _service(tmp_path)
    account = _account(service)

    order = service.place_order(account.id, OrderSide.BUY, Decimal("10"))
    assert order.status is OrderStatus.FILLED
    assert order.order_type is OrderType.MARKET
    assert order.avg_fill_price == Decimal("10")
    assert order.filled_quantity == Decimal("10")
    assert order.reason == "manual"
    assert order.client_tag is None
    assert order.created_at == NOW

    # A fresh service instance rebuilds state purely from persisted fills.
    restarted = PaperTradingService(
        repository, provider, CostSchedule(fallback=ZERO), clock
    )
    provider.quote_price = Decimal("12")
    snapshot = restarted.snapshot(account.id)

    assert snapshot.account_id == account.id
    assert snapshot.base_currency == "BRL"
    assert snapshot.initial_cash == Money(Decimal("1000"), "BRL")
    assert snapshot.cash == Money(Decimal("900"), "BRL")
    assert snapshot.equity == Money(Decimal("1020"), "BRL")
    assert snapshot.unrealized_pnl == Money(Decimal("20"), "BRL")
    assert snapshot.realized_pnl == Money(Decimal("0"), "BRL")
    assert snapshot.quote.price == Decimal("12")
    assert len(snapshot.positions) == 1
    position = snapshot.positions[0]
    assert position.instrument_id == "TEST:X"
    assert position.quantity == Decimal("10")
    assert position.avg_price == Decimal("10")
    assert position.market_price == Decimal("12")
    assert position.market_value == Money(Decimal("120"), "BRL")
    assert position.unrealized_pnl == Money(Decimal("20"), "BRL")
    assert [o.order_id for o in snapshot.orders] == [order.order_id]
    assert snapshot.orders[0].status is OrderStatus.FILLED
    assert snapshot.trades == []
    assert repository.get_account(account.id).initial_cash == Money(Decimal("1000"), "BRL")


def test_insufficient_cash_market_buy_is_rejected_and_persisted(tmp_path):
    service, repository, provider, clock = _service(tmp_path)
    account = _account(service)

    order = service.place_order(account.id, OrderSide.BUY, Decimal("200"))
    assert order.status is OrderStatus.REJECTED
    assert order.reason == "insufficient_cash"
    assert repository.list_fills(account.id) == []

    persisted = repository.list_orders(account.id)
    assert len(persisted) == 1
    assert persisted[0].order_id == order.order_id
    assert persisted[0].status is OrderStatus.REJECTED
    assert persisted[0].reason == "insufficient_cash"

    snapshot = service.snapshot(account.id)
    assert snapshot.cash == Money(Decimal("1000"), "BRL")
    assert snapshot.positions == []
    assert snapshot.equity == Money(Decimal("1000"), "BRL")


def test_limit_buy_stays_pending_and_fills_when_marketable(tmp_path):
    service, repository, provider, clock = _service(tmp_path)
    account = _account(service)

    pending = service.place_order(
        account.id, OrderSide.BUY, Decimal("10"), OrderType.LIMIT, Decimal("8")
    )
    assert pending.status is OrderStatus.PENDING
    assert pending.order_type is OrderType.LIMIT
    assert pending.limit_price == Decimal("8")
    assert pending.avg_fill_price is None
    assert pending.filled_quantity == Decimal("0")
    assert repository.list_orders(account.id)[0] == pending
    assert repository.list_fills(account.id) == []

    provider.quote_price = Decimal("9.5")
    assert service.process_open_orders(account.id) == []
    assert repository.list_orders(account.id)[0].status is OrderStatus.PENDING

    provider.quote_price = Decimal("7.5")
    touched = service.process_open_orders(account.id)
    assert len(touched) == 1
    filled = touched[0]
    assert filled.order_id == pending.order_id
    assert filled.status is OrderStatus.FILLED
    assert filled.avg_fill_price == Decimal("7.5")
    assert filled.filled_quantity == Decimal("10")
    assert filled.limit_price == Decimal("8")
    assert filled.created_at == pending.created_at
    assert repository.list_orders(account.id)[0] == filled
    fills = repository.list_fills(account.id)
    assert len(fills) == 1
    assert fills[0].order_id == pending.order_id
    assert fills[0].price == Decimal("7.5")

    snapshot = service.snapshot(account.id)
    assert snapshot.cash == Money(Decimal("925"), "BRL")
    assert len(snapshot.positions) == 1
    assert snapshot.positions[0].quantity == Decimal("10")
    assert snapshot.positions[0].avg_price == Decimal("7.5")


def test_evaluate_strategy_enters_once_and_advances_cursor(tmp_path):
    service, repository, provider, clock = _service(tmp_path, bars=RSI_LONG_BARS)
    account = _account(service)

    created = service.evaluate_strategy(account.id, "rsi_reversion", RsiParams)
    assert len(created) == 1
    order = created[0]
    assert order.status is OrderStatus.FILLED
    assert order.side is OrderSide.BUY
    assert order.order_type is OrderType.MARKET
    assert order.reason == "rsi_oversold"
    assert order.client_tag == "strategy:rsi_reversion"
    assert order.quantity == Decimal("95")
    assert order.avg_fill_price == Decimal("10")
    assert order.stop_loss == Decimal("8.55")
    assert order.take_profit == Decimal("9.9")
    assert order.created_at == NOW
    assert provider.quote_calls == 1

    orders_before = repository.list_orders(account.id)
    assert len(orders_before) == 1
    last_open = RSI_LONG_BARS[-1].open_time
    assert repository.get_cursor(account.id, "rsi_reversion", "TEST:X") == last_open

    quote_calls_before = provider.quote_calls
    second = service.evaluate_strategy(account.id, "rsi_reversion", RsiParams)
    assert second == []
    assert provider.quote_calls == quote_calls_before
    assert repository.list_orders(account.id) == orders_before
    assert repository.get_cursor(account.id, "rsi_reversion", "TEST:X") == last_open

    db_engine = make_engine(f"sqlite:///{tmp_path / 'paper.db'}")
    with make_session_factory(db_engine)() as session:
        sources = list(
            session.scalars(select(PaperOrderRow.source).order_by(PaperOrderRow.seq)).all()
        )
    assert sources == ["strategy:rsi_reversion"]


def test_review_paper_portfolio_flags_concentration_rejections_and_small_sample():
    position = PaperPosition(
        instrument_id="TEST:X",
        quantity=Decimal("50"),
        avg_price=Decimal("10"),
        market_price=Decimal("12"),
        market_value=Money(Decimal("600"), "BRL"),
        unrealized_pnl=Money(Decimal("20"), "BRL"),
    )
    snapshot = PaperSnapshot(
        account_id="acc-1",
        base_currency="BRL",
        initial_cash=Money(Decimal("1000"), "BRL"),
        cash=Money(Decimal("400"), "BRL"),
        positions=[position],
        orders=[_rejected_order()],
        trades=[],
        equity=Money(Decimal("1000"), "BRL"),
        realized_pnl=Money(Decimal("0"), "BRL"),
        unrealized_pnl=Money(Decimal("20"), "BRL"),
        quote=_quote(),
    )

    packet = review_paper_portfolio(snapshot)
    by_code = {observation.code: observation for observation in packet.observations}
    assert {"concentration", "rejected_orders", "small_sample", "journal_prompt"} <= set(
        by_code
    )
    assert "negative_pnl" not in by_code

    assert by_code["concentration"].kind is ObservationKind.RISK
    assert by_code["concentration"].evidence == {"weight": 0.6}
    assert by_code["rejected_orders"].kind is ObservationKind.QUESTION
    assert by_code["rejected_orders"].evidence == {"rejected_orders": 1}
    assert by_code["small_sample"].kind is ObservationKind.RISK
    assert by_code["journal_prompt"].kind is ObservationKind.EXERCISE
    assert all(obs.source_refs == ["paper_snapshot"] for obs in packet.observations)

    assert packet.subject == "paper_trading"
    assert packet.subject_id == "acc-1"
    assert packet.facts["account_id"] == "acc-1"
    assert packet.facts["base_currency"] == "BRL"
    assert packet.facts["initial_cash"] == 1000.0
    assert packet.facts["cash"] == 400.0
    assert packet.facts["equity"] == 1000.0
    assert packet.facts["realized_pnl"] == 0.0
    assert packet.facts["unrealized_pnl"] == 20.0
    assert packet.facts["positions"] == 1
    assert packet.facts["trades"] == 0
    assert packet.facts["rejected_orders_count"] == 1
    assert packet.limitations[: len(COMMON_LIMITATIONS)] == COMMON_LIMITATIONS
    assert len(packet.limitations) == len(COMMON_LIMITATIONS) + 5


def test_cancel_order_rules(tmp_path):
    service, repository, provider, clock = _service(tmp_path)
    account = _account(service)

    filled = service.place_order(account.id, OrderSide.BUY, Decimal("10"))
    with pytest.raises(DomainError):
        service.cancel_order(account.id, filled.order_id)
    with pytest.raises(DomainError):
        service.cancel_order(account.id, "missing-order")

    pending = service.place_order(
        account.id, OrderSide.BUY, Decimal("10"), OrderType.LIMIT, Decimal("8")
    )
    assert pending.status is OrderStatus.PENDING
    cancelled = service.cancel_order(account.id, pending.order_id)
    assert cancelled.status is OrderStatus.CANCELLED
    assert cancelled.order_id == pending.order_id
    assert repository.list_orders(account.id)[1].status is OrderStatus.CANCELLED

    provider.quote_price = Decimal("7")
    assert service.process_open_orders(account.id) == []
    assert repository.list_orders(account.id)[1].status is OrderStatus.CANCELLED


# ---------------------------------------------------------------------------
# Additional coverage beyond the brief's pinned scenarios
# ---------------------------------------------------------------------------


def _quote(price: str = "10") -> Quote:
    return Quote(
        instrument_id="TEST:X",
        price=Decimal(price),
        timestamp=NOW,
        provider_id="fake",
        delay_status=DelayStatus.REALTIME,
    )


def _rejected_order(order_id: str = "rej-1") -> Order:
    return Order(
        order_id=order_id,
        instrument_id="TEST:X",
        side=OrderSide.BUY,
        quantity=Decimal("200"),
        order_type=OrderType.MARKET,
        created_at=NOW,
        status=OrderStatus.REJECTED,
        reason="insufficient_cash",
    )


def _trade(pnl: str) -> Trade:
    amount = Decimal(pnl)
    return Trade(
        instrument_id="TEST:X",
        side=OrderSide.BUY,
        entry_time=NOW,
        exit_time=NOW,
        entry_price=Decimal("10"),
        exit_price=Decimal("11"),
        quantity=Decimal("1"),
        gross_pnl=Money(amount, "BRL"),
        costs=Money(Decimal("0"), "BRL"),
        pnl=Money(amount, "BRL"),
    )


class ScriptedParams(BaseModel):
    signal: str = "hold"
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None


class PaperScriptedStrategy(Strategy):
    """Minimal registered strategy used to exercise rejection paths."""

    name = "paper_test_scripted"
    title_pt = "Estratégia de teste"
    description_pt = "Emite um sinal fixo para testes do serviço de paper trading."
    params_model = ScriptedParams

    def required_indicators(self) -> tuple[str, ...]:
        return ()

    def on_bar(self, ctx: StrategyContext) -> StrategyDecision:
        assert isinstance(ctx.params, ScriptedParams)
        mapping = {
            "enter_long": SignalType.ENTER_LONG,
            "enter_short": SignalType.ENTER_SHORT,
            "exit": SignalType.EXIT,
            "hold": SignalType.HOLD,
        }
        return StrategyDecision(
            signal_type=mapping[ctx.params.signal],
            reason=SignalReason(code="scripted_signal", message="Sinal de teste."),
            stop_loss=ctx.params.stop_loss,
            take_profit=ctx.params.take_profit,
        )


def test_limit_sell_fills_through_process_open_orders(tmp_path):
    service, repository, provider, clock = _service(tmp_path)
    account = _account(service)
    service.place_order(account.id, OrderSide.BUY, Decimal("10"))

    pending = service.place_order(
        account.id, OrderSide.SELL, Decimal("10"), OrderType.LIMIT, Decimal("12")
    )
    assert pending.status is OrderStatus.PENDING
    assert pending.limit_price == Decimal("12")

    provider.quote_price = Decimal("11")
    assert service.process_open_orders(account.id) == []

    provider.quote_price = Decimal("13")
    touched = service.process_open_orders(account.id)
    assert len(touched) == 1
    sell = touched[0]
    assert sell.order_id == pending.order_id
    assert sell.side is OrderSide.SELL
    assert sell.status is OrderStatus.FILLED
    assert sell.avg_fill_price == Decimal("13")
    assert sell.limit_price == Decimal("12")
    assert repository.list_orders(account.id)[1].status is OrderStatus.FILLED
    fills = repository.list_fills(account.id)
    assert len(fills) == 2
    assert fills[1].order_id == pending.order_id
    assert fills[1].price == Decimal("13")

    snapshot = service.snapshot(account.id)
    assert snapshot.cash == Money(Decimal("1030"), "BRL")
    assert snapshot.positions == []
    assert snapshot.realized_pnl == Money(Decimal("30"), "BRL")
    assert len(snapshot.trades) == 1
    assert snapshot.trades[0].exit_reason == "manual"


def test_limit_placement_rejections_are_persisted(tmp_path):
    service, repository, provider, clock = _service(tmp_path)
    account = _account(service)

    short = service.place_order(
        account.id, OrderSide.SELL, Decimal("1"), OrderType.LIMIT, Decimal("11")
    )
    assert short.status is OrderStatus.REJECTED
    assert short.reason == "not_shortable"
    assert short.order_type is OrderType.LIMIT
    assert short.limit_price == Decimal("11")
    persisted = repository.list_orders(account.id)
    assert len(persisted) == 1
    assert persisted[0].status is OrderStatus.REJECTED
    assert persisted[0].reason == "not_shortable"
    assert repository.list_fills(account.id) == []

    bvmf = _instrument("BVMF:Y", calendar_name="BVMF", timezone="America/Sao_Paulo")
    service_bvmf, repository_bvmf, _, _ = _service(
        tmp_path, instruments=[bvmf], db_name="bvmf.db"
    )
    account_bvmf = _account(service_bvmf, "BVMF:Y")
    outside = service_bvmf.place_order(
        account_bvmf.id, OrderSide.BUY, Decimal("1"), OrderType.LIMIT, Decimal("9")
    )
    # Paper trading is an educational simulator: orders outside exchange hours
    # are accepted and rest PENDING until marketable against the latest quote.
    assert outside.status is OrderStatus.PENDING
    assert outside.order_type is OrderType.LIMIT
    persisted_bvmf = repository_bvmf.list_orders(account_bvmf.id)
    assert len(persisted_bvmf) == 1
    assert persisted_bvmf[0].status is OrderStatus.PENDING
    assert repository_bvmf.list_fills(account_bvmf.id) == []


def test_paper_orders_fill_outside_exchange_session_against_latest_quote(tmp_path):
    bvmf = _instrument("BVMF:Y", calendar_name="BVMF", timezone="America/Sao_Paulo")
    service, repository, provider, _ = _service(
        tmp_path, instruments=[bvmf], db_name="outside.db"
    )
    account = _account(service, "BVMF:Y")
    # NOW = 2024-01-10 12:00 UTC = 09:00 BRT, before the B3 session opens.
    assert not get_calendar("BVMF").is_open_at(NOW)
    order = service.place_order(account.id, OrderSide.BUY, Decimal("2"), OrderType.MARKET)
    assert order.status is OrderStatus.FILLED
    assert order.avg_fill_price == Decimal("10")
    limit = service.place_order(
        account.id, OrderSide.BUY, Decimal("1"), OrderType.LIMIT, Decimal("10")
    )
    assert limit.status is OrderStatus.FILLED
    snapshot = service.snapshot(account.id)
    assert snapshot.cash == Money(Decimal("970"), "BRL")
    assert snapshot.positions[0].quantity == Decimal("3")
    assert len(repository.list_fills(account.id)) == 2


def test_limit_price_validation_and_invalid_quantity_rejection(tmp_path):
    service, repository, provider, clock = _service(tmp_path)
    account = _account(service)

    with pytest.raises(ValueError):
        service.place_order(account.id, OrderSide.BUY, Decimal("1"), OrderType.LIMIT)
    with pytest.raises(ValueError):
        service.place_order(
            account.id, OrderSide.BUY, Decimal("1"), OrderType.LIMIT, Decimal("0")
        )
    with pytest.raises(ValueError):
        service.place_order(
            account.id, OrderSide.BUY, Decimal("1"), OrderType.LIMIT, Decimal("-1")
        )
    assert repository.list_orders(account.id) == []

    bad_quantity = service.place_order(
        account.id, OrderSide.BUY, Decimal("0"), OrderType.LIMIT, Decimal("9")
    )
    assert bad_quantity.status is OrderStatus.REJECTED
    assert bad_quantity.reason == "invalid_quantity"
    assert repository.list_orders(account.id)[0].reason == "invalid_quantity"


def test_limit_fill_time_insufficient_cash_rejects_and_keeps_state(tmp_path):
    service, repository, provider, clock = _service(tmp_path)
    account = _account(service)

    pending = service.place_order(
        account.id, OrderSide.BUY, Decimal("100"), OrderType.LIMIT, Decimal("9")
    )
    assert pending.status is OrderStatus.PENDING
    service.place_order(account.id, OrderSide.BUY, Decimal("95"))

    provider.quote_price = Decimal("8.5")
    touched = service.process_open_orders(account.id)
    assert len(touched) == 1
    rejected = touched[0]
    assert rejected.order_id == pending.order_id
    assert rejected.status is OrderStatus.REJECTED
    assert rejected.reason == "insufficient_cash"
    assert rejected.created_at == pending.created_at
    assert rejected.limit_price == Decimal("9")

    persisted = repository.list_orders(account.id)
    assert len(persisted) == 2
    assert persisted[0].order_id == pending.order_id
    assert persisted[0].status is OrderStatus.REJECTED
    assert persisted[0].reason == "insufficient_cash"
    assert len(repository.list_fills(account.id)) == 1

    snapshot = service.snapshot(account.id)
    assert snapshot.cash == Money(Decimal("50"), "BRL")
    assert len(snapshot.positions) == 1
    assert snapshot.positions[0].quantity == Decimal("95")


def test_snapshot_of_flat_account(tmp_path):
    service, repository, provider, clock = _service(tmp_path)
    account = _account(service)

    snapshot = service.snapshot(account.id)
    assert snapshot.positions == []
    assert snapshot.orders == []
    assert snapshot.trades == []
    assert snapshot.cash == Money(Decimal("1000"), "BRL")
    assert snapshot.equity == Money(Decimal("1000"), "BRL")
    assert snapshot.realized_pnl == Money(Decimal("0"), "BRL")
    assert snapshot.unrealized_pnl == Money(Decimal("0"), "BRL")
    assert snapshot.initial_cash == Money(Decimal("1000"), "BRL")
    assert snapshot.quote.price == Decimal("10")


def test_evaluate_strategy_replay_preserves_stops_across_restart(tmp_path):
    clock = MutableClock(NOW)
    service, repository, provider, clock = _service(
        tmp_path, bars=list(RSI_LONG_BARS), clock=clock
    )
    account = _account(service)

    entry_orders = service.evaluate_strategy(account.id, "rsi_reversion", RsiParams)
    assert len(entry_orders) == 1
    assert entry_orders[0].status is OrderStatus.FILLED

    # Restart: a new service instance replays fills including stop levels.
    restarted = PaperTradingService(
        repository, provider, CostSchedule(fallback=ZERO), clock
    )
    provider.bars.append(_bar(11, "8.6", open_price="8.5", high="9", low="8.4"))
    clock.now = datetime(2024, 1, 12, 12, tzinfo=UTC)

    exit_orders = restarted.evaluate_strategy(account.id, "rsi_reversion", RsiParams)
    assert len(exit_orders) == 1
    exit_order = exit_orders[0]
    assert exit_order.side is OrderSide.SELL
    assert exit_order.status is OrderStatus.FILLED
    assert exit_order.reason == "stop_loss"
    assert exit_order.avg_fill_price == Decimal("8.5")
    assert exit_order.client_tag is None

    snapshot = restarted.snapshot(account.id)
    assert snapshot.positions == []
    assert len(snapshot.trades) == 1
    assert snapshot.trades[0].exit_reason == "stop_loss"
    assert snapshot.trades[0].exit_price == Decimal("8.5")
    assert snapshot.realized_pnl == Money(Decimal("-142.5"), "BRL")
    assert snapshot.cash == Money(Decimal("857.5"), "BRL")
    assert (
        repository.get_cursor(account.id, "rsi_reversion", "TEST:X")
        == provider.bars[-1].open_time
    )


def test_evaluate_strategy_risk_guard_resizes_oversized_entry(tmp_path):
    service, repository, provider, clock = _service(tmp_path, bars=list(RSI_LONG_BARS))
    account = _account(service)
    risk = RiskConfig(
        sizing_rule=SizingRule.FIXED_FRACTION,
        sizing_value=Decimal("0.95"),
        max_position_weight=Decimal("0.5"),
    )

    created = service.evaluate_strategy(
        account.id, "rsi_reversion", RsiParams, risk=risk
    )
    assert len(created) == 1
    order = created[0]
    assert order.status is OrderStatus.FILLED
    assert order.quantity == Decimal("50")
    assert order.avg_fill_price == Decimal("10")

    snapshot = service.snapshot(account.id)
    assert snapshot.cash == Money(Decimal("500"), "BRL")
    assert snapshot.positions[0].quantity == Decimal("50")


def test_evaluate_strategy_short_rejected_when_allow_short_false(tmp_path):
    service, repository, provider, clock = _service(
        tmp_path, bars=list(RSI_SHORT_BARS), db_name="short_reject.db"
    )
    account = _account(service)

    created = service.evaluate_strategy(account.id, "rsi_reversion", RsiShortParams)
    assert len(created) == 1
    order = created[0]
    assert order.status is OrderStatus.REJECTED
    assert order.reason == "short_disabled"
    assert order.side is OrderSide.SELL
    assert order.quantity == Decimal("95")
    assert order.client_tag is None
    assert repository.list_orders(account.id)[0].reason == "short_disabled"

    db_engine = make_engine(f"sqlite:///{tmp_path / 'short_reject.db'}")
    with make_session_factory(db_engine)() as session:
        sources = list(
            session.scalars(select(PaperOrderRow.source).order_by(PaperOrderRow.seq)).all()
        )
    assert sources == ["strategy:rsi_reversion"]

    snapshot = service.snapshot(account.id)
    assert snapshot.positions == []
    assert snapshot.cash == Money(Decimal("1000"), "BRL")


def test_evaluate_strategy_short_flow_with_shortable_instrument(tmp_path):
    short_instrument = _instrument("TEST:S", shortable=True)
    bars = [
        _bar(2, "10", instrument_id="TEST:S"),
        _bar(3, "10", instrument_id="TEST:S"),
        _bar(4, "10", instrument_id="TEST:S"),
        _bar(5, "10", instrument_id="TEST:S"),
        _bar(6, "11", instrument_id="TEST:S"),
    ]
    service, repository, provider, clock = _service(
        tmp_path, instruments=[short_instrument], bars=bars, db_name="short.db"
    )
    account = _account(service, "TEST:S")
    risk = RiskConfig(allow_short=True)

    created = service.evaluate_strategy(
        account.id, "rsi_reversion", RsiShortParams, risk=risk
    )
    assert len(created) == 1
    order = created[0]
    assert order.status is OrderStatus.FILLED
    assert order.side is OrderSide.SELL
    assert order.reason == "rsi_overbought"
    assert order.quantity == Decimal("95")
    assert order.stop_loss == Decimal("11.55")
    assert order.take_profit == Decimal("9.9")
    assert order.client_tag == "strategy:rsi_reversion"

    snapshot = service.snapshot(account.id)
    assert snapshot.cash == Money(Decimal("1950"), "BRL")
    assert len(snapshot.positions) == 1
    assert snapshot.positions[0].quantity == Decimal("-95")
    assert snapshot.positions[0].avg_price == Decimal("10")
    assert snapshot.positions[0].market_value == Money(Decimal("-950"), "BRL")
    assert snapshot.equity == Money(Decimal("1000"), "BRL")


def test_evaluate_strategy_exit_closes_long_position(tmp_path):
    clock = MutableClock(NOW)
    service, repository, provider, clock = _service(
        tmp_path, bars=list(RSI_LONG_BARS), clock=clock
    )
    account = _account(service)
    service.evaluate_strategy(account.id, "rsi_reversion", RsiParams)

    provider.bars.append(_bar(11, "9.5", open_price="9.2", high="9.5", low="9.1"))
    clock.now = datetime(2024, 1, 12, 12, tzinfo=UTC)
    created = service.evaluate_strategy(account.id, "rsi_reversion", RsiParams)
    assert len(created) == 1
    order = created[0]
    assert order.status is OrderStatus.FILLED
    assert order.side is OrderSide.SELL
    assert order.reason == "rsi_exit"
    assert order.quantity == Decimal("95")
    assert order.client_tag == "strategy:rsi_reversion"

    snapshot = service.snapshot(account.id)
    assert snapshot.positions == []
    assert snapshot.realized_pnl == Money(Decimal("0"), "BRL")
    assert snapshot.cash == Money(Decimal("1000"), "BRL")
    assert len(snapshot.trades) == 1
    assert snapshot.trades[0].exit_price == Decimal("10")


def test_cursor_isolation_per_strategy(tmp_path):
    service, repository, provider, clock = _service(tmp_path, bars=list(RSI_LONG_BARS))
    account = _account(service)
    service.evaluate_strategy(account.id, "rsi_reversion", RsiParams)

    last_open = RSI_LONG_BARS[-1].open_time
    assert repository.get_cursor(account.id, "rsi_reversion", "TEST:X") == last_open
    assert repository.get_cursor(account.id, "sma_cross", "TEST:X") is None
    assert repository.get_cursor(account.id, "rsi_reversion", "OTHER:Y") is None

    orders_before = repository.list_orders(account.id)
    hold = service.evaluate_strategy(account.id, "sma_cross")
    assert hold == []
    assert repository.get_cursor(account.id, "sma_cross", "TEST:X") == last_open
    assert repository.get_cursor(account.id, "rsi_reversion", "TEST:X") == last_open
    assert repository.list_orders(account.id) == orders_before


def test_restart_reproduces_trades_and_realized_pnl(tmp_path):
    service, repository, provider, clock = _service(tmp_path)
    account = _account(service)
    service.place_order(account.id, OrderSide.BUY, Decimal("10"))
    provider.quote_price = Decimal("12")
    service.place_order(account.id, OrderSide.SELL, Decimal("10"))

    first = service.snapshot(account.id)
    restarted = PaperTradingService(
        repository, provider, CostSchedule(fallback=ZERO), clock
    )
    second = restarted.snapshot(account.id)

    assert first == second
    assert second.cash == Money(Decimal("1020"), "BRL")
    assert second.equity == Money(Decimal("1020"), "BRL")
    assert second.realized_pnl == Money(Decimal("20"), "BRL")
    assert second.unrealized_pnl == Money(Decimal("0"), "BRL")
    assert second.positions == []
    assert len(second.trades) == 1
    assert [o.status for o in second.orders] == [
        OrderStatus.FILLED,
        OrderStatus.FILLED,
    ]
    assert repository.get_account(account.id).initial_cash == Money(Decimal("1000"), "BRL")


def test_create_account_validation_and_unknown_instrument(tmp_path):
    service, repository, provider, clock = _service(tmp_path)

    with pytest.raises(UnsupportedInstrumentError):
        service.create_account("Conta", "TEST:UNKNOWN", Money(Decimal("1000"), "BRL"))
    with pytest.raises(CurrencyMismatchError):
        service.create_account("Conta", "TEST:X", Money(Decimal("1000"), "USD"))

    account = _account(service)
    assert repository.get_account(account.id) == account

    provider.remove_instrument("TEST:X")
    with pytest.raises(UnsupportedInstrumentError):
        service.place_order(account.id, OrderSide.BUY, Decimal("1"))
    with pytest.raises(UnsupportedInstrumentError):
        service.snapshot(account.id)


def test_evaluate_strategy_requires_completed_bars_and_aware_clock(tmp_path):
    incomplete_only = [_bar(10, "10")]
    service, repository, provider, clock = _service(tmp_path, bars=incomplete_only)
    account = _account(service)

    with pytest.raises(InsufficientDataError):
        service.evaluate_strategy(account.id, "rsi_reversion", RsiParams)
    assert repository.list_orders(account.id) == []
    assert repository.get_cursor(account.id, "rsi_reversion", "TEST:X") is None

    naive_service, naive_repository, _, _ = _service(
        tmp_path,
        db_name="naive.db",
        clock=MutableClock(datetime(2024, 1, 10, 12)),
    )
    naive_account = _account(naive_service)
    with pytest.raises(DomainError):
        naive_service.evaluate_strategy(naive_account.id, "rsi_reversion", RsiParams)
    assert naive_repository.list_orders(naive_account.id) == []
    assert naive_repository.get_cursor(
        naive_account.id, "rsi_reversion", "TEST:X"
    ) is None


def test_strategy_rejections_no_position_and_position_already_open(tmp_path, monkeypatch):
    monkeypatch.setitem(STRATEGIES, PaperScriptedStrategy.name, PaperScriptedStrategy)
    clock = MutableClock(NOW)
    service, repository, provider, clock = _service(
        tmp_path, bars=list(RSI_LONG_BARS), clock=clock
    )
    first = _account(service)
    no_position = service.evaluate_strategy(
        first.id, "paper_test_scripted", {"signal": "exit"}
    )
    assert len(no_position) == 1
    assert no_position[0].status is OrderStatus.REJECTED
    assert no_position[0].reason == "no_position"
    assert repository.list_orders(first.id)[-1].reason == "no_position"
    assert (
        repository.get_cursor(first.id, "paper_test_scripted", "TEST:X")
        == RSI_LONG_BARS[-1].open_time
    )

    second = _account(service)
    entered = service.evaluate_strategy(
        second.id, "paper_test_scripted", {"signal": "enter_long"}
    )
    assert len(entered) == 1
    assert entered[0].status is OrderStatus.FILLED
    assert entered[0].quantity == Decimal("95")

    provider.bars.append(_bar(11, "10"))
    clock.now = datetime(2024, 1, 12, 12, tzinfo=UTC)
    again = service.evaluate_strategy(
        second.id, "paper_test_scripted", {"signal": "enter_long"}
    )
    assert len(again) == 1
    rejected = again[0]
    assert rejected.status is OrderStatus.REJECTED
    assert rejected.reason == "position_already_open"
    assert rejected.quantity == Decimal("0")
    assert repository.list_orders(second.id)[-1].reason == "position_already_open"

    snapshot = service.snapshot(second.id)
    assert len(snapshot.positions) == 1
    assert snapshot.positions[0].quantity == Decimal("95")


def test_review_paper_portfolio_negative_pnl_and_healthy_snapshot():
    negative_position = PaperPosition(
        instrument_id="TEST:X",
        quantity=Decimal("20"),
        avg_price=Decimal("10"),
        market_price=Decimal("10"),
        market_value=Money(Decimal("200"), "BRL"),
        unrealized_pnl=Money(Decimal("-10"), "BRL"),
    )
    negative_snapshot = PaperSnapshot(
        account_id="acc-negative",
        base_currency="BRL",
        initial_cash=Money(Decimal("1000"), "BRL"),
        cash=Money(Decimal("700"), "BRL"),
        positions=[negative_position],
        orders=[],
        trades=[_trade("-10") for _ in range(5)],
        equity=Money(Decimal("900"), "BRL"),
        realized_pnl=Money(Decimal("-50"), "BRL"),
        unrealized_pnl=Money(Decimal("-10"), "BRL"),
        quote=_quote(),
    )
    negative_packet = review_paper_portfolio(negative_snapshot)
    negative_codes = {observation.code for observation in negative_packet.observations}
    assert negative_codes == {"negative_pnl", "journal_prompt"}
    negative_obs = next(
        observation
        for observation in negative_packet.observations
        if observation.code == "negative_pnl"
    )
    assert negative_obs.kind is ObservationKind.QUESTION
    assert negative_obs.evidence == {
        "realized_pnl": -50.0,
        "unrealized_pnl": -10.0,
        "total_pnl": -60.0,
    }

    healthy_position = PaperPosition(
        instrument_id="TEST:X",
        quantity=Decimal("20"),
        avg_price=Decimal("10"),
        market_price=Decimal("10"),
        market_value=Money(Decimal("200"), "BRL"),
        unrealized_pnl=Money(Decimal("20"), "BRL"),
    )
    healthy_snapshot = PaperSnapshot(
        account_id="acc-healthy",
        base_currency="BRL",
        initial_cash=Money(Decimal("1000"), "BRL"),
        cash=Money(Decimal("1000"), "BRL"),
        positions=[healthy_position],
        orders=[],
        trades=[_trade("10") for _ in range(5)],
        equity=Money(Decimal("1200"), "BRL"),
        realized_pnl=Money(Decimal("100"), "BRL"),
        unrealized_pnl=Money(Decimal("20"), "BRL"),
        quote=_quote(),
    )
    healthy_packet = review_paper_portfolio(healthy_snapshot)
    healthy_codes = {observation.code for observation in healthy_packet.observations}
    assert healthy_codes == {"journal_prompt"}
    assert healthy_packet.facts["trades"] == 5
    assert healthy_packet.facts["rejected_orders_count"] == 0
    assert healthy_packet.facts["positions"] == 1
    assert healthy_packet.facts["equity"] == 1200.0


# ---------------------------------------------------------------------------
# Broker extensions used by the service
# ---------------------------------------------------------------------------


def _costs(
    commission: str = "0",
    exchange_fees: str = "0",
    slippage: str = "0",
) -> CostBreakdown:
    commission_money = Money(Decimal(commission), "BRL")
    fees_money = Money(Decimal(exchange_fees), "BRL")
    slippage_money = Money(Decimal(slippage), "BRL")
    return CostBreakdown(
        commission=commission_money,
        exchange_fees=fees_money,
        slippage_cost=slippage_money,
        total=commission_money + fees_money + slippage_money,
    )


def test_broker_replay_fill_exact_accounting_and_idempotence():
    instrument = _instrument(
        "BVMF:X", calendar_name="BVMF", timezone="America/Sao_Paulo"
    )
    broker = BrokerSimulator(
        instrument,
        CostModel(
            model_id="fees",
            commission_fixed=Decimal("1"),
            slippage_bps=Decimal("10"),
            source="test-suite",
            effective_date=date(2024, 1, 1),
        ),
        get_calendar("BVMF"),
        Money(Decimal("100"), "BRL"),
    )
    # Saturday timestamp and notional above initial cash: replay must apply
    # the stored fill verbatim without session, cash or slippage checks.
    first = Fill(
        order_id="fill-1",
        instrument_id="BVMF:X",
        side=OrderSide.BUY,
        quantity=Decimal("10"),
        price=Decimal("12"),
        timestamp=datetime(2024, 1, 6, 15, tzinfo=UTC),
        costs=_costs("1"),
    )
    order = broker.replay_fill(
        first,
        reason="entry",
        stop_loss=Decimal("11"),
        take_profit=Decimal("15"),
    )
    assert order.order_id == "fill-1"
    assert order.status is OrderStatus.FILLED
    assert order.order_type is OrderType.MARKET
    assert order.created_at == first.timestamp
    assert order.avg_fill_price == Decimal("12")
    assert order.filled_quantity == Decimal("10")
    assert order.reason == "entry"
    assert order.stop_loss == Decimal("11")
    assert order.take_profit == Decimal("15")
    assert broker.cash == Money(Decimal("-21"), "BRL")
    assert broker.position is not None
    assert broker.position.quantity == Decimal("10")
    assert broker.position.stop_loss == Decimal("11")
    assert broker.position.take_profit == Decimal("15")
    assert broker.fills == [first]

    with pytest.raises(DomainError):
        broker.replay_fill(first)

    # Partial close attributes entry costs proportionally (half of 1 BRL).
    second = Fill(
        order_id="fill-2",
        instrument_id="BVMF:X",
        side=OrderSide.SELL,
        quantity=Decimal("5"),
        price=Decimal("14"),
        timestamp=datetime(2024, 1, 8, 15, tzinfo=UTC),
        costs=_costs("2"),
    )
    broker.replay_fill(second, reason="exit")
    assert broker.position is not None
    assert broker.position.quantity == Decimal("5")
    assert broker.position.entry_costs == Money(Decimal("0.5"), "BRL")
    trade = broker.trades[0]
    assert trade.gross_pnl == Money(Decimal("10"), "BRL")
    assert trade.costs == Money(Decimal("2.5"), "BRL")
    assert trade.pnl == Money(Decimal("7.5"), "BRL")
    assert trade.entry_reason == "entry"
    assert trade.exit_reason == "exit"


def test_broker_fill_open_order_validation_and_rejection_in_place():
    broker = BrokerSimulator(
        _instrument(), ZERO, get_calendar("24/7"), Money(Decimal("100"), "BRL")
    )
    with pytest.raises(DomainError):
        broker.fill_open_order("missing", Decimal("10"), NOW)

    pending = broker.place_limit_order(
        OrderSide.BUY, Decimal("1"), Decimal("9"), NOW, reason="entry", client_tag="tag"
    )
    assert pending.status is OrderStatus.PENDING
    filled = broker.fill_open_order(pending.order_id, Decimal("8"), NOW)
    assert filled.order_id == pending.order_id
    assert filled.status is OrderStatus.FILLED
    assert filled.order_type is OrderType.LIMIT
    assert filled.limit_price == Decimal("9")
    assert filled.avg_fill_price == Decimal("8")
    assert filled.reason == "entry"
    assert filled.client_tag == "tag"
    assert filled.created_at == NOW
    assert broker.orders == [filled]
    assert len(broker.fills) == 1
    assert broker.fills[0].order_id == pending.order_id
    with pytest.raises(DomainError):
        broker.fill_open_order(pending.order_id, Decimal("8"), NOW)

    rejected_pending = broker.place_limit_order(
        OrderSide.BUY, Decimal("100"), Decimal("9"), NOW
    )
    rejected = broker.fill_open_order(rejected_pending.order_id, Decimal("9"), NOW)
    assert rejected.order_id == rejected_pending.order_id
    assert rejected.status is OrderStatus.REJECTED
    assert rejected.reason == "insufficient_cash"
    assert rejected.limit_price == Decimal("9")
    assert broker.orders[-1] == rejected
    assert len(broker.fills) == 1
