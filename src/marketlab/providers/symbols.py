"""Mapping between canonical instrument ids and Yahoo Finance symbols.

Canonical ids are ``VENUE:SYMBOL`` (for example ``B3:PETR4``); Yahoo symbols
append a venue suffix (for example ``PETR4.SA``). Only venues with an explicit
mapping are supported; unknown namespaces or suffixes raise
:class:`UnsupportedInstrumentError` rather than being guessed.

Bare symbols without a suffix (``AAPL``) are ambiguous between NASDAQ and NYSE,
which Yahoo does not distinguish. :meth:`YahooSymbolMapper.to_canonical` maps
them to ``NASDAQ`` as a documented default US venue; callers that know the
instrument is NYSE-listed should not rely on suffix-less round-tripping.
"""

import re

from marketlab.ports.market_data import UnsupportedInstrumentError

# Venue namespace -> Yahoo suffix. Empty suffix means a bare US ticker.
VENUE_SUFFIXES: dict[str, str] = {
    "B3": ".SA",
    "NASDAQ": "",
    "NYSE": "",
    "XETR": ".DE",
    "XPAR": ".PA",
    "XLON": ".L",
    "XTKS": ".T",
    "XHKG": ".HK",
}

DEFAULT_US_VENUE = "NASDAQ"

_SUFFIX_TO_VENUE: dict[str, str] = {
    suffix: venue for venue, suffix in VENUE_SUFFIXES.items() if suffix
}
_SYMBOL_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9._-]*$")


def _validate_symbol(value: str) -> str:
    if _SYMBOL_PATTERN.fullmatch(value) is None:
        raise UnsupportedInstrumentError(f"invalid symbol {value!r}")
    return value


class YahooSymbolMapper:
    """Translate between canonical instrument ids and Yahoo Finance symbols."""

    def to_provider(self, instrument_id: str) -> str:
        """Return the Yahoo symbol for a canonical ``VENUE:SYMBOL`` id."""
        parts = instrument_id.split(":")
        if len(parts) != 2:
            raise UnsupportedInstrumentError(
                f"instrument id must be VENUE:SYMBOL, got {instrument_id!r}"
            )
        venue, raw_symbol = parts
        if venue not in VENUE_SUFFIXES:
            raise UnsupportedInstrumentError(f"unsupported venue {venue!r}")
        symbol = _validate_symbol(raw_symbol)
        return f"{symbol}{VENUE_SUFFIXES[venue]}"

    def to_canonical(self, symbol: str) -> str:
        """Return the canonical id for a Yahoo symbol.

        Suffix-less symbols default to :data:`DEFAULT_US_VENUE` (NASDAQ).
        Inputs are upper-cased; surrounding whitespace, invalid characters and
        unknown suffixes raise :class:`UnsupportedInstrumentError`.
        """
        if not symbol or symbol != symbol.strip():
            raise UnsupportedInstrumentError(f"invalid Yahoo symbol {symbol!r}")

        normalized = symbol.upper()
        for suffix, venue in sorted(
            _SUFFIX_TO_VENUE.items(), key=lambda item: len(item[0]), reverse=True
        ):
            if normalized.endswith(suffix):
                base = normalized[: -len(suffix)]
                if not base:
                    raise UnsupportedInstrumentError(f"invalid Yahoo symbol {symbol!r}")
                return f"{venue}:{_validate_symbol(base)}"

        if "." in normalized:
            raise UnsupportedInstrumentError(f"unsupported Yahoo suffix in {symbol!r}")
        return f"{DEFAULT_US_VENUE}:{_validate_symbol(normalized)}"
