"""Tests for the namespace-dispatching market data provider router."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from marketlab.domain.instruments import AssetClass
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    Bar,
    BarSeries,
    CorporateAction,
    CorporateActionType,
    DataProvenance,
    DelayStatus,
    Quote,
    Timeframe,
)
from marketlab.ports.market_data import (
    InstrumentSummary,
    MarketDataProvider,
    ProviderCapabilities,
    UnsupportedInstrumentError,
)
from marketlab.providers.router import ProviderRouter

_NOW = datetime(2024, 1, 2, 13, tzinfo=UTC)


def _provenance(provider_id: str = "fake") -> DataProvenance:
    return DataProvenance(
        provider_id=provider_id,
        fetched_at=_NOW,
        requested_start=datetime(2024, 1, 1, tzinfo=UTC),
        requested_end=datetime(2024, 1, 5, tzinfo=UTC),
        actual_start=_NOW,
        actual_end=_NOW,
        timezone="UTC",
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )


def _series(instrument_id: str = "B3:PETR4", provider_id: str = "fake") -> BarSeries:
    bar = Bar(
        instrument_id=instrument_id,
        timeframe=Timeframe.D1,
        open_time=_NOW,
        open=Decimal("10"),
        high=Decimal("11"),
        low=Decimal("9"),
        close=Decimal("10.5"),
        volume=Decimal("100"),
    )
    return BarSeries(
        instrument_id=instrument_id,
        timeframe=Timeframe.D1,
        bars=(bar,),
        provenance=_provenance(provider_id),
    )


class FakeProvider:
    """Minimal scripted provider recording calls."""

    def __init__(
        self,
        provider_id: str,
        *,
        caps: ProviderCapabilities | None = None,
        search_results: list[InstrumentSummary] | None = None,
        instrument: Any = None,
    ) -> None:
        self.provider_id = provider_id
        self._caps = caps or ProviderCapabilities(
            provider_id=provider_id,
            asset_classes=frozenset({AssetClass.STOCK}),
            timeframes=frozenset({Timeframe.D1}),
            markets=frozenset({"B3"}),
            supports_quotes=False,
            supports_corporate_actions=False,
        )
        self.search_results = search_results or []
        self.instrument = instrument
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.searches: list[str] = []
        self.capabilities_calls = 0

    def capabilities(self) -> ProviderCapabilities:
        self.capabilities_calls += 1
        return self._caps

    def search_instruments(self, query: str) -> list[InstrumentSummary]:
        self.searches.append(query)
        return list(self.search_results)

    def get_instrument(self, instrument_id: str) -> Any:
        self.calls.append(("get_instrument", (instrument_id,)))
        return self.instrument

    def get_bars(
        self,
        instrument_id: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
        adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
    ) -> BarSeries:
        self.calls.append(("get_bars", (instrument_id, timeframe, start, end, adjustment)))
        return _series(instrument_id, self.provider_id)

    def get_latest_quote(self, instrument_id: str) -> Quote:
        self.calls.append(("get_latest_quote", (instrument_id,)))
        return Quote(
            instrument_id=instrument_id,
            price=Decimal("10.5"),
            timestamp=_NOW,
            provider_id=self.provider_id,
            delay_status=DelayStatus.DELAYED,
        )

    def get_corporate_actions(
        self, instrument_id: str, start: date, end: date
    ) -> list[CorporateAction]:
        self.calls.append(("get_corporate_actions", (instrument_id, start, end)))
        return [
            CorporateAction(
                id="div-1",
                instrument_id=instrument_id,
                action_type=CorporateActionType.DIVIDEND,
                ex_date=date(2024, 1, 3),
                value=Decimal("0.5"),
                currency="BRL",
                source=self.provider_id,
            )
        ]


# Brief test (verbatim; timezone.utc -> UTC for ruff UP017)
def test_router_dispatches_by_namespace_and_rejects_unknown():
    class P:
        provider_id = "p"

    r = ProviderRouter({"B3": P()})
    assert r._provider_for("B3:PETR4").provider_id == "p"
    with pytest.raises(UnsupportedInstrumentError):
        r._provider_for("BINANCE:BTCUSDT")


def test_router_rejects_missing_namespace_blank_ids_and_blank_symbols():
    r = ProviderRouter({"B3": FakeProvider("p")})
    for bad in ("", "   ", "PETR4", "B3:", "B3:   ", ":PETR4", "x", " b3:PETR4"):
        with pytest.raises(UnsupportedInstrumentError):
            r._provider_for(bad)


def test_router_is_market_data_provider_and_provider_id():
    r = ProviderRouter({"B3": FakeProvider("p")})
    assert r.provider_id == "router"
    assert isinstance(r, MarketDataProvider)


def test_router_dispatches_all_methods_with_arguments():
    p = FakeProvider("p")
    r = ProviderRouter({"B3": p})
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = datetime(2024, 1, 5, tzinfo=UTC)

    series = r.get_bars("B3:PETR4", Timeframe.D1, start, end, AdjustmentPolicy.SPLIT)
    assert series.provenance.provider_id == "p"
    assert p.calls[-1] == (
        "get_bars",
        ("B3:PETR4", Timeframe.D1, start, end, AdjustmentPolicy.SPLIT),
    )

    quote = r.get_latest_quote("B3:PETR4")
    assert quote.provider_id == "p"
    assert p.calls[-1] == ("get_latest_quote", ("B3:PETR4",))

    actions = r.get_corporate_actions("B3:PETR4", date(2024, 1, 1), date(2024, 1, 5))
    assert [action.id for action in actions] == ["div-1"]
    assert p.calls[-1] == (
        "get_corporate_actions",
        ("B3:PETR4", date(2024, 1, 1), date(2024, 1, 5)),
    )

    sentinel = object()
    p.instrument = sentinel
    assert r.get_instrument("B3:PETR4") is sentinel
    assert p.calls[-1] == ("get_instrument", ("B3:PETR4",))

    r.get_bars("B3:PETR4", Timeframe.D1, start, end)
    assert p.calls[-1][1][-1] is AdjustmentPolicy.RAW


def test_router_dispatches_get_instrument_to_unknown_namespace_raises():
    r = ProviderRouter({"B3": FakeProvider("p")})
    with pytest.raises(UnsupportedInstrumentError):
        r.get_instrument("CRYPTO:BTCUSDT")


def test_router_get_instrument_returns_none_from_delegate():
    p = FakeProvider("p", instrument=None)
    r = ProviderRouter({"B3": p})
    assert r.get_instrument("B3:UNKNOWN") is None


def test_router_search_concatenates_and_deduplicates_by_id():
    first = InstrumentSummary(
        id="B3:PETR4",
        symbol="PETR4",
        name="Petrobras PN",
        asset_class=AssetClass.STOCK,
        venue_code="B3",
        quote_currency="BRL",
    )
    second = InstrumentSummary(
        id="NASDAQ:AAPL",
        symbol="AAPL",
        name="Apple",
        asset_class=AssetClass.STOCK,
        venue_code="NASDAQ",
        quote_currency="USD",
    )
    p1 = FakeProvider("p1", search_results=[first, second])
    p2 = FakeProvider("p2", search_results=[first])
    r = ProviderRouter({"B3": p1, "NASDAQ": p2})

    results = r.search_instruments("petr")
    assert [item.id for item in results] == ["B3:PETR4", "NASDAQ:AAPL"]
    assert p1.searches == ["petr"] and p2.searches == ["petr"]


def test_router_capabilities_aggregate_unions_and_flags():
    caps1 = ProviderCapabilities(
        provider_id="p1",
        asset_classes=frozenset({AssetClass.STOCK}),
        timeframes=frozenset({Timeframe.D1}),
        markets=frozenset({"B3"}),
        supports_quotes=False,
        supports_corporate_actions=True,
    )
    caps2 = ProviderCapabilities(
        provider_id="p2",
        asset_classes=frozenset({AssetClass.CRYPTO}),
        timeframes=frozenset({Timeframe.H1, Timeframe.D1}),
        markets=frozenset({"crypto"}),
        supports_quotes=True,
        supports_corporate_actions=False,
    )
    r = ProviderRouter(
        {
            "B3": FakeProvider("p1", caps=caps1),
            "CRYPTO": FakeProvider("p2", caps=caps2),
        }
    )
    caps = r.capabilities()
    assert caps.provider_id == "router"
    assert caps.asset_classes == frozenset({AssetClass.STOCK, AssetClass.CRYPTO})
    assert caps.timeframes == frozenset({Timeframe.D1, Timeframe.H1})
    assert caps.markets == frozenset({"B3", "crypto"})
    assert caps.supports_quotes is True
    assert caps.supports_corporate_actions is True


def test_router_empty_provider_map_capabilities():
    caps = ProviderRouter({}).capabilities()
    assert caps.provider_id == "router"
    assert caps.asset_classes == frozenset()
    assert caps.timeframes == frozenset()
    assert caps.markets == frozenset()
    assert caps.supports_quotes is False
    assert caps.supports_corporate_actions is False
    assert ProviderRouter({}).search_instruments("x") == []


def test_router_deduplicates_shared_delegate_for_search_and_capabilities():
    summary = InstrumentSummary(
        id="B3:PETR4",
        symbol="PETR4",
        name="Petrobras PN",
        asset_class=AssetClass.STOCK,
        venue_code="B3",
        quote_currency="BRL",
    )
    shared = FakeProvider("shared", search_results=[summary])
    r = ProviderRouter({"B3": shared, "NASDAQ": shared, "NYSE": shared})

    results = r.search_instruments("petr")
    assert [item.id for item in results] == ["B3:PETR4"]
    assert shared.searches == ["petr"]

    caps = r.capabilities()
    assert caps.provider_id == "router"
    assert shared.capabilities_calls == 1
