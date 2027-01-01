"""Tests for the caching market data provider wrapper."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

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
    DataUnavailableError,
    InstrumentSummary,
    MarketDataProvider,
    ProviderCapabilities,
)
from marketlab.providers.cached import CachedMarketDataProvider
from marketlab.storage.bar_store import ParquetBarStore

_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 1, 5, tzinfo=UTC)
_T = datetime(2024, 1, 3, 13, tzinfo=UTC)


def _make_series(
    provider_id: str = "fake",
    instrument_id: str = "B3:PETR4",
    timeframe: Timeframe = Timeframe.D1,
    adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
    start: datetime = _START,
    end: datetime = _END,
    close: str = "10.5",
    with_bars: bool = True,
) -> BarSeries:
    bars: tuple[Bar, ...] = ()
    if with_bars:
        bars = (
            Bar(
                instrument_id=instrument_id,
                timeframe=timeframe,
                open_time=_T,
                open=Decimal("10.1234567890"),
                high=Decimal("11"),
                low=Decimal("9"),
                close=Decimal(close),
                volume=Decimal("100.5"),
            ),
        )
    provenance = DataProvenance(
        provider_id=provider_id,
        fetched_at=_T,
        requested_start=start,
        requested_end=end,
        actual_start=start,
        actual_end=end,
        delay_status=DelayStatus.DELAYED,
        adjustment=adjustment,
    )
    return BarSeries(
        instrument_id=instrument_id, timeframe=timeframe, bars=bars, provenance=provenance
    )


class FakeProvider:
    def __init__(self, provider_id: str = "fake") -> None:
        self.provider_id = provider_id
        self.bar_calls: list[tuple[str, Timeframe, datetime, datetime, AdjustmentPolicy]] = []
        self.delegated: list[tuple[str, tuple[object, ...]]] = []
        self.fail_with: Exception | None = None
        self.with_bars = True
        self.close = "10.5"
        self.capabilities_result = ProviderCapabilities(
            provider_id=provider_id,
            asset_classes=frozenset({AssetClass.STOCK}),
            timeframes=frozenset({Timeframe.D1}),
            markets=frozenset({"B3"}),
            supports_quotes=True,
            supports_corporate_actions=True,
        )
        self.summary = InstrumentSummary(
            id="B3:PETR4",
            symbol="PETR4",
            name="Petrobras PN",
            asset_class=AssetClass.STOCK,
            venue_code="B3",
            quote_currency="BRL",
        )
        self.instrument = object()
        self.quote = Quote(
            instrument_id="B3:PETR4",
            price=Decimal("10.5"),
            timestamp=_T,
            provider_id=provider_id,
            delay_status=DelayStatus.DELAYED,
        )
        self.action = CorporateAction(
            id="a1",
            instrument_id="B3:PETR4",
            action_type=CorporateActionType.DIVIDEND,
            ex_date=date(2024, 1, 2),
            value=Decimal("0.5"),
            currency="BRL",
            source="test",
        )

    def capabilities(self) -> ProviderCapabilities:
        self.delegated.append(("capabilities", ()))
        return self.capabilities_result
    def search_instruments(self, query: str) -> list[InstrumentSummary]:
        self.delegated.append(("search_instruments", (query,)))
        return [self.summary]

    def get_instrument(self, instrument_id: str) -> object:
        self.delegated.append(("get_instrument", (instrument_id,)))
        return self.instrument

    def get_bars(
        self,
        instrument_id: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
        adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
    ) -> BarSeries:
        self.bar_calls.append((instrument_id, timeframe, start, end, adjustment))
        if self.fail_with is not None:
            raise self.fail_with
        return _make_series(
            provider_id=self.provider_id,
            instrument_id=instrument_id,
            timeframe=timeframe,
            adjustment=adjustment,
            start=start,
            end=end,
            close=self.close,
            with_bars=self.with_bars,
        )

    def get_latest_quote(self, instrument_id: str) -> Quote:
        self.delegated.append(("get_latest_quote", (instrument_id,)))
        return self.quote

    def get_corporate_actions(
        self, instrument_id: str, start: date, end: date
    ) -> list[CorporateAction]:
        self.delegated.append(("get_corporate_actions", (instrument_id, start, end)))
        return [self.action]


# ---------------------------------------------------------------------------
# Cache hit / miss behaviour
# ---------------------------------------------------------------------------


def test_cached_provider_calls_inner_once_and_marks_cache_hit(tmp_path: Path):
    inner = FakeProvider()
    store = ParquetBarStore(tmp_path)
    cached = CachedMarketDataProvider(inner, store)
    assert isinstance(cached, MarketDataProvider)
    assert cached.provider_id == "fake"

    first = cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END)
    assert first.provenance.served_from_cache is False
    assert inner.bar_calls == [
        ("B3:PETR4", Timeframe.D1, _START, _END, AdjustmentPolicy.RAW)
    ]
    assert (tmp_path / "fake" / "B3" / "PETR4" / "1d" / "raw" / "bars.parquet").is_file()

    second = cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END)
    assert second.provenance.served_from_cache is True
    assert len(inner.bar_calls) == 1
    assert second.provenance == first.provenance.model_copy(update={"served_from_cache": True})
    assert second.bars == first.bars
    assert second.instrument_id == first.instrument_id
    assert second.timeframe == first.timeframe


def test_narrower_request_within_cached_coverage_is_a_hit(tmp_path: Path):
    inner = FakeProvider()
    cached = CachedMarketDataProvider(inner, ParquetBarStore(tmp_path))
    cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END)
    narrow = cached.get_bars(
        "B3:PETR4",
        Timeframe.D1,
        _START + timedelta(days=1),
        _END - timedelta(days=1),
    )
    assert narrow.provenance.served_from_cache is True
    assert len(narrow.bars) == 1
    assert len(inner.bar_calls) == 1
def test_refetches_and_overwrites_when_cached_range_does_not_cover_request(tmp_path: Path):
    inner = FakeProvider()
    store = ParquetBarStore(tmp_path)
    cached = CachedMarketDataProvider(inner, store)
    cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END)

    wider_start = _START - timedelta(days=1)
    wider_end = _END + timedelta(days=5)
    second = cached.get_bars("B3:PETR4", Timeframe.D1, wider_start, wider_end)
    assert len(inner.bar_calls) == 2
    assert second.provenance.served_from_cache is False
    assert second.provenance.actual_start == wider_start
    assert second.provenance.actual_end == wider_end

    stored = store.read(
        "fake", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, wider_start, wider_end
    )
    assert stored is not None
    assert stored.provenance.actual_start == wider_start
    assert stored.provenance.actual_end == wider_end

    third = cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END)
    fourth = cached.get_bars("B3:PETR4", Timeframe.D1, wider_start, wider_end)
    assert third.provenance.served_from_cache is True
    assert fourth.provenance.served_from_cache is True
    assert len(inner.bar_calls) == 2


def test_adjustment_policies_use_separate_cache_entries(tmp_path: Path):
    inner = FakeProvider()
    cached = CachedMarketDataProvider(inner, ParquetBarStore(tmp_path))

    raw = cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END)
    split = cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END, AdjustmentPolicy.SPLIT)
    assert raw.provenance.adjustment is AdjustmentPolicy.RAW
    assert split.provenance.adjustment is AdjustmentPolicy.SPLIT
    assert len(inner.bar_calls) == 2
    assert inner.bar_calls[1][4] is AdjustmentPolicy.SPLIT

    raw_again = cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END)
    split_again = cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END, AdjustmentPolicy.SPLIT)
    assert raw_again.provenance.served_from_cache is True
    assert split_again.provenance.served_from_cache is True
    assert len(inner.bar_calls) == 2
    assert (tmp_path / "fake" / "B3" / "PETR4" / "1d" / "raw" / "bars.parquet").is_file()
    assert (tmp_path / "fake" / "B3" / "PETR4" / "1d" / "split" / "bars.parquet").is_file()


def test_cache_uses_inner_provider_id_in_layout(tmp_path: Path):
    inner = FakeProvider(provider_id="yahoo")
    cached = CachedMarketDataProvider(inner, ParquetBarStore(tmp_path))
    cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END)
    assert (tmp_path / "yahoo" / "B3" / "PETR4" / "1d" / "raw" / "bars.parquet").is_file()


def test_empty_series_is_not_written_to_cache(tmp_path: Path):
    inner = FakeProvider()
    inner.with_bars = False
    store = ParquetBarStore(tmp_path)
    cached = CachedMarketDataProvider(inner, store)

    first = cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END)
    assert first.bars == ()
    assert (
        store.read("fake", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END) is None
    )
    cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END)
    assert len(inner.bar_calls) == 2


def test_inner_error_propagates_and_writes_nothing(tmp_path: Path):
    inner = FakeProvider()
    inner.fail_with = DataUnavailableError("no data")
    cached = CachedMarketDataProvider(inner, ParquetBarStore(tmp_path))
    with pytest.raises(DataUnavailableError):
        cached.get_bars("B3:PETR4", Timeframe.D1, _START, _END)
    assert not list(tmp_path.rglob("bars.parquet"))


def test_other_methods_delegate_to_inner(tmp_path: Path):
    inner = FakeProvider()
    cached = CachedMarketDataProvider(inner, ParquetBarStore(tmp_path))

    assert cached.capabilities() is inner.capabilities_result
    assert cached.search_instruments("petr") == [inner.summary]
    assert cached.get_instrument("B3:PETR4") is inner.instrument
    assert cached.get_latest_quote("B3:PETR4") is inner.quote
    actions = cached.get_corporate_actions("B3:PETR4", date(2024, 1, 1), date(2024, 1, 5))
    assert actions == [inner.action]
    assert inner.delegated == [
        ("capabilities", ()),
        ("search_instruments", ("petr",)),
        ("get_instrument", ("B3:PETR4",)),
        ("get_latest_quote", ("B3:PETR4",)),
        ("get_corporate_actions", ("B3:PETR4", date(2024, 1, 1), date(2024, 1, 5))),
    ]


