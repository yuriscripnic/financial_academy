"""Namespace-based market data provider router.

Routes each instrument id ``NAMESPACE:SYMBOL`` to the provider registered for
``NAMESPACE`` (for example ``B3`` -> Yahoo Finance adapter, ``CRYPTO`` ->
Binance spot adapter). Unknown namespaces, missing separators and blank ids or
symbols fail with :class:`UnsupportedInstrumentError`; the router never guesses
a provider or fabricates data.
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
from marketlab.ports.market_data import (
    InstrumentSummary,
    MarketDataProvider,
    ProviderCapabilities,
    UnsupportedInstrumentError,
)


class ProviderRouter:
    """MarketDataProvider facade dispatching by instrument namespace."""

    provider_id = "router"

    def __init__(self, by_namespace: dict[str, MarketDataProvider]) -> None:
        self._by_namespace: dict[str, MarketDataProvider] = dict(by_namespace)

    def _provider_for(self, instrument_id: str) -> MarketDataProvider:
        if not isinstance(instrument_id, str) or not instrument_id.strip():
            raise UnsupportedInstrumentError("instrument id must not be blank")
        namespace, separator, symbol = instrument_id.partition(":")
        if not separator:
            raise UnsupportedInstrumentError(
                f"instrument id must be NAMESPACE:SYMBOL, got {instrument_id!r}"
            )
        if not namespace.strip() or not symbol.strip():
            raise UnsupportedInstrumentError(
                f"instrument id must contain a namespace and symbol, got {instrument_id!r}"
            )
        provider = self._by_namespace.get(namespace)
        if provider is None:
            raise UnsupportedInstrumentError(
                f"no market data provider registered for namespace {namespace!r} "
                f"(instrument {instrument_id!r})"
            )
        return provider

    def _unique_providers(self) -> list[MarketDataProvider]:
        seen: set[int] = set()
        providers: list[MarketDataProvider] = []
        for provider in self._by_namespace.values():
            if id(provider) in seen:
                continue
            seen.add(id(provider))
            providers.append(provider)
        return providers

    def capabilities(self) -> ProviderCapabilities:
        capabilities = [provider.capabilities() for provider in self._unique_providers()]
        return ProviderCapabilities(
            provider_id=self.provider_id,
            asset_classes=frozenset().union(
                *(caps.asset_classes for caps in capabilities)
            ),
            timeframes=frozenset().union(*(caps.timeframes for caps in capabilities)),
            markets=frozenset().union(*(caps.markets for caps in capabilities)),
            supports_quotes=any(caps.supports_quotes for caps in capabilities),
            supports_corporate_actions=any(
                caps.supports_corporate_actions for caps in capabilities
            ),
        )

    def search_instruments(self, query: str) -> list[InstrumentSummary]:
        results: list[InstrumentSummary] = []
        seen: set[str] = set()
        for provider in self._unique_providers():
            for summary in provider.search_instruments(query):
                if summary.id in seen:
                    continue
                seen.add(summary.id)
                results.append(summary)
        return results

    def get_instrument(self, instrument_id: str) -> Instrument | None:
        return self._provider_for(instrument_id).get_instrument(instrument_id)

    def get_bars(
        self,
        instrument_id: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
        adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
    ) -> BarSeries:
        return self._provider_for(instrument_id).get_bars(
            instrument_id, timeframe, start, end, adjustment
        )

    def get_latest_quote(self, instrument_id: str) -> Quote:
        return self._provider_for(instrument_id).get_latest_quote(instrument_id)

    def get_corporate_actions(
        self, instrument_id: str, start: date, end: date
    ) -> list[CorporateAction]:
        return self._provider_for(instrument_id).get_corporate_actions(
            instrument_id, start, end
        )
