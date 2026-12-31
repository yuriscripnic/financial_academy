import pytest

from marketlab.ports.market_data import UnsupportedInstrumentError
from marketlab.providers.symbols import YahooSymbolMapper


def test_yahoo_symbol_roundtrip():
    m = YahooSymbolMapper()
    assert m.to_provider("B3:PETR4") == "PETR4.SA"
    assert m.to_provider("NASDAQ:AAPL") == "AAPL"
    assert m.to_provider("XTKS:7203") == "7203.T"
    assert m.to_canonical("PETR4.SA") == "B3:PETR4"


def test_unknown_symbol_raises_typed_error():
    with pytest.raises(UnsupportedInstrumentError):
        YahooSymbolMapper().to_provider("BINANCE:BTCUSDT")


@pytest.mark.parametrize(
    ("instrument_id", "expected"),
    [
        ("B3:VALE3", "VALE3.SA"),
        ("NASDAQ:MSFT", "MSFT"),
        ("NYSE:IBM", "IBM"),
        ("XETR:SAP", "SAP.DE"),
        ("XPAR:MC", "MC.PA"),
        ("XLON:VOD", "VOD.L"),
        ("XTKS:7203", "7203.T"),
        ("XHKG:0700", "0700.HK"),
    ],
)
def test_to_provider_all_venues(instrument_id: str, expected: str) -> None:
    assert YahooSymbolMapper().to_provider(instrument_id) == expected


@pytest.mark.parametrize(
    ("symbol", "expected"),
    [
        ("PETR4.SA", "B3:PETR4"),
        ("SAP.DE", "XETR:SAP"),
        ("MC.PA", "XPAR:MC"),
        ("VOD.L", "XLON:VOD"),
        ("7203.T", "XTKS:7203"),
        ("0700.HK", "XHKG:0700"),
    ],
)
def test_to_canonical_non_us_venues(symbol: str, expected: str) -> None:
    assert YahooSymbolMapper().to_canonical(symbol) == expected


def test_to_canonical_defaults_bare_symbol_to_nasdaq():
    m = YahooSymbolMapper()
    assert m.to_canonical("AAPL") == "NASDAQ:AAPL"
    assert m.to_canonical("MSFT") == "NASDAQ:MSFT"


def test_to_canonical_is_uppercase_normalized():
    assert YahooSymbolMapper().to_canonical("petr4.sa") == "B3:PETR4"


@pytest.mark.parametrize(
    "instrument_id",
    [
        "BINANCE:BTCUSDT",
        "CRYPTO:BTCUSDT",
        "b3:PETR4",
        "B3:",
        ":PETR4",
        "PETR4",
        "B3:A B",
        "B3:PETR$4",
        "B3:a",
        "B3:PETR4:EXTRA",
    ],
)
def test_to_provider_rejects_unknown_namespace_and_invalid_symbol(instrument_id: str) -> None:
    with pytest.raises(UnsupportedInstrumentError):
        YahooSymbolMapper().to_provider(instrument_id)


@pytest.mark.parametrize(
    "symbol",
    [
        "",
        " ",
        "PETR4.XX",
        "PETR4.LON",
        "BRK.B",
        "PETR$4",
        "PETR 4",
        ".SA",
        "PETR4.SA.EXTRA",
    ],
)
def test_to_canonical_rejects_unknown_suffix_and_invalid_symbol(symbol: str) -> None:
    with pytest.raises(UnsupportedInstrumentError):
        YahooSymbolMapper().to_canonical(symbol)


def test_mapper_is_reusable_and_stateless():
    m = YahooSymbolMapper()
    for _ in range(2):
        assert m.to_provider("B3:PETR4") == "PETR4.SA"
        assert m.to_canonical("AAPL") == "NASDAQ:AAPL"
