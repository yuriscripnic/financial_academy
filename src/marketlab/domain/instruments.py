"""Instrument, venue and asset-class domain models.

Identifiers use a canonical ``NAMESPACE:SYMBOL`` form, for example
``B3:PETR4``, ``NASDAQ:AAPL`` or ``CRYPTO:BTCUSDT``. Monetary and contract
specifications are exact :class:`~decimal.Decimal` values; no prices or
contract terms are ever fabricated here.
"""

import re
from datetime import date
from decimal import Decimal
from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_INSTRUMENT_ID_PATTERN = re.compile(r"^[A-Z0-9_]+:[A-Z0-9._-]+$")
_CURRENCY_PATTERN = re.compile(r"^[A-Z]{2,10}$")


class AssetClass(StrEnum):
    """Broad instrument category, independent of venue and provider."""

    STOCK = "STOCK"
    BDR = "BDR"
    ETF = "ETF"
    FII = "FII"
    FUTURE = "FUTURE"
    OPTION = "OPTION"
    FIXED_INCOME = "FIXED_INCOME"
    GOVERNMENT_BOND = "GOVERNMENT_BOND"
    CRYPTO = "CRYPTO"
    CRYPTO_DERIVATIVE = "CRYPTO_DERIVATIVE"
    FOREX = "FOREX"
    COMMODITY = "COMMODITY"
    INDEX = "INDEX"
    FX_RATE = "FX_RATE"


class OptionType(StrEnum):
    """Option right: a call or a put."""

    CALL = "CALL"
    PUT = "PUT"


class ExerciseStyle(StrEnum):
    """When an option may be exercised."""

    AMERICAN = "AMERICAN"
    EUROPEAN = "EUROPEAN"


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


class Venue(BaseModel):
    """An exchange or trading venue and the calendar/timezone it follows."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    name: str
    timezone: str
    calendar_name: str

    @field_validator("code", "name", "calendar_name")
    @classmethod
    def _check_non_blank(cls, value: str) -> str:
        return _validate_non_blank(value)

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown IANA timezone {value!r}") from exc
        return value


class InstrumentSpec(BaseModel):
    """Contract and trading specifications, optional by asset class.

    When ``shortable`` is true the model requires both a borrow cost and a
    margin requirement so short-selling assumptions are always explicit.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    tick_size: Decimal | None = None
    lot_size: Decimal | None = None
    contract_multiplier: Decimal | None = None
    point_value: Decimal | None = None
    expiry: date | None = None
    option_type: OptionType | None = None
    strike: Decimal | None = None
    exercise_style: ExerciseStyle | None = None
    is_fractional: bool = False
    settlement_currency: str | None = None
    margin_requirement: Decimal | None = None
    shortable: bool = False
    borrow_cost_annual: Decimal | None = None

    @field_validator("tick_size", "lot_size", "contract_multiplier", "point_value", "strike")
    @classmethod
    def _check_positive_decimal(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and (not value.is_finite() or value <= 0):
            raise ValueError(f"must be finite and positive, got {value!r}")
        return value

    @field_validator("margin_requirement")
    @classmethod
    def _check_margin_requirement(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and (not value.is_finite() or not Decimal(0) < value <= Decimal(1)):
            raise ValueError(f"margin requirement must be in (0, 1], got {value!r}")
        return value

    @field_validator("borrow_cost_annual")
    @classmethod
    def _check_borrow_cost(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and (not value.is_finite() or value < 0):
            raise ValueError(f"borrow cost must be finite and non-negative, got {value!r}")
        return value

    @field_validator("settlement_currency")
    @classmethod
    def _check_settlement_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_currency(value)

    @model_validator(mode="after")
    def _check_shortable_inputs(self) -> "InstrumentSpec":
        if self.shortable and (
            self.borrow_cost_annual is None or self.margin_requirement is None
        ):
            raise ValueError(
                "shortable instruments require borrow_cost_annual and margin_requirement"
            )
        return self


class Instrument(BaseModel):
    """A canonical, immutable instrument definition."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    symbol: str
    name: str
    asset_class: AssetClass
    venue: Venue
    quote_currency: str
    spec: InstrumentSpec = Field(default_factory=InstrumentSpec)
    underlying_id: str | None = None
    providers: tuple[str, ...] = ()

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        return _validate_instrument_id(value)

    @field_validator("underlying_id")
    @classmethod
    def _check_underlying_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_instrument_id(value)

    @field_validator("quote_currency")
    @classmethod
    def _check_quote_currency(cls, value: str) -> str:
        return _validate_currency(value)

    @field_validator("symbol", "name")
    @classmethod
    def _check_non_blank(cls, value: str) -> str:
        return _validate_non_blank(value)

    @field_validator("providers")
    @classmethod
    def _check_providers(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for provider in value:
            _validate_non_blank(provider)
        return value
