from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from marketlab.domain.errors import CurrencyMismatchError, DomainError
from marketlab.domain.money import FxConversion, FxRate, Money, convert_money

AS_OF = datetime(2024, 1, 2, tzinfo=UTC)


def test_decimal_exactness_and_mismatch():
    assert Money(Decimal("0.1"), "BRL") + Money(Decimal("0.2"), "BRL") == Money(
        Decimal("0.3"), "BRL"
    )
    with pytest.raises(CurrencyMismatchError):
        _ = Money(Decimal("1"), "BRL") + Money(Decimal("1"), "USD")


def test_convert_records_rate_and_quantizes_8dp():
    rate = FxRate(
        base="USD",
        quote="BRL",
        rate=Decimal("5.1234567"),
        as_of=datetime(2024, 1, 2, tzinfo=UTC),
        source="bcb_ptax",
    )
    conv = convert_money(Money(Decimal("10"), "USD"), "BRL", rate)
    assert conv.target == Money(Decimal("51.2345670"), "BRL") and conv.rate.source == "bcb_ptax"


def test_convert_rejects_wrong_pair():
    rate = FxRate(
        base="EUR",
        quote="BRL",
        rate=Decimal("6"),
        as_of=datetime(2024, 1, 2, tzinfo=UTC),
        source="x",
    )
    with pytest.raises(CurrencyMismatchError):
        convert_money(Money(Decimal("1"), "USD"), "BRL", rate)


def test_money_addition_subtraction_negation_and_zero():
    a = Money(Decimal("10.50"), "BRL")
    b = Money(Decimal("2.25"), "BRL")
    assert a - b == Money(Decimal("8.25"), "BRL")
    assert -a == Money(Decimal("-10.50"), "BRL")
    assert Money.zero("BRL") == Money(Decimal("0"), "BRL")
    assert Money.zero("BRL").currency == "BRL"


def test_money_multiplication_by_decimal_and_int():
    m = Money(Decimal("10.00"), "BRL")
    assert m * Decimal("0.5") == Money(Decimal("5.00"), "BRL")
    assert m * 3 == Money(Decimal("30.00"), "BRL")
    assert 3 * m == Money(Decimal("30.00"), "BRL")


def test_money_subtraction_rejects_currency_mismatch():
    with pytest.raises(CurrencyMismatchError):
        _ = Money(Decimal("1"), "BRL") - Money(Decimal("1"), "USD")


def test_money_is_frozen_and_forbids_extra_fields():
    m = Money(Decimal("1"), "BRL")
    with pytest.raises(ValidationError):
        m.amount = Decimal("2")  # type: ignore[misc]
    with pytest.raises(ValidationError):
        Money(Decimal("1"), "BRL", note="x")  # type: ignore[call-arg]


@pytest.mark.parametrize("bad_currency", ["", "brl", "Brl", "BRL ", "1BR", "real"])
def test_money_rejects_invalid_currency_codes(bad_currency):
    with pytest.raises(DomainError):
        Money(Decimal("1"), bad_currency)


def test_money_rejects_non_finite_amount():
    with pytest.raises(ValidationError):
        Money(Decimal("NaN"), "BRL")
    with pytest.raises(ValidationError):
        Money(Decimal("Infinity"), "BRL")


def test_fx_rate_rejects_naive_datetime():
    with pytest.raises(DomainError):
        FxRate(base="USD", quote="BRL", rate=Decimal("5"), as_of=datetime(2024, 1, 2), source="x")


def test_fx_rate_normalizes_aware_datetime_to_utc():
    brt = timezone(timedelta(hours=-3))
    rate = FxRate(
        base="USD",
        quote="BRL",
        rate=Decimal("5"),
        as_of=datetime(2024, 1, 2, 9, 0, tzinfo=brt),
        source="x",
    )
    assert rate.as_of == datetime(2024, 1, 2, 12, 0, tzinfo=UTC)
    assert rate.as_of.tzinfo == UTC


@pytest.mark.parametrize("bad_currency", ["", "usd", "Usd", "US D"])
def test_fx_rate_rejects_invalid_currency_codes(bad_currency):
    with pytest.raises(DomainError):
        FxRate(base=bad_currency, quote="BRL", rate=Decimal("5"), as_of=AS_OF, source="x")
    with pytest.raises(DomainError):
        FxRate(base="USD", quote=bad_currency, rate=Decimal("5"), as_of=AS_OF, source="x")


@pytest.mark.parametrize("bad_rate", [Decimal("0"), Decimal("-1")])
def test_fx_rate_requires_positive_rate(bad_rate):
    with pytest.raises(DomainError):
        FxRate(base="USD", quote="BRL", rate=bad_rate, as_of=AS_OF, source="x")


def test_fx_rate_is_frozen_and_forbids_extra_fields():
    rate = FxRate(base="USD", quote="BRL", rate=Decimal("5"), as_of=AS_OF, source="x")
    with pytest.raises(ValidationError):
        rate.rate = Decimal("6")  # type: ignore[misc]
    with pytest.raises(ValidationError):
        FxRate(  # type: ignore[call-arg]
            base="USD", quote="BRL", rate=Decimal("5"), as_of=AS_OF, source="x", extra="y"
        )


def test_convert_quantizes_half_up_to_8dp():
    rate_up = FxRate(base="USD", quote="BRL", rate=Decimal("0.000000005"), as_of=AS_OF, source="x")
    conv_up = convert_money(Money(Decimal("1"), "USD"), "BRL", rate_up)
    assert conv_up.target == Money(Decimal("0.00000001"), "BRL")

    rate_down = FxRate(
        base="USD", quote="BRL", rate=Decimal("0.000000004"), as_of=AS_OF, source="x"
    )
    conv_down = convert_money(Money(Decimal("1"), "USD"), "BRL", rate_down)
    assert conv_down.target == Money(Decimal("0.00000000"), "BRL")


def test_convert_rejects_wrong_target_currency():
    rate = FxRate(base="USD", quote="BRL", rate=Decimal("5"), as_of=AS_OF, source="x")
    with pytest.raises(CurrencyMismatchError):
        convert_money(Money(Decimal("1"), "USD"), "EUR", rate)
    with pytest.raises(CurrencyMismatchError):
        convert_money(Money(Decimal("1"), "EUR"), "BRL", rate)


def test_convert_rejects_invalid_target_currency_code():
    rate = FxRate(base="USD", quote="BRL", rate=Decimal("5"), as_of=AS_OF, source="x")
    with pytest.raises(DomainError):
        convert_money(Money(Decimal("1"), "USD"), "brl", rate)


def test_convert_returns_fx_conversion_preserving_source_and_rate():
    rate = FxRate(base="USD", quote="BRL", rate=Decimal("5"), as_of=AS_OF, source="bcb_ptax")
    source = Money(Decimal("10"), "USD")
    conv = convert_money(source, "BRL", rate)
    assert isinstance(conv, FxConversion)
    assert conv.source == source
    assert conv.target == Money(Decimal("50.00000000"), "BRL")
    assert conv.rate == rate


def test_fx_conversion_is_frozen_and_forbids_extra_fields():
    rate = FxRate(base="USD", quote="BRL", rate=Decimal("5"), as_of=AS_OF, source="x")
    conv = FxConversion(
        source=Money(Decimal("1"), "USD"), target=Money(Decimal("5.00000000"), "BRL"), rate=rate
    )
    with pytest.raises(ValidationError):
        conv.target = Money(Decimal("1"), "BRL")  # type: ignore[misc]
    with pytest.raises(ValidationError):
        FxConversion(  # type: ignore[call-arg]
            source=Money(Decimal("1"), "USD"),
            target=Money(Decimal("5"), "BRL"),
            rate=rate,
            note="x",
        )
