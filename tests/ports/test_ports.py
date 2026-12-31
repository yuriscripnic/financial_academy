import inspect
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from marketlab.domain.instruments import AssetClass, Instrument
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    BarSeries,
    CorporateAction,
    DataProvenance,
    DelayStatus,
    Quote,
    Timeframe,
)
from marketlab.domain.money import FxRate
from marketlab.ports.market_data import (
    DataUnavailableError,
    FXRateProvider,
    InstrumentSummary,
    MacroDataProvider,
    MacroSeries,
    MacroSeriesPoint,
    MarketDataProvider,
    ProviderCapabilities,
    ProviderError,
    UnsupportedInstrumentError,
)


def test_provider_error_hierarchy() -> None:
    assert issubclass(ProviderError, Exception)
    assert issubclass(DataUnavailableError, ProviderError)
    assert issubclass(UnsupportedInstrumentError, ProviderError)


def _capabilities() -> ProviderCapabilities:
    return ProviderCapabilities(
        provider_id="fake",
        asset_classes=frozenset({AssetClass.STOCK}),
        timeframes=frozenset({Timeframe.D1}),
        markets=frozenset({"B3"}),
        supports_quotes=True,
        supports_corporate_actions=False,
    )


def test_capabilities_model_is_frozen_and_rejects_blank_provider() -> None:
    caps = _capabilities()
    with pytest.raises(ValidationError):
        caps.provider_id = "other"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        ProviderCapabilities(
            provider_id=" ",
            asset_classes=frozenset(),
            timeframes=frozenset(),
            markets=frozenset(),
            supports_quotes=False,
            supports_corporate_actions=False,
        )


def test_instrument_summary_validation() -> None:
    summary = InstrumentSummary(
        id="B3:PETR4",
        symbol="PETR4",
        name="Petrobras PN",
        asset_class=AssetClass.STOCK,
        venue_code="B3",
        quote_currency="BRL",
    )
    assert summary.id == "B3:PETR4"
    with pytest.raises(ValidationError):
        InstrumentSummary(
            id="not-an-id",
            symbol="PETR4",
            name="Petrobras PN",
            asset_class=AssetClass.STOCK,
            venue_code="B3",
            quote_currency="BRL",
        )
    with pytest.raises(ValidationError):
        InstrumentSummary(
            id="B3:PETR4",
            symbol="PETR4",
            name="Petrobras PN",
            asset_class=AssetClass.STOCK,
            venue_code="B3",
            quote_currency="brl",
        )
    with pytest.raises(ValidationError):
        InstrumentSummary(
            id="B3:PETR4",
            symbol=" ",
            name="Petrobras PN",
            asset_class=AssetClass.STOCK,
            venue_code="B3",
            quote_currency="BRL",
        )


def _provenance() -> DataProvenance:
    ts = datetime(2024, 1, 2, tzinfo=UTC)
    return DataProvenance(
        provider_id="bcb",
        fetched_at=ts,
        requested_start=ts,
        requested_end=ts,
        actual_start=ts,
        actual_end=ts,
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )


def test_macro_series_models() -> None:
    point = MacroSeriesPoint(date=date(2024, 1, 2), value=Decimal("0.05"))
    series = MacroSeries(
        series_id="12",
        name="CDI",
        points=[point],
        provenance=_provenance(),
    )
    assert series.points == [point]
    assert point.value == Decimal("0.05")
    with pytest.raises(ValidationError):
        MacroSeriesPoint(date=date(2024, 1, 2), value=Decimal("NaN"))
    with pytest.raises(ValidationError):
        MacroSeries(series_id=" ", name="CDI", points=[], provenance=_provenance())


class _FakeMarketDataProvider:
    provider_id = "fake"

    def capabilities(self) -> ProviderCapabilities:
        return _capabilities()

    def search_instruments(self, query: str) -> list[InstrumentSummary]:
        return []

    def get_instrument(self, instrument_id: str) -> Instrument | None:
        return None

    def get_bars(
        self,
        instrument_id: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
        adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
    ) -> BarSeries:
        raise DataUnavailableError("no data")

    def get_latest_quote(self, instrument_id: str) -> Quote:
        raise DataUnavailableError("no data")

    def get_corporate_actions(
        self, instrument_id: str, start: date, end: date
    ) -> list[CorporateAction]:
        return []


class _IncompleteProvider:
    provider_id = "incomplete"

    def capabilities(self) -> ProviderCapabilities:
        return _capabilities()


class _FakeMacroProvider:
    def get_series(self, series_id: str, start: date, end: date) -> MacroSeries:
        raise DataUnavailableError("no data")


class _FakeFxProvider:
    def get_rate(self, base: str, quote: str, as_of: datetime) -> FxRate:
        raise DataUnavailableError("no data")

    def supports_pair(self, base: str, quote: str) -> bool:
        return base == "USD" and quote == "BRL"


def test_market_data_provider_protocol_is_runtime_checkable() -> None:
    assert isinstance(_FakeMarketDataProvider(), MarketDataProvider)
    assert not isinstance(_IncompleteProvider(), MarketDataProvider)


def test_macro_and_fx_protocols_are_runtime_checkable() -> None:
    assert isinstance(_FakeMacroProvider(), MacroDataProvider)
    assert isinstance(_FakeFxProvider(), FXRateProvider)


def test_market_data_provider_get_bars_defaults_to_raw_adjustment() -> None:
    signature = inspect.signature(MarketDataProvider.get_bars)
    assert signature.parameters["adjustment"].default is AdjustmentPolicy.RAW

    provider = _FakeMarketDataProvider()
    assert isinstance(provider, MarketDataProvider)
    with pytest.raises(DataUnavailableError):
        provider.get_bars(
            "B3:PETR4",
            Timeframe.D1,
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 31, tzinfo=UTC),
        )
