from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest

from marketlab.domain.instruments import AssetClass
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    DelayStatus,
    Timeframe,
)
from marketlab.ports.market_data import (
    DataUnavailableError,
    MarketDataProvider,
    ProviderError,
    UnsupportedInstrumentError,
)
from marketlab.providers import binance as binance_module
from marketlab.providers.binance import BinanceSpotProvider


def _provider(handler, *, clock=None, base_url="https://api.binance.com"):
    client_kwargs = {
        "transport": httpx.MockTransport(handler),
        "base_url": base_url,
    }
    if clock is not None:
        return BinanceSpotProvider(
            httpx.Client(**client_kwargs), base_url=base_url, clock=clock
        )
    return BinanceSpotProvider(httpx.Client(**client_kwargs), base_url=base_url)


def _kline(open_ms, close_ms=None, *, open_="100", high="110", low="90", close="105", volume="12.5"):
    if close_ms is None:
        close_ms = open_ms + 86_400_000 - 1
    return [open_ms, open_, high, low, close, volume, close_ms, "0", 0, "0", "0", "0"]


# ---------------------------------------------------------------------------
# Brief tests (verbatim apart from timezone.utc -> UTC for ruff UP017)
# ---------------------------------------------------------------------------


def test_klines_parse_to_decimal_utc_bars():
    def handler(request):
        assert request.url.path == "/api/v3/klines"
        assert request.url.params["symbol"] == "BTCUSDT" and request.url.params["interval"] == "1d"
        return httpx.Response(200, json=[[1704153600000, "42000.0", "43000.0", "41000.0", "42500.5", "123.4",
                                          1704240000000, "0", 0, "0", "0", "0"]])
    p = _provider(handler)
    s = p.get_bars("CRYPTO:BTCUSDT", Timeframe.D1,
                   datetime(2024, 1, 2, tzinfo=UTC), datetime(2024, 1, 3, tzinfo=UTC))
    assert s.bars[0].open_time == datetime(2024, 1, 2, tzinfo=UTC)
    assert s.bars[0].close == Decimal("42500.5")
    inst = p.get_instrument("CRYPTO:BTCUSDT")
    assert inst.quote_currency == "USDT" and inst.spec.is_fractional and inst.venue.calendar_name == "24/7"


def test_http_error_raises_data_unavailable():
    p = _provider(lambda r: httpx.Response(400, json={"code": -1121, "msg": "Invalid symbol."}))
    with pytest.raises(DataUnavailableError):
        p.get_bars("CRYPTO:NOPEUSDT", Timeframe.D1,
                   datetime(2024, 1, 2, tzinfo=UTC), datetime(2024, 1, 3, tzinfo=UTC))


# ---------------------------------------------------------------------------
# Additional coverage
# ---------------------------------------------------------------------------


def test_provider_implements_port_and_capabilities():
    p = _provider(lambda r: httpx.Response(500))
    assert isinstance(p, MarketDataProvider)
    assert p.provider_id == "binance"
    caps = p.capabilities()
    assert caps.provider_id == "binance"
    assert caps.markets == frozenset({"crypto"})
    assert caps.asset_classes == frozenset({AssetClass.CRYPTO})
    assert caps.timeframes == frozenset(Timeframe)
    assert caps.supports_quotes is True
    assert caps.supports_corporate_actions is False


def test_timeframe_interval_mapping_for_all_timeframes():
    seen = []

    def handler(request):
        seen.append(request.url.params["interval"])
        return httpx.Response(200, json=[_kline(1704067200000, 1704153599999)])

    p = _provider(handler, clock=lambda: datetime(2024, 6, 1, tzinfo=UTC))
    expected = {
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
    for timeframe in Timeframe:
        p.get_bars(
            "CRYPTO:BTCUSDT",
            timeframe,
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 3, tzinfo=UTC),
        )
    assert seen == [expected[tf] for tf in Timeframe]


def test_provenance_and_quality_attached():
    now = datetime(2024, 1, 5, 12, 0, tzinfo=UTC)
    klines = [_kline(1704153600000, 1704239999999), _kline(1704240000000, 1704326399999)]

    def handler(request):
        return httpx.Response(200, json=klines)

    p = _provider(handler, clock=lambda: now)
    start = datetime(2024, 1, 2, tzinfo=UTC)
    end = datetime(2024, 1, 5, tzinfo=UTC)
    s = p.get_bars("CRYPTO:BTCUSDT", Timeframe.D1, start, end)
    assert s.instrument_id == "CRYPTO:BTCUSDT"
    assert s.timeframe is Timeframe.D1
    assert len(s.bars) == 2
    prov = s.provenance
    assert prov.provider_id == "binance"
    assert prov.fetched_at == now
    assert prov.requested_start == start
    assert prov.requested_end == end
    assert prov.actual_start == datetime(2024, 1, 2, tzinfo=UTC)
    assert prov.actual_end == datetime(2024, 1, 3, tzinfo=UTC)
    assert prov.timezone == "UTC"
    assert prov.delay_status is DelayStatus.REALTIME
    assert prov.adjustment is AdjustmentPolicy.RAW
    assert s.quality is not None
    assert not s.quality.has_errors
    bar = s.bars[0]
    assert bar.open == Decimal("100")
    assert bar.high == Decimal("110")
    assert bar.low == Decimal("90")
    assert bar.close == Decimal("105")
    assert bar.volume == Decimal("12.5")


def test_request_params_convert_aware_datetimes_to_utc_ms():
    captured = {}

    def handler(request):
        captured.update(request.url.params)
        return httpx.Response(200, json=[_kline(1704153600000, 1704239999999)])

    p = _provider(handler, clock=lambda: datetime(2024, 6, 1, tzinfo=UTC))
    start = datetime(2024, 1, 2, 3, 0, tzinfo=UTC)  # 1704164400000
    end = datetime(2024, 1, 3, 3, 0, tzinfo=UTC)  # 1704250800000
    p.get_bars("CRYPTO:BTCUSDT", Timeframe.D1, start, end)
    assert captured["symbol"] == "BTCUSDT"
    assert captured["interval"] == "1d"
    assert captured["startTime"] == "1704164400000"
    assert captured["endTime"] == "1704250800000"
    assert captured["limit"] == "1000"


def test_pagination_advances_start_time_to_last_close_plus_one():
    base = 1704067200000  # 2024-01-01T00:00:00Z
    day = 86_400_000
    batch1 = [_kline(base + i * day, base + (i + 1) * day - 1) for i in range(1000)]
    batch2 = [_kline(base + i * day, base + (i + 1) * day - 1) for i in range(1000, 1002)]
    calls = []

    def handler(request):
        calls.append(dict(request.url.params))
        if len(calls) == 1:
            return httpx.Response(200, json=batch1)
        return httpx.Response(200, json=batch2)

    p = _provider(handler, clock=lambda: datetime(2030, 1, 1, tzinfo=UTC))
    start = datetime.fromtimestamp(base / 1000, tz=UTC)
    end_ms = base + 1002 * day
    end = datetime.fromtimestamp(end_ms / 1000, tz=UTC)
    s = p.get_bars("CRYPTO:BTCUSDT", Timeframe.D1, start, end)
    assert len(calls) == 2
    assert calls[0]["startTime"] == str(base)
    assert calls[0]["endTime"] == str(end_ms)
    assert calls[0]["limit"] == "1000"
    assert calls[1]["startTime"] == str(base + 1000 * day)
    assert calls[1]["endTime"] == str(end_ms)
    assert len(s.bars) == 1002
    assert s.bars[-1].open_time == datetime.fromtimestamp((base + 1001 * day) / 1000, tz=UTC)


def test_pagination_stops_when_batch_empty():
    base = 1704067200000
    day = 86_400_000
    batch1 = [_kline(base + i * day, base + (i + 1) * day - 1) for i in range(1000)]
    calls = []

    def handler(request):
        calls.append(dict(request.url.params))
        if len(calls) == 1:
            return httpx.Response(200, json=batch1)
        return httpx.Response(200, json=[])

    p = _provider(handler, clock=lambda: datetime(2030, 1, 1, tzinfo=UTC))
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = datetime(2030, 1, 1, tzinfo=UTC)
    s = p.get_bars("CRYPTO:BTCUSDT", Timeframe.D1, start, end)
    assert len(calls) == 2
    assert len(s.bars) == 1000


def test_pagination_stops_when_last_close_covers_end():
    base = 1704067200000
    day = 86_400_000
    batch = [_kline(base + i * day, base + (i + 1) * day - 1) for i in range(1000)]
    calls = []

    def handler(request):
        calls.append(dict(request.url.params))
        return httpx.Response(200, json=batch)

    p = _provider(handler, clock=lambda: datetime(2030, 1, 1, tzinfo=UTC))
    start = datetime.fromtimestamp(base / 1000, tz=UTC)
    end = datetime.fromtimestamp((base + 10 * day) / 1000, tz=UTC)
    s = p.get_bars("CRYPTO:BTCUSDT", Timeframe.D1, start, end)
    assert len(calls) == 1
    assert len(s.bars) == 1000


def test_pagination_guard_raises_when_page_limit_exceeded(monkeypatch):
    day = 86_400_000
    calls = []

    def handler(request):
        calls.append(dict(request.url.params))
        start_ms = int(request.url.params["startTime"])
        batch = [_kline(start_ms + i * day, start_ms + (i + 1) * day - 1) for i in range(1000)]
        return httpx.Response(200, json=batch)

    monkeypatch.setattr(binance_module, "_MAX_PAGES", 2)
    p = _provider(handler, clock=lambda: datetime(2030, 1, 1, tzinfo=UTC))
    with pytest.raises(ProviderError):
        p.get_bars(
            "CRYPTO:BTCUSDT",
            Timeframe.D1,
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2030, 1, 1, tzinfo=UTC),
        )
    assert len(calls) == 2


def test_incomplete_last_kline_is_dropped():
    now = datetime(2024, 1, 2, 12, 0, tzinfo=UTC)
    complete_open = 1704067200000  # 2024-01-01T00:00Z, close 2024-01-02T00:00Z
    incomplete_open = 1704153600000  # 2024-01-02T00:00Z, close 2024-01-03T00:00Z > now
    klines = [
        _kline(complete_open, complete_open + 86_400_000 - 1),
        _kline(incomplete_open, incomplete_open + 86_400_000 - 1),
    ]

    def handler(request):
        return httpx.Response(200, json=klines)

    p = _provider(handler, clock=lambda: now)
    s = p.get_bars(
        "CRYPTO:BTCUSDT",
        Timeframe.D1,
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 3, tzinfo=UTC),
    )
    assert len(s.bars) == 1
    assert s.bars[0].open_time == datetime(2024, 1, 1, tzinfo=UTC)
    assert s.provenance.actual_end == datetime(2024, 1, 1, tzinfo=UTC)


def test_only_incomplete_klines_raises_data_unavailable():
    now = datetime(2024, 1, 2, 12, 0, tzinfo=UTC)
    incomplete_open = 1704153600000
    klines = [_kline(incomplete_open, incomplete_open + 86_400_000 - 1)]

    def handler(request):
        return httpx.Response(200, json=klines)

    p = _provider(handler, clock=lambda: now)
    with pytest.raises(DataUnavailableError):
        p.get_bars(
            "CRYPTO:BTCUSDT",
            Timeframe.D1,
            datetime(2024, 1, 2, tzinfo=UTC),
            datetime(2024, 1, 3, tzinfo=UTC),
        )


def test_empty_klines_raises_data_unavailable():
    p = _provider(lambda r: httpx.Response(200, json=[]))
    with pytest.raises(DataUnavailableError):
        p.get_bars(
            "CRYPTO:BTCUSDT",
            Timeframe.D1,
            datetime(2024, 1, 2, tzinfo=UTC),
            datetime(2024, 1, 3, tzinfo=UTC),
        )


@pytest.mark.parametrize("status", [400, 418, 429, 500, 503])
def test_non_200_status_raises_data_unavailable(status):
    p = _provider(lambda r: httpx.Response(status, json={"code": -1003, "msg": "Too many requests"}))
    with pytest.raises(DataUnavailableError):
        p.get_bars(
            "CRYPTO:BTCUSDT",
            Timeframe.D1,
            datetime(2024, 1, 2, tzinfo=UTC),
            datetime(2024, 1, 3, tzinfo=UTC),
        )


def test_network_error_raises_data_unavailable():
    def handler(request):
        raise httpx.ConnectError("connection refused", request=request)

    p = _provider(handler)
    with pytest.raises(DataUnavailableError):
        p.get_bars(
            "CRYPTO:BTCUSDT",
            Timeframe.D1,
            datetime(2024, 1, 2, tzinfo=UTC),
            datetime(2024, 1, 3, tzinfo=UTC),
        )


def test_invalid_json_raises_data_unavailable():
    p = _provider(lambda r: httpx.Response(200, content=b"not-json"))
    with pytest.raises(DataUnavailableError):
        p.get_bars(
            "CRYPTO:BTCUSDT",
            Timeframe.D1,
            datetime(2024, 1, 2, tzinfo=UTC),
            datetime(2024, 1, 3, tzinfo=UTC),
        )


def test_malformed_payload_not_a_list_raises_provider_error():
    p = _provider(lambda r: httpx.Response(200, json={"unexpected": True}))
    with pytest.raises(ProviderError):
        p.get_bars(
            "CRYPTO:BTCUSDT",
            Timeframe.D1,
            datetime(2024, 1, 2, tzinfo=UTC),
            datetime(2024, 1, 3, tzinfo=UTC),
        )


@pytest.mark.parametrize(
    "row",
    [
        [1704153600000, "42000.0", "43000.0", "41000.0", "42500.5"],  # too short
        [1704153600000, "abc", "43000.0", "41000.0", "42500.5", "1", 1704239999999],  # non-numeric
        [1704153600000, "NaN", "43000.0", "41000.0", "42500.5", "1", 1704239999999],  # NaN
        [1704153600000, "42000.0", "43000.0", "41000.0", "42500.5", "inf", 1704239999999],  # infinite volume
        [1704153600000, "42000.0", "43000.0", "41000.0", "42500.5", "1", "not-ms"],  # bad close time
        ["not-ms", "42000.0", "43000.0", "41000.0", "42500.5", "1", 1704239999999],  # bad open time
    ],
)
def test_malformed_kline_raises_provider_error(row):
    p = _provider(lambda r: httpx.Response(200, json=[row]))
    with pytest.raises(ProviderError):
        p.get_bars(
            "CRYPTO:BTCUSDT",
            Timeframe.D1,
            datetime(2024, 1, 2, tzinfo=UTC),
            datetime(2024, 1, 3, tzinfo=UTC),
        )


def test_non_raw_adjustment_raises_provider_error_without_request():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=[])

    p = _provider(handler)
    for adjustment in (AdjustmentPolicy.SPLIT, AdjustmentPolicy.SPLIT_DIVIDEND):
        with pytest.raises(ProviderError):
            p.get_bars(
                "CRYPTO:BTCUSDT",
                Timeframe.D1,
                datetime(2024, 1, 2, tzinfo=UTC),
                datetime(2024, 1, 3, tzinfo=UTC),
                adjustment=adjustment,
            )
    assert calls == []


def test_naive_datetimes_raise_provider_error():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=[])

    p = _provider(handler)
    with pytest.raises(ProviderError):
        p.get_bars(
            "CRYPTO:BTCUSDT",
            Timeframe.D1,
            datetime(2024, 1, 2),
            datetime(2024, 1, 3, tzinfo=UTC),
        )
    with pytest.raises(ProviderError):
        p.get_bars(
            "CRYPTO:BTCUSDT",
            Timeframe.D1,
            datetime(2024, 1, 2, tzinfo=UTC),
            datetime(2024, 1, 3),
        )
    assert calls == []


def test_start_after_end_raises_provider_error():
    p = _provider(lambda r: httpx.Response(200, json=[]))
    with pytest.raises(ProviderError):
        p.get_bars(
            "CRYPTO:BTCUSDT",
            Timeframe.D1,
            datetime(2024, 1, 3, tzinfo=UTC),
            datetime(2024, 1, 2, tzinfo=UTC),
        )


def test_unsupported_instrument_for_bars_raises():
    p = _provider(lambda r: httpx.Response(200, json=[]))
    with pytest.raises(UnsupportedInstrumentError):
        p.get_bars(
            "B3:PETR4",
            Timeframe.D1,
            datetime(2024, 1, 2, tzinfo=UTC),
            datetime(2024, 1, 3, tzinfo=UTC),
        )


def test_get_instrument_parses_longest_quote_suffix():
    p = _provider(lambda r: httpx.Response(500))
    inst = p.get_instrument("CRYPTO:BTCUSDT")
    assert inst.id == "CRYPTO:BTCUSDT"
    assert inst.symbol == "BTCUSDT"
    assert inst.name == "BTCUSDT"
    assert inst.asset_class is AssetClass.CRYPTO
    assert inst.quote_currency == "USDT"
    assert inst.venue.code == "BINANCE"
    assert inst.venue.name == "Binance"
    assert inst.venue.timezone == "UTC"
    assert inst.venue.calendar_name == "24/7"
    assert inst.spec.is_fractional is True
    assert inst.spec.shortable is False

    assert p.get_instrument("CRYPTO:ETHFDUSD").quote_currency == "FDUSD"
    assert p.get_instrument("CRYPTO:BTCEUR").quote_currency == "EUR"
    assert p.get_instrument("CRYPTO:SOLBRL").quote_currency == "BRL"
    assert p.get_instrument("CRYPTO:ETHBTC").quote_currency == "BTC"
    assert p.get_instrument("CRYPTO:BTCUSDC").quote_currency == "USDC"
    assert p.get_instrument("CRYPTO:BNBETH").quote_currency == "ETH"


def test_get_instrument_normalizes_symbol_to_uppercase():
    p = _provider(lambda r: httpx.Response(500))
    inst = p.get_instrument("CRYPTO:btcusdt")
    assert inst.id == "CRYPTO:BTCUSDT"
    assert inst.symbol == "BTCUSDT"


@pytest.mark.parametrize(
    "instrument_id",
    [
        "B3:PETR4",
        "CRYPTO:BTC",  # no supported quote suffix
        "CRYPTO:USDT",  # empty base asset
        "CRYPTO:BTC/USDT",  # invalid characters
        "CRYPTO:BTC USDT",  # whitespace
        "CRYPTO:",
        "BTCUSDT",
    ],
)
def test_get_instrument_rejects_unsupported_ids(instrument_id):
    p = _provider(lambda r: httpx.Response(500))
    with pytest.raises(UnsupportedInstrumentError):
        p.get_instrument(instrument_id)


def test_get_latest_quote():
    now = datetime(2024, 1, 2, 12, 0, tzinfo=UTC)

    def handler(request):
        assert request.url.path == "/api/v3/ticker/price"
        assert request.url.params["symbol"] == "BTCUSDT"
        return httpx.Response(200, json={"symbol": "BTCUSDT", "price": "42500.50"})

    p = _provider(handler, clock=lambda: now)
    quote = p.get_latest_quote("CRYPTO:BTCUSDT")
    assert quote.instrument_id == "CRYPTO:BTCUSDT"
    assert quote.price == Decimal("42500.50")
    assert quote.timestamp == now
    assert quote.provider_id == "binance"
    assert quote.delay_status is DelayStatus.REALTIME


@pytest.mark.parametrize(
    "payload",
    [
        {"symbol": "BTCUSDT", "price": "0"},
        {"symbol": "BTCUSDT", "price": "-5"},
        {"symbol": "BTCUSDT", "price": "abc"},
        {"symbol": "BTCUSDT", "price": "NaN"},
        {"symbol": "BTCUSDT"},
        ["unexpected"],
    ],
)
def test_get_latest_quote_invalid_payload_raises_data_unavailable(payload):
    p = _provider(lambda r: httpx.Response(200, json=payload))
    with pytest.raises(DataUnavailableError):
        p.get_latest_quote("CRYPTO:BTCUSDT")


def test_get_latest_quote_http_error_raises_data_unavailable():
    p = _provider(lambda r: httpx.Response(400, json={"code": -1121, "msg": "Invalid symbol."}))
    with pytest.raises(DataUnavailableError):
        p.get_latest_quote("CRYPTO:NOPEUSDT")


def test_get_latest_quote_network_error_raises_data_unavailable():
    def handler(request):
        raise httpx.ConnectTimeout("timeout", request=request)

    p = _provider(handler)
    with pytest.raises(DataUnavailableError):
        p.get_latest_quote("CRYPTO:BTCUSDT")


def test_corporate_actions_and_search_are_empty():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500)

    p = _provider(handler)
    assert p.get_corporate_actions("CRYPTO:BTCUSDT", date(2024, 1, 1), date(2024, 1, 31)) == []
    assert p.search_instruments("BTC") == []
    assert calls == []


def test_custom_base_url_is_used():
    seen = {}

    def handler(request):
        seen["host"] = request.url.host
        seen["path"] = request.url.path
        return httpx.Response(200, json={"symbol": "BTCUSDT", "price": "1"})

    p = _provider(handler, base_url="https://testnet.binance.vision")
    p.get_latest_quote("CRYPTO:BTCUSDT")
    assert seen == {"host": "testnet.binance.vision", "path": "/api/v3/ticker/price"}
