"""Application ports consumed by domain services and implemented by adapters."""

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

__all__ = [
    "DataUnavailableError",
    "FXRateProvider",
    "InstrumentSummary",
    "MacroDataProvider",
    "MacroSeries",
    "MacroSeriesPoint",
    "MarketDataProvider",
    "ProviderCapabilities",
    "ProviderError",
    "UnsupportedInstrumentError",
]
