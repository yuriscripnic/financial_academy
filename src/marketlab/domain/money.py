"""Money, FX rates and deterministic currency conversion."""

import re
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from marketlab.domain.errors import CurrencyMismatchError, DomainError

_CURRENCY_PATTERN = re.compile(r"^[A-Z]+$")
_CONVERSION_QUANTUM = Decimal("0.00000001")


def _validate_currency(code: str) -> str:
    """Return ``code`` if it is a non-empty uppercase ASCII currency code."""
    if not isinstance(code, str) or _CURRENCY_PATTERN.fullmatch(code) is None:
        raise DomainError(f"currency code must be non-empty uppercase letters, got {code!r}")
    return code


class Money(BaseModel):
    """An exact monetary amount in a single currency.

    Amounts are stored as :class:`~decimal.Decimal` and never rounded
    implicitly by arithmetic operators; callers choose when to quantize.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    amount: Decimal
    currency: str

    def __init__(self, amount: Decimal, currency: str, **data: object) -> None:
        super().__init__(amount=amount, currency=currency, **data)

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, value: str) -> str:
        return _validate_currency(value)

    @classmethod
    def zero(cls, currency: str) -> "Money":
        """Return a zero amount in ``currency``."""
        return cls(amount=Decimal("0"), currency=currency)

    def _require_same_currency(self, other: "Money") -> None:
        if self.currency != other.currency:
            raise CurrencyMismatchError(f"cannot combine {self.currency} with {other.currency}")

    def __add__(self, other: object) -> "Money":
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return Money(amount=self.amount + other.amount, currency=self.currency)

    def __sub__(self, other: object) -> "Money":
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return Money(amount=self.amount - other.amount, currency=self.currency)

    def __neg__(self) -> "Money":
        return Money(amount=-self.amount, currency=self.currency)

    def __mul__(self, other: Decimal | int) -> "Money":
        if isinstance(other, bool) or not isinstance(other, Decimal | int):
            return NotImplemented
        return Money(amount=self.amount * Decimal(other), currency=self.currency)

    def __rmul__(self, other: Decimal | int) -> "Money":
        return self.__mul__(other)


class FxRate(BaseModel):
    """A sourced FX quote: one unit of ``base`` is worth ``rate`` units of ``quote``.

    ``as_of`` must be timezone-aware and is normalized to UTC.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    base: str
    quote: str
    rate: Decimal
    as_of: datetime
    source: str

    @field_validator("base", "quote")
    @classmethod
    def _check_currency(cls, value: str) -> str:
        return _validate_currency(value)

    @field_validator("rate")
    @classmethod
    def _check_rate(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value <= 0:
            raise DomainError(f"fx rate must be finite and positive, got {value!r}")
        return value

    @field_validator("as_of")
    @classmethod
    def _check_as_of(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise DomainError("fx rate as_of must be timezone-aware")
        return value.astimezone(UTC)

    @field_validator("source")
    @classmethod
    def _check_source(cls, value: str) -> str:
        if not value.strip():
            raise DomainError("fx rate source must not be empty")
        return value


class FxConversion(BaseModel):
    """An auditable conversion record: source money, target money and the rate used."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: Money
    target: Money
    rate: FxRate

    @model_validator(mode="after")
    def _check_currencies_match_rate(self) -> "FxConversion":
        if self.source.currency != self.rate.base or self.target.currency != self.rate.quote:
            raise CurrencyMismatchError(
                f"conversion {self.source.currency}->{self.target.currency} "
                f"does not match rate pair {self.rate.base}->{self.rate.quote}"
            )
        return self


def convert_money(amount: Money, target_currency: str, rate: FxRate) -> FxConversion:
    """Convert ``amount`` into ``target_currency`` using ``rate``.

    The target amount is quantized to 8 decimal places with ``ROUND_HALF_UP``.
    """
    _validate_currency(target_currency)
    if rate.base != amount.currency:
        raise CurrencyMismatchError(
            f"fx rate base {rate.base!r} does not match amount currency {amount.currency!r}"
        )
    if rate.quote != target_currency:
        raise CurrencyMismatchError(
            f"fx rate quote {rate.quote!r} does not match target currency {target_currency!r}"
        )
    converted = (amount.amount * rate.rate).quantize(_CONVERSION_QUANTUM, rounding=ROUND_HALF_UP)
    return FxConversion(
        source=amount,
        target=Money(amount=converted, currency=target_currency),
        rate=rate,
    )
