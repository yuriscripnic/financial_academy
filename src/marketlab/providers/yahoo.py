"""Yahoo Finance market data provider adapter.

Wraps the ``yfinance`` package behind the small injectable
:class:`YahooDataClient` protocol so the provider is testable without network
access and provider-specific quirks stay in this module.

Decisions and limitations:

* Bars are returned raw (``auto_adjust=False``); other adjustment policies
  raise :class:`ProviderError` rather than approximating Yahoo's adjustments.
* ``H4`` has no native Yahoo interval and is rejected with
  :class:`ProviderError`.
* History OHLCV cells are coerced to numbers; rows with missing or
  non-numeric values are dropped, and an empty/all-invalid result raises
  :class:`DataUnavailableError`.
* History timestamps are converted to UTC. Naive indices are interpreted in
  the instrument venue's timezone (from the venue table) and then converted.
* Corporate action ``ex_date`` values use the timestamp's venue-local calendar
  date, and only actions within the inclusive ``[start, end]`` range are
  returned.
* Quotes are marked ``DELAYED`` because Yahoo Finance is not a real-time feed.
* Instrument metadata is built from the static venue table only; names use the
  ticker symbol and unknown namespaces/symbols return ``None``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Protocol, runtime_checkable
from zoneinfo import ZoneInfo

import pandas as pd

from marketlab.domain.instruments import AssetClass, Instrument, InstrumentSpec, Venue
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
from marketlab.domain.quality import validate_bars
from marketlab.ports.market_data import (
    DataUnavailableError,
    InstrumentSummary,
    ProviderCapabilities,
    ProviderError,
    UnsupportedInstrumentError,
)
from marketlab.providers.symbols import YahooSymbolMapper

_OHLCV_COLUMNS = ("Open", "High", "Low", "Close", "Volume")

_TIMEFRAME_INTERVALS: dict[Timeframe, str] = {
    Timeframe.M1: "1m",
    Timeframe.M5: "5m",
    Timeframe.M15: "15m",
    Timeframe.M30: "30m",
    Timeframe.H1: "1h",
    Timeframe.D1: "1d",
    Timeframe.W1: "1wk",
    Timeframe.MN1: "1mo",
}


@runtime_checkable
class YahooDataClient(Protocol):
    """Minimal data client consumed by :class:`YahooFinanceProvider`."""

    def history(
        self, symbol: str, start: datetime, end: datetime, interval: str
    ) -> pd.DataFrame: ...

    def fast_info_last_price(self, symbol: str) -> tuple[float, datetime | None]: ...

    def search(self, query: str) -> list[dict[str, Any]]: ...


class YFinanceClient:
    """Default :class:`YahooDataClient` adapter backed by ``yfinance``.

    ``yfinance`` is imported lazily inside each method so constructing the
    provider never performs network access or import-time side effects.
    ``yfinance``'s fast-info API exposes no reliable quote timestamp, so the
    provider falls back to the fetch time. Backend and network exceptions are
    translated into :class:`ProviderError` / :class:`DataUnavailableError`
    with the symbol or query for context.
    """

    def history(
        self, symbol: str, start: datetime, end: datetime, interval: str
    ) -> pd.DataFrame:
        import yfinance as yf  # type: ignore[import-untyped]

        try:
            ticker = yf.Ticker(symbol)
            frame: pd.DataFrame = ticker.history(
                start=start,
                end=end,
                interval=interval,
                auto_adjust=False,
                actions=True,
            )
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(
                f"Yahoo Finance history request failed for {symbol!r}"
            ) from exc
        return frame

    def fast_info_last_price(self, symbol: str) -> tuple[float, datetime | None]:
        import yfinance as yf

        try:
            last_price = yf.Ticker(symbol).fast_info.last_price
            if last_price is None:
                return (float("nan"), None)
            return (float(last_price), None)
        except ProviderError:
            raise
        except Exception as exc:
            raise DataUnavailableError(
                f"Yahoo Finance latest quote unavailable for {symbol!r}"
            ) from exc

    def search(self, query: str) -> list[dict[str, Any]]:
        import yfinance as yf

        try:
            quotes: list[dict[str, Any]] = list(yf.Search(query).quotes)
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(
                f"Yahoo Finance search failed for {query!r}"
            ) from exc
        return quotes


@dataclass(frozen=True)
class _VenueInfo:
    venue: Venue
    quote_currency: str


_VENUES: dict[str, _VenueInfo] = {
    "B3": _VenueInfo(
        Venue(code="B3", name="B3", timezone="America/Sao_Paulo", calendar_name="BVMF"),
        "BRL",
    ),
    "NASDAQ": _VenueInfo(
        Venue(code="XNYS", name="NASDAQ", timezone="America/New_York", calendar_name="XNYS"),
        "USD",
    ),
    "NYSE": _VenueInfo(
        Venue(code="XNYS", name="NYSE", timezone="America/New_York", calendar_name="XNYS"),
        "USD",
    ),
    "XETR": _VenueInfo(
        Venue(code="XETR", name="XETR", timezone="Europe/Berlin", calendar_name="XETR"),
        "EUR",
    ),
    "XPAR": _VenueInfo(
        Venue(code="XPAR", name="XPAR", timezone="Europe/Paris", calendar_name="XPAR"),
        "EUR",
    ),
    "XLON": _VenueInfo(
        Venue(code="XLON", name="XLON", timezone="Europe/London", calendar_name="XLON"),
        "GBP",
    ),
    "XTKS": _VenueInfo(
        Venue(code="XTKS", name="XTKS", timezone="Asia/Tokyo", calendar_name="XTKS"),
        "JPY",
    ),
    "XHKG": _VenueInfo(
        Venue(code="XHKG", name="XHKG", timezone="Asia/Hong_Kong", calendar_name="XHKG"),
        "HKD",
    ),
}


def _venue_local_index(index: pd.Index, venue_timezone: str) -> pd.DatetimeIndex:
    if not isinstance(index, pd.DatetimeIndex):
        raise ProviderError("Yahoo history index must contain datetimes")
    if index.tz is None:
        return index.tz_localize(ZoneInfo(venue_timezone))
    return index


# Yahoo returns prices as floats (e.g. 23.540000915527344). Quantize parsed
# numbers to 8 decimal places (ROUND_HALF_UP) so downstream Decimal storage
# (Parquet decimal128(28, 10), SQLite text, broker accounting) receives clean,
# deterministic values without floating-point representation noise.
_PRICE_SCALE = Decimal("0.00000001")


def _to_decimal(raw: object) -> Decimal:
    return Decimal(str(raw)).quantize(_PRICE_SCALE, rounding=ROUND_HALF_UP)


def _positive_decimal(raw: object) -> Decimal | None:
    if raw is None or pd.isna(raw):
        return None
    try:
        value = _to_decimal(raw)
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0:
        return None
    return value


def _search_asset_class(quote_type: object) -> AssetClass:
    if isinstance(quote_type, str) and quote_type.strip().upper() == "ETF":
        return AssetClass.ETF
    return AssetClass.STOCK


class YahooFinanceProvider:
    """Yahoo Finance implementation of the ``MarketDataProvider`` port."""

    provider_id = "yahoo"

    def __init__(self, client: YahooDataClient | None = None) -> None:
        self._client: YahooDataClient = client if client is not None else YFinanceClient()
        self._mapper = YahooSymbolMapper()

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self.provider_id,
            asset_classes=frozenset(
                {
                    AssetClass.STOCK,
                    AssetClass.ETF,
                    AssetClass.BDR,
                    AssetClass.FII,
                    AssetClass.INDEX,
                }
            ),
            timeframes=frozenset(_TIMEFRAME_INTERVALS),
            markets=frozenset({"B3", "US", "EU", "Asia"}),
            supports_quotes=True,
            supports_corporate_actions=True,
        )

    def search_instruments(self, query: str) -> list[InstrumentSummary]:
        summaries: list[InstrumentSummary] = []
        seen: set[str] = set()
        for item in self._client.search(query):
            if not isinstance(item, dict):
                continue
            symbol = item.get("symbol")
            if not isinstance(symbol, str) or not symbol:
                continue
            try:
                canonical = self._mapper.to_canonical(symbol)
            except UnsupportedInstrumentError:
                continue
            if canonical in seen:
                continue
            venue_name, canonical_symbol = canonical.split(":", 1)
            info = _VENUES[venue_name]
            name = item.get("longname") or item.get("shortname")
            if not isinstance(name, str) or not name.strip():
                name = canonical_symbol
            summaries.append(
                InstrumentSummary(
                    id=canonical,
                    symbol=canonical_symbol,
                    name=name,
                    asset_class=_search_asset_class(item.get("quoteType")),
                    venue_code=info.venue.code,
                    quote_currency=info.quote_currency,
                )
            )
            seen.add(canonical)
        return summaries

    def get_instrument(self, instrument_id: str) -> Instrument | None:
        try:
            self._mapper.to_provider(instrument_id)
        except UnsupportedInstrumentError:
            return None
        venue_name, symbol = instrument_id.split(":", 1)
        info = _VENUES.get(venue_name)
        if info is None:
            return None
        return Instrument(
            id=instrument_id,
            symbol=symbol,
            name=symbol,
            asset_class=AssetClass.STOCK,
            venue=info.venue,
            quote_currency=info.quote_currency,
            spec=InstrumentSpec(is_fractional=False),
            providers=(self.provider_id,),
        )

    def get_bars(
        self,
        instrument_id: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
        adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
    ) -> BarSeries:
        if adjustment != AdjustmentPolicy.RAW:
            raise ProviderError(
                f"Yahoo provider supports only raw bars, got adjustment {adjustment!r}"
            )
        interval = _TIMEFRAME_INTERVALS.get(timeframe)
        if interval is None:
            raise ProviderError(f"unsupported timeframe {timeframe!r} for Yahoo Finance")

        symbol = self._mapper.to_provider(instrument_id)
        venue_name, _ = instrument_id.split(":", 1)
        info = _VENUES[venue_name]

        frame = self._client.history(symbol, start, end, interval)
        if frame is None or frame.empty:
            raise DataUnavailableError(f"Yahoo Finance returned no bars for {instrument_id}")
        missing = [column for column in _OHLCV_COLUMNS if column not in frame.columns]
        if missing:
            raise ProviderError(
                f"Yahoo history data missing columns: {', '.join(missing)}"
            )

        local_index = _venue_local_index(frame.index, info.venue.timezone)
        clean = frame.loc[:, list(_OHLCV_COLUMNS)].copy()
        clean.index = local_index
        # Malformed non-numeric cells are coerced to NaN and dropped along
        # with missing rows; if nothing valid remains, raise below.
        clean = clean.apply(pd.to_numeric, errors="coerce")
        clean = clean.dropna(how="any")
        if clean.empty:
            raise DataUnavailableError(
                f"Yahoo Finance returned only incomplete bars for {instrument_id}"
            )
        clean.index = pd.DatetimeIndex(clean.index).tz_convert(UTC)
        clean = clean.sort_index(kind="mergesort")
        utc_index = pd.DatetimeIndex(clean.index)

        bars = tuple(
            Bar(
                instrument_id=instrument_id,
                timeframe=timeframe,
                open_time=utc_index[position].to_pydatetime(),
                open=_to_decimal(clean.iloc[position]["Open"]),
                high=_to_decimal(clean.iloc[position]["High"]),
                low=_to_decimal(clean.iloc[position]["Low"]),
                close=_to_decimal(clean.iloc[position]["Close"]),
                volume=_to_decimal(clean.iloc[position]["Volume"]),
            )
            for position in range(len(clean))
        )

        provenance = DataProvenance(
            provider_id=self.provider_id,
            fetched_at=datetime.now(UTC),
            requested_start=start,
            requested_end=end,
            actual_start=bars[0].open_time,
            actual_end=bars[-1].open_time,
            timezone="UTC",
            delay_status=DelayStatus.DELAYED,
            adjustment=adjustment,
        )
        return BarSeries(
            instrument_id=instrument_id,
            timeframe=timeframe,
            bars=bars,
            provenance=provenance,
            quality=validate_bars(bars),
        )

    def get_latest_quote(self, instrument_id: str) -> Quote:
        symbol = self._mapper.to_provider(instrument_id)
        price, timestamp = self._client.fast_info_last_price(symbol)
        if price is None:
            raise DataUnavailableError(
                f"Yahoo Finance returned no latest price for {instrument_id}"
            )
        try:
            decimal_price = _to_decimal(price)
        except InvalidOperation as exc:
            raise DataUnavailableError(
                f"Yahoo Finance returned an invalid price for {instrument_id}"
            ) from exc
        if not decimal_price.is_finite() or decimal_price <= 0:
            raise DataUnavailableError(
                f"Yahoo Finance returned no positive latest price for {instrument_id}"
            )
        quote_time = timestamp if timestamp is not None else datetime.now(UTC)
        return Quote(
            instrument_id=instrument_id,
            price=decimal_price,
            timestamp=quote_time,
            provider_id=self.provider_id,
            delay_status=DelayStatus.DELAYED,
        )

    def get_corporate_actions(
        self, instrument_id: str, start: date, end: date
    ) -> list[CorporateAction]:
        symbol = self._mapper.to_provider(instrument_id)
        venue_name, _ = instrument_id.split(":", 1)
        info = _VENUES[venue_name]

        history_start = datetime.combine(start, time.min, tzinfo=UTC)
        # yfinance's end is exclusive; include the requested final date.
        history_end = datetime.combine(end + timedelta(days=1), time.min, tzinfo=UTC)
        frame = self._client.history(symbol, history_start, history_end, "1d")
        if frame is None or frame.empty:
            return []

        local_index = _venue_local_index(frame.index, info.venue.timezone)
        has_dividends = "Dividends" in frame.columns
        has_splits = "Stock Splits" in frame.columns
        actions: list[CorporateAction] = []
        for position in range(len(frame)):
            ex_date = local_index[position].date()
            if ex_date < start or ex_date > end:
                continue
            row = frame.iloc[position]
            if has_dividends:
                dividend = _positive_decimal(row["Dividends"])
                if dividend is not None:
                    actions.append(
                        CorporateAction(
                            id=(
                                f"{instrument_id}:"
                                f"{CorporateActionType.DIVIDEND.value}:{ex_date.isoformat()}"
                            ),
                            instrument_id=instrument_id,
                            action_type=CorporateActionType.DIVIDEND,
                            ex_date=ex_date,
                            value=dividend,
                            currency=info.quote_currency,
                            source=self.provider_id,
                        )
                    )
            if has_splits:
                split = _positive_decimal(row["Stock Splits"])
                if split is not None:
                    actions.append(
                        CorporateAction(
                            id=(
                                f"{instrument_id}:"
                                f"{CorporateActionType.SPLIT.value}:{ex_date.isoformat()}"
                            ),
                            instrument_id=instrument_id,
                            action_type=CorporateActionType.SPLIT,
                            ex_date=ex_date,
                            value=split,
                            currency=None,
                            source=self.provider_id,
                        )
                    )
        actions.sort(key=lambda action: action.ex_date)
        return actions
