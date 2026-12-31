"""Provider ports: stable interfaces between domain logic and data sources.

Adapters live under ``marketlab.providers`` and implement these protocols.
Providers must never fabricate data: missing instruments or empty ranges raise
:class:`DataUnavailableError` (or :class:`UnsupportedInstrumentError` for
mapped-symbol failures) instead of returning synthetic values.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, field_validator

from marketlab.domain.instruments import AssetClass, Instrument
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    BarSeries,
    CorporateAction,
    DataProvenance,
    Quote,
    Timeframe,
)
from marketlab.domain.money import FxRate

_INSTRUMENT_ID_PATTERN = re.compile(r"^[A-Z0-9_]+:[A-Z0-9._-]+$")
_CURRENCY_PATTERN = re.compile(r"^[A-Z]{2,10}$")


class ProviderError(Exception):
    """Base error raised by market data, macro and FX provider adapters."""


class DataUnavailableError(ProviderError):
    """Raised when a provider cannot return requested data."""


class UnsupportedInstrumentError(ProviderError):
    """Raised when an instrument or symbol is outside a provider's mapping."""


def _validate_non_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value


class ProviderCapabilities(BaseModel):
    """What a provider can serve; used to route requests without guessing."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider_id: str
    asset_classes: frozenset[AssetClass]
    timeframes: frozenset[Timeframe]
    markets: frozenset[str]
    supports_quotes: bool
    supports_corporate_actions: bool

    @field_validator("provider_id")
    @classmethod
    def _check_provider_id(cls, value: str) -> str:
        return _validate_non_blank(value)

    @field_validator("markets")
    @classmethod
    def _check_markets(cls, value: frozenset[str]) -> frozenset[str]:
        for market in value:
            _validate_non_blank(market)
        return value


class InstrumentSummary(BaseModel):
    """Provider search result: enough to identify an instrument, not its spec."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    symbol: str
    name: str
    asset_class: AssetClass
    venue_code: str
    quote_currency: str

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if _INSTRUMENT_ID_PATTERN.fullmatch(value) is None:
            raise ValueError(
                f"instrument id must match {_INSTRUMENT_ID_PATTERN.pattern!r}, got {value!r}"
            )
        return value

    @field_validator("symbol", "name", "venue_code")
    @classmethod
    def _check_non_blank(cls, value: str) -> str:
        return _validate_non_blank(value)

    @field_validator("quote_currency")
    @classmethod
    def _check_quote_currency(cls, value: str) -> str:
        if _CURRENCY_PATTERN.fullmatch(value) is None:
            raise ValueError(f"currency code must be 2-10 uppercase ASCII letters, got {value!r}")
        return value


@runtime_checkable
class MarketDataProvider(Protocol):
    """Port for OHLCV, quotes, instrument metadata and corporate actions."""

    provider_id: str

    def capabilities(self) -> ProviderCapabilities: ...

    def search_instruments(self, query: str) -> list[InstrumentSummary]: ...

    def get_instrument(self, instrument_id: str) -> Instrument | None: ...

    def get_bars(
        self,
        instrument_id: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
        adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
    ) -> BarSeries: ...

    def get_latest_quote(self, instrument_id: str) -> Quote: ...

    def get_corporate_actions(
        self, instrument_id: str, start: date, end: date
    ) -> list[CorporateAction]: ...


class MacroSeriesPoint(BaseModel):
    """A single observed value of a macroeconomic series on a calendar date."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    date: date
    value: Decimal

    @field_validator("value")
    @classmethod
    def _check_value(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError(f"macro value must be finite, got {value!r}")
        return value


class MacroSeries(BaseModel):
    """A sourced macroeconomic series with its provenance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    series_id: str
    name: str
    points: list[MacroSeriesPoint]
    provenance: DataProvenance

    @field_validator("series_id", "name")
    @classmethod
    def _check_non_blank(cls, value: str) -> str:
        return _validate_non_blank(value)


@runtime_checkable
class MacroDataProvider(Protocol):
    """Port for benchmark macro series such as CDI, Selic and IPCA."""

    def get_series(self, series_id: str, start: date, end: date) -> MacroSeries: ...


@runtime_checkable
class FXRateProvider(Protocol):
    """Port for sourced FX rates."""

    def get_rate(self, base: str, quote: str, as_of: datetime) -> FxRate: ...

    def supports_pair(self, base: str, quote: str) -> bool: ...
