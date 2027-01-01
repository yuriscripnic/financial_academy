"""Binance spot market data provider adapter.

Consumes the public Binance spot REST API (``/api/v3/klines`` and
``/api/v3/ticker/price``) through an injected ``httpx.Client`` so tests run
without network access. There is no authentication, no order execution and no
API key handling in this module.

Decisions and limitations:

* Only ``RAW`` bars are supported; other adjustment policies raise
  :class:`ProviderError` because Binance spot klines are unadjusted.
* All nine :class:`Timeframe` values map to native Binance intervals
  (``MN1 -> 1M``).
* Klines are requested with ``limit=1000`` and paginated by advancing
  ``startTime`` to the last returned ``close_time + 1`` ms until a batch is
  shorter than 1000, covers ``endTime`` or is empty. A safety cap of
  ``_MAX_PAGES`` pages raises :class:`ProviderError` instead of looping.
* The final kline is dropped when its ``close_time_ms`` is greater than the
  provider clock's epoch milliseconds: an in-progress candle must never be
  presented as a completed bar. If no complete bars remain (including an empty
  response), :class:`DataUnavailableError` is raised.
* Malformed kline rows (wrong shape, non-integer timestamps, non-numeric or
  non-finite prices/volume) raise :class:`ProviderError` with context rather
  than being silently dropped. OHLC consistency and sign checks stay in the
  domain quality layer, which is attached via ``validate_bars(bars)``.
* Timestamps must be timezone-aware; naive datetimes raise
  :class:`ProviderError` and are converted to UTC epoch milliseconds.
* HTTP status other than 200, network errors and invalid JSON translate to
  :class:`DataUnavailableError` with endpoint context.
* Instrument ids must use the ``CRYPTO:`` namespace. The quote currency is the
  longest supported suffix (``USDT, USDC, FDUSD, BTC, ETH, BRL, EUR``) of the
  upper-cased symbol; the base asset must be non-empty. Anything else raises
  :class:`UnsupportedInstrumentError`.
* Quotes are marked ``REALTIME`` and stamped with the provider clock because
  the ticker endpoint carries no timestamp.
* Binance spot has no corporate actions and no symbol search here, so both
  return ``[]`` and capabilities advertise ``supports_corporate_actions=False``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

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
from marketlab.domain.quality import validate_bars
from marketlab.ports.market_data import (
    DataUnavailableError,
    InstrumentSummary,
    ProviderCapabilities,
    ProviderError,
    UnsupportedInstrumentError,
)

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_TIMEFRAME_INTERVALS: dict[Timeframe, str] = {
    Timeframe.M1: "1m",
    Timeframe.M5: "5m",
    Timeframe.M15: "15m",
    Timeframe.M30: "30m",
    Timeframe.H1: "1h",
    Timeframe.H4: "4h",
    Timeframe.D1: "1d",
    Timeframe.W1: "1w",
    Timeframe.MN1: "1M",
}
_QUOTE_SUFFIXES = ("USDT", "USDC", "FDUSD", "BTC", "ETH", "BRL", "EUR")
# Longest suffix first; Python's sort is stable so declared order breaks ties.
_SORTED_QUOTE_SUFFIXES = tuple(sorted(_QUOTE_SUFFIXES, key=len, reverse=True))
_SYMBOL_PATTERN = re.compile(r"^[A-Z0-9]+$")
_CRYPTO_PREFIX = "CRYPTO:"
_VENUE = Venue(code="BINANCE", name="Binance", timezone="UTC", calendar_name="24/7")
_KLINE_LIMIT = 1000
_MAX_PAGES = 500
_MIN_KLINE_FIELDS = 7


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _to_ms(value: datetime) -> int:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ProviderError("Binance requires timezone-aware datetimes")
    delta = value.astimezone(UTC) - _EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1000 + delta.microseconds // 1000


def _from_ms(value: int) -> datetime:
    return _EPOCH + timedelta(milliseconds=value)


def _clock_utc(clock: Callable[[], datetime]) -> datetime:
    now = clock()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ProviderError("Binance provider clock must return timezone-aware datetimes")
    return now.astimezone(UTC)


def _parse_instrument_id(instrument_id: str) -> tuple[str, str, str]:
    """Return ``(canonical_id, symbol, quote_currency)`` after validation."""
    if not instrument_id.startswith(_CRYPTO_PREFIX):
        raise UnsupportedInstrumentError(
            f"Binance spot instruments must use the CRYPTO: namespace, got {instrument_id!r}"
        )
    symbol = instrument_id[len(_CRYPTO_PREFIX):].upper()
    if _SYMBOL_PATTERN.fullmatch(symbol) is None:
        raise UnsupportedInstrumentError(f"invalid Binance spot symbol {instrument_id!r}")
    for suffix in _SORTED_QUOTE_SUFFIXES:
        if len(symbol) > len(suffix) and symbol.endswith(suffix):
            return f"{_CRYPTO_PREFIX}{symbol}", symbol, suffix
    raise UnsupportedInstrumentError(
        f"Binance spot symbol {symbol!r} has no supported quote suffix"
    )


def _parse_int_ms(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProviderError(
            f"Binance kline field {field} must be integer milliseconds, got {value!r}"
        )
    return value


def _parse_decimal(value: Any, field: str) -> Decimal:
    if value is None or isinstance(value, bool):
        raise ProviderError(f"Binance kline field {field} is missing, got {value!r}")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ProviderError(f"Binance kline field {field} is not numeric: {value!r}") from exc
    if not number.is_finite():
        raise ProviderError(f"Binance kline field {field} is not finite: {value!r}")
    return number


def _response_error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except (ValueError, TypeError):
        return ""
    if isinstance(body, dict) and body.get("msg") is not None:
        return f" (code {body.get('code')}: {body.get('msg')})"
    return ""


class BinanceSpotProvider:
    """Binance spot implementation of the ``MarketDataProvider`` port."""

    provider_id = "binance"

    def __init__(
        self,
        client: httpx.Client,
        base_url: str = "https://api.binance.com",
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._client = client
        self._base_url = base_url.rstrip("/")
        self._clock = clock

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self.provider_id,
            asset_classes=frozenset({AssetClass.CRYPTO}),
            timeframes=frozenset(_TIMEFRAME_INTERVALS),
            markets=frozenset({"crypto"}),
            supports_quotes=True,
            supports_corporate_actions=False,
        )

    def search_instruments(self, query: str) -> list[InstrumentSummary]:
        return []

    def get_instrument(self, instrument_id: str) -> Instrument:
        canonical_id, symbol, quote = _parse_instrument_id(instrument_id)
        return Instrument(
            id=canonical_id,
            symbol=symbol,
            name=symbol,
            asset_class=AssetClass.CRYPTO,
            venue=_VENUE,
            quote_currency=quote,
            spec=InstrumentSpec(is_fractional=True, shortable=False),
            providers=(self.provider_id,),
        )

    def _get_json(self, path: str, params: dict[str, Any]) -> Any:
        url = f"{self._base_url}{path}"
        try:
            response = self._client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise DataUnavailableError(
                f"Binance request to {path} failed: {exc}"
            ) from exc
        if response.status_code != 200:
            detail = _response_error_detail(response)
            raise DataUnavailableError(
                f"Binance {path} returned HTTP {response.status_code}{detail}"
            )
        try:
            return response.json()
        except (ValueError, TypeError) as exc:
            raise DataUnavailableError(
                f"Binance {path} returned invalid JSON"
            ) from exc

    def _parse_kline(
        self,
        raw: Any,
        canonical_id: str,
        timeframe: Timeframe,
        now_ms: int,
    ) -> tuple[int, int, Bar | None]:
        if not isinstance(raw, list) or len(raw) < _MIN_KLINE_FIELDS:
            raise ProviderError(
                f"Binance returned a malformed kline for {canonical_id}: {raw!r}"
            )
        open_ms = _parse_int_ms(raw[0], "open_time")
        close_ms = _parse_int_ms(raw[6], "close_time")
        if close_ms > now_ms:
            return (open_ms, close_ms, None)
        bar = Bar(
            instrument_id=canonical_id,
            timeframe=timeframe,
            open_time=_from_ms(open_ms),
            open=_parse_decimal(raw[1], "open"),
            high=_parse_decimal(raw[2], "high"),
            low=_parse_decimal(raw[3], "low"),
            close=_parse_decimal(raw[4], "close"),
            volume=_parse_decimal(raw[5], "volume"),
        )
        return (open_ms, close_ms, bar)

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
                f"Binance spot provider supports only raw bars, got adjustment {adjustment!r}"
            )
        interval = _TIMEFRAME_INTERVALS.get(timeframe)
        if interval is None:
            raise ProviderError(f"unsupported timeframe {timeframe!r} for Binance spot")
        canonical_id, symbol, _quote = _parse_instrument_id(instrument_id)
        start_ms = _to_ms(start)
        end_ms = _to_ms(end)
        if start_ms > end_ms:
            raise ProviderError("start must not be after end")
        now = _clock_utc(self._clock)
        now_ms = _to_ms(now)

        bars: list[Bar] = []
        page_start = start_ms
        pages = 0
        while True:
            if pages >= _MAX_PAGES:
                raise ProviderError(
                    f"Binance klines pagination exceeded {_MAX_PAGES} pages for {canonical_id}"
                )
            pages += 1
            payload = self._get_json(
                "/api/v3/klines",
                {
                    "symbol": symbol,
                    "interval": interval,
                    "startTime": page_start,
                    "endTime": end_ms,
                    "limit": _KLINE_LIMIT,
                },
            )
            if not isinstance(payload, list):
                raise ProviderError(
                    f"Binance klines payload for {canonical_id} must be a list"
                )
            if not payload:
                break
            last_close_ms: int | None = None
            for raw in payload:
                _open_ms, close_ms, bar = self._parse_kline(
                    raw, canonical_id, timeframe, now_ms
                )
                last_close_ms = close_ms
                if bar is not None:
                    bars.append(bar)
            if len(payload) < _KLINE_LIMIT:
                break
            if last_close_ms is None or last_close_ms >= end_ms:
                break
            next_start = last_close_ms + 1
            if next_start <= page_start:
                raise ProviderError(
                    f"Binance klines pagination did not advance for {canonical_id}"
                )
            page_start = next_start

        if not bars:
            raise DataUnavailableError(
                f"Binance returned no complete bars for {canonical_id}"
            )
        provenance = DataProvenance(
            provider_id=self.provider_id,
            fetched_at=now,
            requested_start=start,
            requested_end=end,
            actual_start=bars[0].open_time,
            actual_end=bars[-1].open_time,
            timezone="UTC",
            delay_status=DelayStatus.REALTIME,
            adjustment=adjustment,
        )
        return BarSeries(
            instrument_id=canonical_id,
            timeframe=timeframe,
            bars=tuple(bars),
            provenance=provenance,
            quality=validate_bars(bars),
        )

    def get_latest_quote(self, instrument_id: str) -> Quote:
        canonical_id, symbol, _quote = _parse_instrument_id(instrument_id)
        payload = self._get_json("/api/v3/ticker/price", {"symbol": symbol})
        if not isinstance(payload, dict):
            raise DataUnavailableError(
                f"Binance ticker payload for {canonical_id} must be an object"
            )
        raw_price = payload.get("price")
        if raw_price is None or isinstance(raw_price, bool):
            raise DataUnavailableError(
                f"Binance returned no latest price for {canonical_id}"
            )
        try:
            price = Decimal(str(raw_price))
        except (InvalidOperation, ValueError) as exc:
            raise DataUnavailableError(
                f"Binance returned an invalid price for {canonical_id}"
            ) from exc
        if not price.is_finite() or price <= 0:
            raise DataUnavailableError(
                f"Binance returned no positive latest price for {canonical_id}"
            )
        return Quote(
            instrument_id=canonical_id,
            price=price,
            timestamp=_clock_utc(self._clock),
            provider_id=self.provider_id,
            delay_status=DelayStatus.REALTIME,
        )

    def get_corporate_actions(
        self, instrument_id: str, start: date, end: date
    ) -> list[CorporateAction]:
        return []
