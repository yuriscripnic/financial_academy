from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from marketlab.domain.instruments import (
    AssetClass,
    ExerciseStyle,
    Instrument,
    InstrumentSpec,
    OptionType,
    Venue,
)

V = Venue(code="B3", name="B3", timezone="America/Sao_Paulo", calendar_name="BVMF")


def _instrument(**overrides: object) -> Instrument:
    data: dict[str, object] = {
        "id": "B3:PETR4",
        "symbol": "PETR4",
        "name": "Petrobras PN",
        "asset_class": AssetClass.STOCK,
        "venue": V,
        "quote_currency": "BRL",
    }
    data.update(overrides)
    return Instrument(**data)  # type: ignore[arg-type]


def test_stock_defaults_not_shortable():
    i = Instrument(
        id="B3:PETR4",
        symbol="PETR4",
        name="Petrobras PN",
        asset_class=AssetClass.STOCK,
        venue=V,
        quote_currency="BRL",
    )
    assert i.spec.shortable is False and i.spec.tick_size is None


def test_shortable_requires_borrow_cost_and_margin():
    with pytest.raises(ValidationError):
        InstrumentSpec(shortable=True)
    assert InstrumentSpec(
        shortable=True, borrow_cost_annual=Decimal("0.05"), margin_requirement=Decimal("0.5")
    ).shortable


def test_invalid_id_and_crypto_spec():
    with pytest.raises(ValidationError):
        Instrument(
            id="petr4",
            symbol="PETR4",
            name="x",
            asset_class=AssetClass.STOCK,
            venue=V,
            quote_currency="BRL",
        )
    c = Instrument(
        id="CRYPTO:BTCUSDT",
        symbol="BTCUSDT",
        name="Bitcoin",
        asset_class=AssetClass.CRYPTO,
        venue=Venue(code="BINANCE", name="Binance", timezone="UTC", calendar_name="24/7"),
        quote_currency="USDT",
        spec=InstrumentSpec(is_fractional=True, tick_size=Decimal("0.01")),
    )
    assert c.spec.is_fractional


def test_asset_class_members_and_values():
    assert {member.name for member in AssetClass} == {
        "STOCK",
        "BDR",
        "ETF",
        "FII",
        "FUTURE",
        "OPTION",
        "FIXED_INCOME",
        "GOVERNMENT_BOND",
        "CRYPTO",
        "CRYPTO_DERIVATIVE",
        "FOREX",
        "COMMODITY",
        "INDEX",
        "FX_RATE",
    }
    assert AssetClass.STOCK == "STOCK"
    assert AssetClass.GOVERNMENT_BOND == "GOVERNMENT_BOND"
    assert [member.name for member in OptionType] == ["CALL", "PUT"]
    assert [member.name for member in ExerciseStyle] == ["AMERICAN", "EUROPEAN"]


def test_instrument_defaults():
    i = _instrument()
    assert isinstance(i.spec, InstrumentSpec)
    assert i.spec == InstrumentSpec()
    assert i.underlying_id is None
    assert i.providers == ()


def test_instrument_accepts_all_documented_fields():
    option = _instrument(
        id="B3:PETR4_2024C30",
        symbol="PETR4C300",
        name="Petrobras call",
        asset_class=AssetClass.OPTION,
        quote_currency="BRL",
        underlying_id="B3:PETR4",
        providers=["b3_cotahist", "b3_cotahist"],
        spec=InstrumentSpec(
            tick_size=Decimal("0.01"),
            lot_size=Decimal("100"),
            contract_multiplier=Decimal("1"),
            point_value=Decimal("0.01"),
            expiry=date(2024, 12, 20),
            option_type=OptionType.CALL,
            strike=Decimal("30"),
            exercise_style=ExerciseStyle.AMERICAN,
            settlement_currency="BRL",
            margin_requirement=Decimal("0.2"),
            shortable=True,
            borrow_cost_annual=Decimal("0"),
        ),
    )
    assert option.underlying_id == "B3:PETR4"
    assert option.providers == ("b3_cotahist", "b3_cotahist")
    assert option.spec.option_type is OptionType.CALL
    assert option.spec.exercise_style is ExerciseStyle.AMERICAN
    assert option.spec.expiry == date(2024, 12, 20)
    assert option.spec.strike == Decimal("30")
    assert option.spec.settlement_currency == "BRL"
    assert option.spec.contract_multiplier == Decimal("1")
    assert option.spec.point_value == Decimal("0.01")
    assert option.spec.lot_size == Decimal("100")
    assert option.spec.borrow_cost_annual == Decimal("0")


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "petr4",
        "B3:",
        ":PETR4",
        "B3:petr4",
        "b3:PETR4",
        "B3 PETR4",
        "B3:PETR 4",
        "B3:PETR4 ",
        "B-3:PETR4",
    ],
)
def test_instrument_rejects_invalid_id(bad_id: str):
    with pytest.raises(ValidationError):
        _instrument(id=bad_id)


@pytest.mark.parametrize(
    "good_id",
    ["B3:PETR4", "CRYPTO:BTCUSDT", "NASDAQ:AAPL", "B3:WINZ24", "B3:PETR4_2024C30", "FX:USD.BRL"],
)
def test_instrument_accepts_valid_ids(good_id: str):
    assert _instrument(id=good_id).id == good_id


@pytest.mark.parametrize("good_id", ["B3:PETR4", "CRYPTO:BTCUSDT", "NASDAQ:AAPL"])
def test_underlying_id_is_validated_like_id(good_id: str):
    assert _instrument(underlying_id=good_id).underlying_id == good_id


@pytest.mark.parametrize("bad_id", ["petr4", "B3:", ":X", "b3:X"])
def test_instrument_rejects_invalid_underlying_id(bad_id: str):
    with pytest.raises(ValidationError):
        _instrument(underlying_id=bad_id)


@pytest.mark.parametrize(
    "bad_currency", ["", "B", "brl", "Brl", "BRL ", "1234", "ABCDEFGHIJK", "R$"]
)
def test_instrument_rejects_invalid_quote_currency(bad_currency: str):
    with pytest.raises(ValidationError):
        _instrument(quote_currency=bad_currency)


@pytest.mark.parametrize("good_currency", ["BRL", "USDT", "USD", "BTC", "ABCDEFGHIJ"])
def test_instrument_accepts_valid_quote_currency(good_currency: str):
    assert _instrument(quote_currency=good_currency).quote_currency == good_currency


@pytest.mark.parametrize("field_name", ["symbol", "name"])
def test_instrument_rejects_blank_text_fields(field_name: str):
    with pytest.raises(ValidationError):
        _instrument(**{field_name: "   "})


def test_instrument_rejects_blank_provider():
    with pytest.raises(ValidationError):
        _instrument(providers=["b3_cotahist", " "])


def test_shortable_requires_borrow_cost_only():
    with pytest.raises(ValidationError):
        InstrumentSpec(shortable=True, margin_requirement=Decimal("0.5"))


def test_shortable_requires_margin_only():
    with pytest.raises(ValidationError):
        InstrumentSpec(shortable=True, borrow_cost_annual=Decimal("0.05"))


@pytest.mark.parametrize("bad_borrow", [Decimal("-0.001"), Decimal("NaN"), Decimal("Infinity")])
def test_borrow_cost_must_be_finite_and_non_negative(bad_borrow: Decimal):
    with pytest.raises(ValidationError):
        InstrumentSpec(borrow_cost_annual=bad_borrow)


@pytest.mark.parametrize(
    "bad_margin",
    [Decimal("0"), Decimal("-0.1"), Decimal("1.01"), Decimal("NaN"), Decimal("Infinity")],
)
def test_margin_requirement_must_be_in_unit_interval(bad_margin: Decimal):
    with pytest.raises(ValidationError):
        InstrumentSpec(margin_requirement=bad_margin)


@pytest.mark.parametrize("good_margin", [Decimal("0.0001"), Decimal("0.5"), Decimal("1")])
def test_margin_requirement_accepts_unit_interval(good_margin: Decimal):
    assert InstrumentSpec(margin_requirement=good_margin).margin_requirement == good_margin


@pytest.mark.parametrize(
    "field_name", ["tick_size", "lot_size", "contract_multiplier", "point_value", "strike"]
)
@pytest.mark.parametrize(
    "bad_value", [Decimal("0"), Decimal("-1"), Decimal("NaN"), Decimal("Infinity")]
)
def test_positive_decimal_spec_fields(field_name: str, bad_value: Decimal):
    with pytest.raises(ValidationError):
        InstrumentSpec(**{field_name: bad_value})  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_currency", ["", "brl", "B", "ABCDEFGHIJK", "US D"])
def test_settlement_currency_is_validated(bad_currency: str):
    with pytest.raises(ValidationError):
        InstrumentSpec(settlement_currency=bad_currency)


def test_settlement_currency_optional_when_none():
    assert InstrumentSpec(settlement_currency=None).settlement_currency is None
    assert InstrumentSpec(settlement_currency="USD").settlement_currency == "USD"


def test_spec_accepts_expiry_option_type_and_exercise_style():
    spec = InstrumentSpec(
        expiry=date(2026, 3, 20),
        option_type=OptionType.PUT,
        strike=Decimal("100"),
        exercise_style=ExerciseStyle.EUROPEAN,
    )
    assert spec.expiry == date(2026, 3, 20)
    assert spec.option_type is OptionType.PUT
    assert spec.exercise_style is ExerciseStyle.EUROPEAN


@pytest.mark.parametrize(
    "model, kwargs",
    [
        (
            Venue,
            {"code": "B3", "name": "B3", "timezone": "UTC", "calendar_name": "BVMF", "extra": 1},
        ),
        (InstrumentSpec, {"is_fractional": True, "extra": 1}),
        (
            Instrument,
            {
                "id": "B3:PETR4",
                "symbol": "PETR4",
                "name": "Petrobras PN",
                "asset_class": AssetClass.STOCK,
                "venue": V,
                "quote_currency": "BRL",
                "extra": 1,
            },
        ),
    ],
)
def test_models_forbid_extra_fields(model: type, kwargs: dict[str, object]):
    with pytest.raises(ValidationError):
        model(**kwargs)


def test_models_are_frozen():
    venue = Venue(code="B3", name="B3", timezone="America/Sao_Paulo", calendar_name="BVMF")
    with pytest.raises(ValidationError):
        venue.code = "XNYS"  # type: ignore[misc]
    spec = InstrumentSpec()
    with pytest.raises(ValidationError):
        spec.shortable = True  # type: ignore[misc]
    instrument = _instrument()
    with pytest.raises(ValidationError):
        instrument.symbol = "VALE3"  # type: ignore[misc]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"code": " ", "name": "B3", "timezone": "UTC", "calendar_name": "BVMF"},
        {"code": "B3", "name": " ", "timezone": "UTC", "calendar_name": "BVMF"},
        {"code": "B3", "name": "B3", "timezone": "UTC", "calendar_name": " "},
        {"code": "B3", "name": "B3", "timezone": "Not/AZone", "calendar_name": "BVMF"},
        {"code": "B3", "name": "B3", "timezone": "", "calendar_name": "BVMF"},
    ],
)
def test_venue_validation(kwargs: dict[str, str]):
    with pytest.raises(ValidationError):
        Venue(**kwargs)


@pytest.mark.parametrize("tz", ["UTC", "America/Sao_Paulo", "America/New_York", "Europe/London"])
def test_venue_accepts_valid_iana_timezones(tz: str):
    venue = Venue(code="X", name="X", timezone=tz, calendar_name="24/7")
    assert venue.timezone == tz
