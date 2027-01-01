"""Caching wrapper around any :class:`MarketDataProvider`.

``get_bars`` first consults a :class:`ParquetBarStore` keyed by the inner
provider id, instrument, timeframe and adjustment policy. A cached series is
served (with ``provenance.served_from_cache=True``) only when its recorded
``actual_start <= start`` and ``actual_end >= end``; otherwise the request is
forwarded to the inner provider, and a non-empty response is written back to
the store. Empty responses are not cached so later calls can retry.

All other methods delegate unchanged to the inner provider.
"""

from __future__ import annotations

from datetime import date, datetime

from marketlab.domain.instruments import Instrument
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    BarSeries,
    CorporateAction,
    Quote,
    Timeframe,
)
from marketlab.ports.market_data import InstrumentSummary, MarketDataProvider, ProviderCapabilities
from marketlab.storage.bar_store import ParquetBarStore


def _covers(series: BarSeries, start: datetime, end: datetime) -> bool:
    actual_start = series.provenance.actual_start
    actual_end = series.provenance.actual_end
    return (
        actual_start is not None
        and actual_end is not None
        and actual_start <= start
        and actual_end >= end
    )


class CachedMarketDataProvider:
    """Market data provider that caches bar requests in a Parquet lake."""

    def __init__(self, inner: MarketDataProvider, store: ParquetBarStore) -> None:
        self._inner = inner
        self._store = store

    @property
    def provider_id(self) -> str:
        return self._inner.provider_id

    def capabilities(self) -> ProviderCapabilities:
        return self._inner.capabilities()

    def search_instruments(self, query: str) -> list[InstrumentSummary]:
        return self._inner.search_instruments(query)

    def get_instrument(self, instrument_id: str) -> Instrument | None:
        return self._inner.get_instrument(instrument_id)

    def get_bars(
        self,
        instrument_id: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
        adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
    ) -> BarSeries:
        cached = self._store.read(
            self.provider_id, instrument_id, timeframe, adjustment, start, end
        )
        if cached is not None and _covers(cached, start, end):
            return cached.model_copy(
                update={
                    "provenance": cached.provenance.model_copy(
                        update={"served_from_cache": True}
                    )
                }
            )
        series = self._inner.get_bars(instrument_id, timeframe, start, end, adjustment)
        if series.bars:
            self._store.write(series)
        return series

    def get_latest_quote(self, instrument_id: str) -> Quote:
        return self._inner.get_latest_quote(instrument_id)

    def get_corporate_actions(
        self, instrument_id: str, start: date, end: date
    ) -> list[CorporateAction]:
        return self._inner.get_corporate_actions(instrument_id, start, end)
