"""Market data models: bars, quotes, provenance and corporate actions.

All timestamps are timezone-aware and normalized to UTC. Prices and volumes
are exact :class:`~decimal.Decimal` values. :class:`Bar` is deliberately pure
data: OHLC consistency, gaps and outliers are diagnosed by the data quality
layer rather than rejected at construction, so malformed provider data can be
inspected and reported instead of silently dropped.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from marketlab.domain.quality import DataQualityReport

_INSTRUMENT_ID_PATTERN = re.compile(r"^[A-Z0-9_]+:[A-Z0-9._-]+$")
_CURRENCY_PATTERN = re.compile(r"^[A-Z]{2,10}$")


class Timeframe(StrEnum):
    """Bar timeframe, using a compact market convention."""

    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    M30 = "30m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"
    W1 = "1w"
    MN1 = "1M"


class AdjustmentPolicy(StrEnum):
    """How historical prices have been adjusted for corporate actions."""

    RAW = "raw"
    SPLIT = "split"
    SPLIT_DIVIDEND = "split_dividend"


class DelayStatus(StrEnum):
    """Freshness of a market data payload relative to the market clock."""

    REALTIME = "realtime"
    DELAYED = "delayed"
    END_OF_DAY = "end_of_day"
    UNKNOWN = "unknown"


class CorporateActionType(StrEnum):
    """Kind of corporate action affecting an instrument."""

    DIVIDEND = "DIVIDEND"
    SPLIT = "SPLIT"


def _validate_instrument_id(value: str) -> str:
    if _INSTRUMENT_ID_PATTERN.fullmatch(value) is None:
        raise ValueError(
            f"instrument id must match {_INSTRUMENT_ID_PATTERN.pattern!r}, got {value!r}"
        )
    return value


def _validate_currency(value: str) -> str:
    if _CURRENCY_PATTERN.fullmatch(value) is None:
        raise ValueError(f"currency code must be 2-10 uppercase ASCII letters, got {value!r}")
    return value


def _validate_non_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value


def _validate_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return value.astimezone(UTC)


class DataProvenance(BaseModel):
    """Audit trail for a market data retrieval.

    Records who served the data, when it was fetched, the requested and
    actually returned ranges, the delay status and adjustment policy.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider_id: str
    fetched_at: datetime
    requested_start: datetime
    requested_end: datetime
    actual_start: datetime
    actual_end: datetime
    timezone: str = "UTC"
    delay_status: DelayStatus
    adjustment: AdjustmentPolicy
    served_from_cache: bool = False

    @field_validator("provider_id")
    @classmethod
    def _check_provider_id(cls, value: str) -> str:
        return _validate_non_blank(value)

    @field_validator(
        "fetched_at",
        "requested_start",
        "requested_end",
        "actual_start",
        "actual_end",
    )
    @classmethod
    def _check_timestamps(cls, value: datetime) -> datetime:
        return _validate_aware_utc(value)

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str) -> str:
        return _validate_non_blank(value)


class Bar(BaseModel):
    """A single OHLCV bar.

    ``open_time`` must be timezone-aware and is normalized to UTC. Numeric
    consistency between open, high, low, close and volume is intentionally not
    validated here; that belongs to the data quality validator.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    instrument_id: str
    timeframe: Timeframe
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal

    @field_validator("instrument_id")
    @classmethod
    def _check_instrument_id(cls, value: str) -> str:
        return _validate_instrument_id(value)

    @field_validator("open_time")
    @classmethod
    def _check_open_time(cls, value: datetime) -> datetime:
        return _validate_aware_utc(value)


class BarSeries(BaseModel):
    """A sequence of bars for one instrument and timeframe plus provenance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instrument_id: str
    timeframe: Timeframe
    bars: tuple[Bar, ...]
    provenance: DataProvenance
    quality: DataQualityReport | None = None

    @field_validator("instrument_id")
    @classmethod
    def _check_instrument_id(cls, value: str) -> str:
        return _validate_instrument_id(value)

    def __setattr__(self, name: str, value: object) -> None:
        # ``bars`` may be replaced (and, when stored as a list, edited) so a
        # caller can pass a modified copy of a series; every other field stays
        # frozen. Engines still validate and copy the sequence they receive.
        if name == "bars" and isinstance(value, list | tuple):
            object.__setattr__(self, name, list(value))
            return
        super().__setattr__(name, value)


class Quote(BaseModel):
    """A latest-price quote with provider and delay metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instrument_id: str
    price: Decimal
    timestamp: datetime
    provider_id: str
    delay_status: DelayStatus

    @field_validator("instrument_id")
    @classmethod
    def _check_instrument_id(cls, value: str) -> str:
        return _validate_instrument_id(value)

    @field_validator("price")
    @classmethod
    def _check_price(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value <= 0:
            raise ValueError(f"quote price must be finite and positive, got {value!r}")
        return value

    @field_validator("timestamp")
    @classmethod
    def _check_timestamp(cls, value: datetime) -> datetime:
        return _validate_aware_utc(value)

    @field_validator("provider_id")
    @classmethod
    def _check_provider_id(cls, value: str) -> str:
        return _validate_non_blank(value)


class CorporateAction(BaseModel):
    """A dividend or split with its ex-date and source.

    ``value`` is the cash amount per share for a dividend and the split ratio
    for a split; it must be positive. Dividends require a currency.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    instrument_id: str
    action_type: CorporateActionType
    ex_date: date
    value: Decimal
    currency: str | None
    source: str

    @field_validator("id", "source")
    @classmethod
    def _check_non_blank(cls, value: str) -> str:
        return _validate_non_blank(value)

    @field_validator("instrument_id")
    @classmethod
    def _check_instrument_id(cls, value: str) -> str:
        return _validate_instrument_id(value)

    @field_validator("value")
    @classmethod
    def _check_value(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value <= 0:
            raise ValueError(f"corporate action value must be finite and positive, got {value!r}")
        return value

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_currency(value)

    @model_validator(mode="after")
    def _check_dividend_currency(self) -> CorporateAction:
        if self.action_type is CorporateActionType.DIVIDEND and self.currency is None:
            raise ValueError("dividends require a currency")
        return self
