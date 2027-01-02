from datetime import UTC, date, datetime
from decimal import Decimal

import pandas as pd
import pytest

from marketlab.domain.instruments import AssetClass
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    CorporateActionType,
    DelayStatus,
    Timeframe,
)
from marketlab.ports.market_data import (
    DataUnavailableError,
    MarketDataProvider,
    ProviderError,
)
from marketlab.providers.yahoo import YahooFinanceProvider, YFinanceClient


class FakeClient:
    def __init__(self, df): self.df = df
    def history(self, symbol, start, end, interval): return self.df
    def fast_info_last_price(self, symbol): return (10.5, datetime(2024, 1, 5, 21, tzinfo=UTC))


def _df():
    idx = pd.DatetimeIndex(["2024-01-03 10:00"], tz="America/Sao_Paulo")
    return pd.DataFrame({"Open": [10.0], "High": [11.0], "Low": [9.5], "Close": [10.5], "Volume": [1000],
                         "Dividends": [0.5], "Stock Splits": [0.0]}, index=idx)


def test_bars_are_utc_raw_provenanced_and_actions_parsed():
    p = YahooFinanceProvider(client=FakeClient(_df()))
    s = p.get_bars("B3:PETR4", Timeframe.D1, datetime(2024, 1, 1, tzinfo=UTC),
                   datetime(2024, 1, 5, tzinfo=UTC), adjustment=AdjustmentPolicy.RAW)
    assert s.provenance.provider_id == "yahoo" and s.provenance.delay_status.value == "delayed"
    assert s.bars[0].open_time == datetime(2024, 1, 3, 13, tzinfo=UTC)
    assert s.bars[0].close == Decimal("10.5")
    actions = p.get_corporate_actions("B3:PETR4", date(2024, 1, 1), date(2024, 1, 5))
    # Adapted from the brief's ``"dividend"``: the Task 4 domain enum defines
    # CorporateActionType.DIVIDEND = "DIVIDEND" (uppercase), asserted in
    # tests/domain/test_market_data.py.
    assert actions[0].action_type.value == "DIVIDEND" and actions[0].value == Decimal("0.5")


def test_empty_history_raises_data_unavailable():
    p = YahooFinanceProvider(client=FakeClient(pd.DataFrame()))
    with pytest.raises(DataUnavailableError):
        p.get_bars("B3:PETR4", Timeframe.D1, datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 5, tzinfo=UTC))


# ---------------------------------------------------------------------------
# Additional coverage
# ---------------------------------------------------------------------------


class RecordingClient:
    def __init__(self, df=None, price=10.5, timestamp=datetime(2024, 1, 5, 21, tzinfo=UTC), results=None):
        self.df = df
        self.price = price
        self.timestamp = timestamp
        self.results = results or []
        self.calls = []

    def history(self, symbol, start, end, interval):
        self.calls.append((symbol, start, end, interval))
        return self.df

    def fast_info_last_price(self, symbol):
        self.calls.append(("fast_info", symbol))
        return (self.price, self.timestamp)

    def search(self, query):
        self.calls.append(("search", query))
        return self.results


def _bars_df():
    idx = pd.DatetimeIndex(
        ["2024-01-03 10:00", "2024-01-04 10:00"], tz="America/Sao_Paulo"
    )
    return pd.DataFrame(
        {
            "Open": [10.0, 11.0],
            "High": [11.0, 12.0],
            "Low": [9.5, 10.5],
            "Close": [10.5, 11.5],
            "Volume": [1000, 2000],
            "Dividends": [0.5, 0.0],
            "Stock Splits": [0.0, 2.0],
        },
        index=idx,
    )


def test_provider_satisfies_port_and_exposes_capabilities():
    p = YahooFinanceProvider(client=FakeClient(pd.DataFrame()))
    assert isinstance(p, MarketDataProvider)
    assert p.provider_id == "yahoo"
    caps = p.capabilities()
    assert caps.provider_id == "yahoo"
    assert caps.asset_classes == frozenset(
        {AssetClass.STOCK, AssetClass.ETF, AssetClass.BDR, AssetClass.FII, AssetClass.INDEX}
    )
    assert caps.timeframes == frozenset(
        {
            Timeframe.M1,
            Timeframe.M5,
            Timeframe.M15,
            Timeframe.M30,
            Timeframe.H1,
            Timeframe.D1,
            Timeframe.W1,
            Timeframe.MN1,
        }
    )
    assert caps.markets == frozenset({"B3", "US", "EU", "Asia"})
    assert caps.supports_quotes is True
    assert caps.supports_corporate_actions is True


def test_default_get_bars_adjustment_is_raw():
    import inspect

    signature = inspect.signature(YahooFinanceProvider.get_bars)
    assert signature.parameters["adjustment"].default is AdjustmentPolicy.RAW


def test_client_history_called_positionally_with_mapped_symbol_and_interval():
    client = RecordingClient(_bars_df())
    p = YahooFinanceProvider(client=client)
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = datetime(2024, 1, 5, tzinfo=UTC)
    p.get_bars("B3:PETR4", Timeframe.D1, start, end)
    assert client.calls == [("PETR4.SA", start, end, "1d")]


@pytest.mark.parametrize(
    ("timeframe", "interval"),
    [
        (Timeframe.M1, "1m"),
        (Timeframe.M5, "5m"),
        (Timeframe.M15, "15m"),
        (Timeframe.M30, "30m"),
        (Timeframe.H1, "1h"),
        (Timeframe.D1, "1d"),
        (Timeframe.W1, "1wk"),
        (Timeframe.MN1, "1mo"),
    ],
)
def test_timeframe_interval_mapping(timeframe: Timeframe, interval: str):
    client = RecordingClient(_bars_df())
    p = YahooFinanceProvider(client=client)
    p.get_bars(
        "B3:PETR4",
        timeframe,
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 5, tzinfo=UTC),
    )
    assert client.calls[0][3] == interval


def test_h4_timeframe_is_unsupported_without_calling_client():
    client = RecordingClient(_bars_df())
    p = YahooFinanceProvider(client=client)
    with pytest.raises(ProviderError, match="unsupported timeframe"):
        p.get_bars(
            "B3:PETR4",
            Timeframe.H4,
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 5, tzinfo=UTC),
        )
    assert client.calls == []


@pytest.mark.parametrize("policy", [AdjustmentPolicy.SPLIT, AdjustmentPolicy.SPLIT_DIVIDEND])
def test_non_raw_adjustment_raises_provider_error_without_calling_client(policy):
    client = RecordingClient(_bars_df())
    p = YahooFinanceProvider(client=client)
    with pytest.raises(ProviderError):
        p.get_bars(
            "B3:PETR4",
            Timeframe.D1,
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 5, tzinfo=UTC),
            adjustment=policy,
        )
    assert client.calls == []


def test_bars_provenance_quality_and_decimal_fields():
    p = YahooFinanceProvider(client=RecordingClient(_bars_df()))
    start = datetime(2024, 1, 1, 5, tzinfo=UTC)
    end = datetime(2024, 1, 5, 5, tzinfo=UTC)
    s = p.get_bars("B3:PETR4", Timeframe.D1, start, end)
    assert s.instrument_id == "B3:PETR4"
    assert s.timeframe is Timeframe.D1
    assert len(s.bars) == 2
    first, second = s.bars
    assert first.open_time == datetime(2024, 1, 3, 13, tzinfo=UTC)
    assert second.open_time == datetime(2024, 1, 4, 13, tzinfo=UTC)
    assert first.open == Decimal("10.0")
    assert first.high == Decimal("11.0")
    assert first.low == Decimal("9.5")
    assert first.close == Decimal("10.5")
    assert first.volume == Decimal("1000")
    assert second.close == Decimal("11.5")
    prov = s.provenance
    assert prov.provider_id == "yahoo"
    assert prov.requested_start == start
    assert prov.requested_end == end
    assert prov.actual_start == datetime(2024, 1, 3, 13, tzinfo=UTC)
    assert prov.actual_end == datetime(2024, 1, 4, 13, tzinfo=UTC)
    assert prov.timezone == "UTC"
    assert prov.delay_status is DelayStatus.DELAYED
    assert prov.adjustment is AdjustmentPolicy.RAW
    assert prov.fetched_at.tzinfo is not None
    assert prov.served_from_cache is False
    assert s.quality is not None
    assert s.quality.has_errors is False


def test_nan_rows_are_dropped_and_all_nan_raises_data_unavailable():
    idx = pd.DatetimeIndex(["2024-01-03 10:00", "2024-01-04 10:00"], tz=UTC)
    df = pd.DataFrame(
        {
            "Open": [10.0, float("nan")],
            "High": [11.0, 12.0],
            "Low": [9.5, 10.5],
            "Close": [10.5, 11.5],
            "Volume": [1000, 2000],
            "Dividends": [0.0, 0.0],
            "Stock Splits": [0.0, 0.0],
        },
        index=idx,
    )
    p = YahooFinanceProvider(client=RecordingClient(df))
    s = p.get_bars(
        "B3:PETR4", Timeframe.D1, datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 5, tzinfo=UTC)
    )
    assert len(s.bars) == 1
    assert s.bars[0].open_time == datetime(2024, 1, 3, 10, tzinfo=UTC)

    all_nan = df.iloc[[1]].copy()
    p_all_nan = YahooFinanceProvider(client=RecordingClient(all_nan))
    with pytest.raises(DataUnavailableError):
        p_all_nan.get_bars(
            "B3:PETR4",
            Timeframe.D1,
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 5, tzinfo=UTC),
        )


def test_naive_index_is_interpreted_in_venue_timezone():
    idx = pd.DatetimeIndex(["2024-01-03 10:00"])
    df = pd.DataFrame(
        {
            "Open": [10.0],
            "High": [11.0],
            "Low": [9.5],
            "Close": [10.5],
            "Volume": [1000],
            "Dividends": [0.0],
            "Stock Splits": [0.0],
        },
        index=idx,
    )
    p = YahooFinanceProvider(client=RecordingClient(df))
    s = p.get_bars(
        "B3:PETR4", Timeframe.D1, datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 5, tzinfo=UTC)
    )
    assert s.bars[0].open_time == datetime(2024, 1, 3, 13, tzinfo=UTC)

    s_us = p.get_bars(
        "NASDAQ:AAPL",
        Timeframe.D1,
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 5, tzinfo=UTC),
    )
    assert s_us.bars[0].open_time == datetime(2024, 1, 3, 15, tzinfo=UTC)

    s_jp = p.get_bars(
        "XTKS:7203",
        Timeframe.D1,
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 5, tzinfo=UTC),
    )
    assert s_jp.bars[0].open_time == datetime(2024, 1, 3, 1, tzinfo=UTC)


def test_unsorted_history_is_sorted_ascending():
    idx = pd.DatetimeIndex(["2024-01-04 10:00", "2024-01-03 10:00"], tz="America/Sao_Paulo")
    df = pd.DataFrame(
        {
            "Open": [10.0, 11.0],
            "High": [11.0, 12.0],
            "Low": [9.5, 10.5],
            "Close": [10.5, 11.5],
            "Volume": [1000, 2000],
            "Dividends": [0.0, 0.0],
            "Stock Splits": [0.0, 0.0],
        },
        index=idx,
    )
    p = YahooFinanceProvider(client=RecordingClient(df))
    s = p.get_bars(
        "B3:PETR4", Timeframe.D1, datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 5, tzinfo=UTC)
    )
    assert [bar.open_time for bar in s.bars] == [
        datetime(2024, 1, 3, 13, tzinfo=UTC),
        datetime(2024, 1, 4, 13, tzinfo=UTC),
    ]
    assert s.provenance.actual_start == datetime(2024, 1, 3, 13, tzinfo=UTC)
    assert s.provenance.actual_end == datetime(2024, 1, 4, 13, tzinfo=UTC)
    assert s.quality is not None and not s.quality.has_errors


def test_history_missing_required_columns_raises_provider_error():
    idx = pd.DatetimeIndex(["2024-01-03 10:00"], tz=UTC)
    df = pd.DataFrame({"Open": [10.0]}, index=idx)
    p = YahooFinanceProvider(client=RecordingClient(df))
    with pytest.raises(ProviderError):
        p.get_bars(
            "B3:PETR4",
            Timeframe.D1,
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 5, tzinfo=UTC),
        )


@pytest.mark.parametrize(
    ("instrument_id", "venue_code", "calendar_name", "tz", "currency", "symbol"),
    [
        ("B3:PETR4", "B3", "BVMF", "America/Sao_Paulo", "BRL", "PETR4"),
        ("NASDAQ:AAPL", "XNYS", "XNYS", "America/New_York", "USD", "AAPL"),
        ("NYSE:IBM", "XNYS", "XNYS", "America/New_York", "USD", "IBM"),
        ("XETR:SAP", "XETR", "XETR", "Europe/Berlin", "EUR", "SAP"),
        ("XPAR:MC", "XPAR", "XPAR", "Europe/Paris", "EUR", "MC"),
        ("XLON:VOD", "XLON", "XLON", "Europe/London", "GBP", "VOD"),
        ("XTKS:7203", "XTKS", "XTKS", "Asia/Tokyo", "JPY", "7203"),
        ("XHKG:0700", "XHKG", "XHKG", "Asia/Hong_Kong", "HKD", "0700"),
    ],
)
def test_get_instrument_venue_table(
    instrument_id: str,
    venue_code: str,
    calendar_name: str,
    tz: str,
    currency: str,
    symbol: str,
) -> None:
    p = YahooFinanceProvider(client=FakeClient(pd.DataFrame()))
    instrument = p.get_instrument(instrument_id)
    assert instrument is not None
    assert instrument.id == instrument_id
    assert instrument.symbol == symbol
    assert instrument.name == symbol
    assert instrument.asset_class is AssetClass.STOCK
    assert instrument.venue.code == venue_code
    assert instrument.venue.calendar_name == calendar_name
    assert instrument.venue.timezone == tz
    assert instrument.quote_currency == currency
    assert instrument.spec.is_fractional is False
    assert instrument.providers == ("yahoo",)


@pytest.mark.parametrize(
    "instrument_id",
    [
        "BINANCE:BTCUSDT",
        "CRYPTO:BTCUSDT",
        "b3:PETR4",
        "B3:",
        ":PETR4",
        "PETR4",
        "B3:a b",
        "B3:PETR$4",
        "B3:PETR4:EXTRA",
    ],
)
def test_get_instrument_returns_none_for_unmapped(instrument_id: str) -> None:
    p = YahooFinanceProvider(client=FakeClient(pd.DataFrame()))
    assert p.get_instrument(instrument_id) is None


def test_get_latest_quote_delayed():
    p = YahooFinanceProvider(client=RecordingClient(price=10.5))
    quote = p.get_latest_quote("B3:PETR4")
    assert quote.instrument_id == "B3:PETR4"
    assert quote.price == Decimal("10.5")
    assert quote.timestamp == datetime(2024, 1, 5, 21, tzinfo=UTC)
    assert quote.provider_id == "yahoo"
    assert quote.delay_status is DelayStatus.DELAYED


def test_get_latest_quote_falls_back_to_now_utc():
    client = RecordingClient(price=10.5, timestamp=None)
    p = YahooFinanceProvider(client=client)
    before = datetime.now(UTC)
    quote = p.get_latest_quote("B3:PETR4")
    after = datetime.now(UTC)
    assert before <= quote.timestamp <= after
    assert quote.timestamp.tzinfo is not None


@pytest.mark.parametrize("price", [None, 0.0, -1.0, float("nan"), float("inf")])
def test_get_latest_quote_invalid_price_raises_data_unavailable(price):
    p = YahooFinanceProvider(client=RecordingClient(price=price))
    with pytest.raises(DataUnavailableError):
        p.get_latest_quote("B3:PETR4")


def test_search_instruments_maps_skips_unmapped_and_dedupes():
    results = [
        {"symbol": "PETR4.SA", "shortname": "PETROBRAS PN", "quoteType": "EQUITY"},
        {"symbol": "PETR4.SA", "shortname": "DUPLICATE"},
        {"symbol": "AAPL", "longname": "Apple Inc.", "shortname": "Apple"},
        {"symbol": "BADTICKER.XX", "shortname": "Bad suffix"},
        {"symbol": "BRK.B", "shortname": "Dotted US ticker"},
        {"symbol": "ERE3.SA", "shortname": "Eletrobras", "quoteType": "ETF"},
        {"symbol": "", "shortname": "Blank"},
        {"symbol": "SAP.DE", "shortname": "SAP SE"},
    ]
    p = YahooFinanceProvider(client=RecordingClient(results=results))
    summaries = p.search_instruments("petro")
    assert [s.id for s in summaries] == ["B3:PETR4", "NASDAQ:AAPL", "B3:ERE3", "XETR:SAP"]
    first = summaries[0]
    assert first.symbol == "PETR4"
    assert first.name == "PETROBRAS PN"
    assert first.asset_class is AssetClass.STOCK
    assert first.venue_code == "B3"
    assert first.quote_currency == "BRL"
    assert summaries[1].name == "Apple Inc."
    assert summaries[1].venue_code == "XNYS"
    assert summaries[1].quote_currency == "USD"
    assert summaries[2].asset_class is AssetClass.ETF
    assert summaries[3].venue_code == "XETR"
    assert summaries[3].quote_currency == "EUR"


def test_search_instruments_name_falls_back_to_symbol():
    p = YahooFinanceProvider(
        client=RecordingClient(results=[{"symbol": "PETR4.SA", "shortname": None}])
    )
    summaries = p.search_instruments("x")
    assert len(summaries) == 1
    assert summaries[0].name == "PETR4"


def test_search_instruments_empty_results():
    p = YahooFinanceProvider(client=RecordingClient(results=[]))
    assert p.search_instruments("nothing") == []


def test_corporate_actions_dividends_splits_filtering_and_sorting():
    idx = pd.DatetimeIndex(
        [
            "2023-12-29 10:00",
            "2024-01-04 10:00",
            "2024-01-03 10:00",
            "2024-01-06 10:00",
        ],
        tz="America/Sao_Paulo",
    )
    df = pd.DataFrame(
        {
            "Open": [10.0, 10.0, 10.0, 10.0],
            "High": [11.0, 11.0, 11.0, 11.0],
            "Low": [9.5, 9.5, 9.5, 9.5],
            "Close": [10.5, 10.5, 10.5, 10.5],
            "Volume": [1000, 1000, 1000, 1000],
            "Dividends": [0.5, 0.0, 0.25, 0.0],
            "Stock Splits": [0.0, 2.0, 0.0, 0.0],
        },
        index=idx,
    )
    p = YahooFinanceProvider(client=RecordingClient(df))
    actions = p.get_corporate_actions("B3:PETR4", date(2024, 1, 1), date(2024, 1, 5))
    assert [a.ex_date for a in actions] == [date(2024, 1, 3), date(2024, 1, 4)]
    dividend, split = actions
    assert dividend.action_type is CorporateActionType.DIVIDEND
    assert dividend.value == Decimal("0.25")
    assert dividend.currency == "BRL"
    assert dividend.source == "yahoo"
    assert dividend.instrument_id == "B3:PETR4"
    assert dividend.id == "B3:PETR4:DIVIDEND:2024-01-03"
    assert split.action_type is CorporateActionType.SPLIT
    assert split.value == Decimal("2.0")
    assert split.currency is None
    assert split.id == "B3:PETR4:SPLIT:2024-01-04"


def test_corporate_actions_dividend_currency_follows_venue():
    p = YahooFinanceProvider(client=RecordingClient(_df()))
    actions = p.get_corporate_actions("NASDAQ:AAPL", date(2024, 1, 1), date(2024, 1, 5))
    assert len(actions) == 1
    assert actions[0].currency == "USD"


def test_corporate_actions_skip_non_positive_and_nan_values():
    idx = pd.DatetimeIndex(
        ["2024-01-03 10:00", "2024-01-04 10:00"], tz="America/Sao_Paulo"
    )
    df = pd.DataFrame(
        {
            "Open": [10.0, 10.0],
            "High": [11.0, 11.0],
            "Low": [9.5, 9.5],
            "Close": [10.5, 10.5],
            "Volume": [1000, 1000],
            "Dividends": [-0.1, float("nan")],
            "Stock Splits": [0.0, -2.0],
        },
        index=idx,
    )
    p = YahooFinanceProvider(client=RecordingClient(df))
    assert p.get_corporate_actions("B3:PETR4", date(2024, 1, 1), date(2024, 1, 5)) == []


def test_corporate_actions_empty_history_returns_empty_list():
    p = YahooFinanceProvider(client=RecordingClient(pd.DataFrame()))
    assert p.get_corporate_actions("B3:PETR4", date(2024, 1, 1), date(2024, 1, 5)) == []


def test_corporate_actions_date_range_uses_inclusive_exclusive_history_window():
    client = RecordingClient(_df())
    p = YahooFinanceProvider(client=client)
    p.get_corporate_actions("B3:PETR4", date(2024, 1, 1), date(2024, 1, 5))
    symbol, start, end, interval = client.calls[0]
    assert symbol == "PETR4.SA"
    assert start == datetime(2024, 1, 1, tzinfo=UTC)
    # Exclusive end: one day past the inclusive final date.
    assert end == datetime(2024, 1, 6, tzinfo=UTC)
    assert interval == "1d"


def test_venue_table_covers_all_mapper_venues():
    from marketlab.providers.symbols import VENUE_SUFFIXES
    from marketlab.providers.yahoo import _VENUES

    assert set(_VENUES) == set(VENUE_SUFFIXES)
    for info in _VENUES.values():
        assert info.venue.calendar_name in {
            "BVMF",
            "XNYS",
            "XETR",
            "XPAR",
            "XLON",
            "XTKS",
            "XHKG",
        }


def test_yfinance_client_history_wrapper_passes_adjustment_and_actions(monkeypatch):
    import yfinance

    captured = {}

    class FakeTicker:
        def __init__(self, symbol):
            captured["symbol"] = symbol

        def history(self, **kwargs):
            captured["kwargs"] = kwargs
            return _bars_df()

    monkeypatch.setattr(yfinance, "Ticker", FakeTicker)
    client = YFinanceClient()
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = datetime(2024, 1, 5, tzinfo=UTC)
    df = client.history("PETR4.SA", start, end, "1d")
    assert captured["symbol"] == "PETR4.SA"
    assert captured["kwargs"] == {
        "start": start,
        "end": end,
        "interval": "1d",
        "auto_adjust": False,
        "actions": True,
    }
    assert len(df) == 2


def test_yfinance_client_search_returns_quotes(monkeypatch):
    import yfinance

    class FakeSearch:
        def __init__(self, query):
            self.quotes = [{"symbol": query}]

    monkeypatch.setattr(yfinance, "Search", FakeSearch)
    assert YFinanceClient().search("PETR4") == [{"symbol": "PETR4"}]


def test_yfinance_client_fast_info_last_price(monkeypatch):
    import yfinance

    class FakeFastInfo:
        last_price = 12.5

    class FakeTicker:
        def __init__(self, symbol):
            self.fast_info = FakeFastInfo()

    monkeypatch.setattr(yfinance, "Ticker", FakeTicker)
    assert YFinanceClient().fast_info_last_price("PETR4.SA") == (12.5, None)


def test_default_provider_uses_yfinance_client_without_network():
    p = YahooFinanceProvider()
    assert isinstance(p._client, YFinanceClient)
    assert p.capabilities().provider_id == "yahoo"


def test_non_numeric_ohlcv_rows_are_dropped_without_leaking_invalid_operation():
    idx = pd.DatetimeIndex(
        ["2024-01-03 10:00", "2024-01-04 10:00"], tz="America/Sao_Paulo"
    )
    df = pd.DataFrame(
        {
            "Open": [10.0, "N/A"],
            "High": [11.0, "oops"],
            "Low": [9.5, 10.5],
            "Close": [10.5, 11.5],
            "Volume": [1000, "N/A"],
            "Dividends": [0.0, 0.0],
            "Stock Splits": [0.0, 0.0],
        },
        index=idx,
    )
    p = YahooFinanceProvider(client=RecordingClient(df))
    s = p.get_bars(
        "B3:PETR4", Timeframe.D1, datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 5, tzinfo=UTC)
    )
    assert len(s.bars) == 1
    assert s.bars[0].open_time == datetime(2024, 1, 3, 13, tzinfo=UTC)

    only_bad = df.iloc[[1]].copy()
    with pytest.raises(DataUnavailableError):
        YahooFinanceProvider(client=RecordingClient(only_bad)).get_bars(
            "B3:PETR4",
            Timeframe.D1,
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 5, tzinfo=UTC),
        )


def test_yfinance_client_history_wraps_errors_as_provider_error(monkeypatch):
    import yfinance

    class FailingTicker:
        def __init__(self, symbol):
            pass

        def history(self, **kwargs):
            raise RuntimeError("rate limited")

    monkeypatch.setattr(yfinance, "Ticker", FailingTicker)
    with pytest.raises(ProviderError, match="PETR4.SA") as excinfo:
        YFinanceClient().history(
            "PETR4.SA", datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 5, tzinfo=UTC), "1d"
        )
    assert isinstance(excinfo.value.__cause__, RuntimeError)


def test_yfinance_client_fast_info_wraps_errors_as_data_unavailable(monkeypatch):
    import yfinance

    class FailingTicker:
        def __init__(self, symbol):
            pass

        @property
        def fast_info(self):
            raise KeyError("missing metadata")

    monkeypatch.setattr(yfinance, "Ticker", FailingTicker)
    with pytest.raises(DataUnavailableError, match="PETR4.SA") as excinfo:
        YFinanceClient().fast_info_last_price("PETR4.SA")
    assert isinstance(excinfo.value.__cause__, KeyError)


def test_yfinance_client_search_wraps_errors_as_provider_error(monkeypatch):
    import yfinance

    class FailingSearch:
        def __init__(self, query):
            raise RuntimeError("search unavailable")

    monkeypatch.setattr(yfinance, "Search", FailingSearch)
    with pytest.raises(ProviderError, match="PETR4") as excinfo:
        YFinanceClient().search("PETR4")
    assert isinstance(excinfo.value.__cause__, RuntimeError)


def test_float_prices_are_quantized_to_8dp_for_storage():
    idx = pd.DatetimeIndex(["2024-01-03 10:00"], tz="America/Sao_Paulo")
    noisy = pd.DataFrame(
        {
            "Open": [23.540000915527344],
            "High": [23.990000915527344],
            "Low": [23.40999984741211],
            "Close": [23.75],
            "Volume": [1234567.0],
            "Dividends": [0.0],
            "Stock Splits": [0.0],
        },
        index=idx,
    )

    class NoisyClient(FakeClient):
        def fast_info_last_price(self, symbol):
            return (23.540000915527344, datetime(2024, 1, 5, 21, tzinfo=UTC))

    provider = YahooFinanceProvider(client=NoisyClient(noisy))
    series = provider.get_bars(
        "B3:PETR4",
        Timeframe.D1,
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 5, tzinfo=UTC),
        adjustment=AdjustmentPolicy.RAW,
    )
    bar = series.bars[0]
    assert bar.open == Decimal("23.54000092")
    assert bar.high == Decimal("23.99000092")
    assert bar.low == Decimal("23.40999985")
    assert bar.close == Decimal("23.75")
    assert bar.volume == Decimal("1234567.0")
    quote = provider.get_latest_quote("B3:PETR4")
    assert quote.price == Decimal("23.54000092")
