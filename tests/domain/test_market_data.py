from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

from marketlab.domain.market_data import (
    AdjustmentPolicy,
    Bar,
    BarSeries,
    CorporateAction,
    CorporateActionType,
    DataProvenance,
    DelayStatus,
    Quote,
    Timeframe,
)


def _aware(year: int = 2024, month: int = 1, day: int = 2, hour: int = 13) -> datetime:
    return datetime(year, month, day, hour, tzinfo=UTC)


def _bar(**overrides: Any) -> Bar:
    data: dict[str, Any] = {
        "instrument_id": "B3:PETR4",
        "timeframe": Timeframe.D1,
        "open_time": _aware(),
        "open": Decimal("10"),
        "high": Decimal("11"),
        "low": Decimal("9"),
        "close": Decimal("10"),
        "volume": Decimal("100"),
    }
    data.update(overrides)
    return Bar(**data)


def _provenance(**overrides: Any) -> DataProvenance:
    data: dict[str, Any] = {
        "provider_id": "b3",
        "fetched_at": _aware(hour=12),
        "requested_start": _aware(hour=0),
        "requested_end": _aware(hour=23),
        "actual_start": _aware(hour=0),
        "actual_end": _aware(hour=23),
        "delay_status": DelayStatus.END_OF_DAY,
        "adjustment": AdjustmentPolicy.RAW,
    }
    data.update(overrides)
    return DataProvenance(**data)


def test_timeframe_values():
    assert [item.value for item in Timeframe] == [
        "1m",
        "5m",
        "15m",
        "30m",
        "1h",
        "4h",
        "1d",
        "1w",
        "1M",
    ]
    assert Timeframe.D1.value == "1d"
    assert Timeframe("1M") is Timeframe.MN1


def test_enum_value_contracts():
    assert AdjustmentPolicy.RAW.value == "raw"
    assert AdjustmentPolicy.SPLIT.value == "split"
    assert AdjustmentPolicy.SPLIT_DIVIDEND.value == "split_dividend"
    assert DelayStatus.REALTIME.value == "realtime"
    assert DelayStatus.DELAYED.value == "delayed"
    assert DelayStatus.DELAYED == "delayed"
    assert DelayStatus.END_OF_DAY.value == "end_of_day"
    assert DelayStatus.UNKNOWN.value == "unknown"


def test_bar_construction_normalizes_open_time_to_utc():
    brt = timezone(timedelta(hours=-3))
    bar = _bar(open_time=datetime(2024, 1, 2, 10, tzinfo=brt))
    assert bar.open_time == _aware()
    assert bar.open_time.tzinfo is UTC
    assert bar.open == Decimal("10")
    assert bar.high == Decimal("11")


def test_bar_rejects_naive_datetime():
    with pytest.raises(ValueError):
        _bar(open_time=datetime(2024, 1, 2, 10))


def test_bar_is_pure_data_and_allows_ohlc_inconsistencies():
    # Quality validation belongs to a separate layer; Bar must not reject.
    bar = _bar(
        open=Decimal("10"),
        high=Decimal("5"),
        low=Decimal("20"),
        close=Decimal("-1"),
        volume=Decimal("-5"),
    )
    assert bar.high == Decimal("5")


def test_bar_rejects_unknown_fields():
    with pytest.raises(ValueError):
        _bar(bogus=1)


def test_quote_requires_aware_timestamp():
    with pytest.raises(ValueError):
        Quote(
            instrument_id="B3:PETR4",
            price=Decimal("36.50"),
            timestamp=datetime(2024, 1, 2, 13),
            provider_id="b3",
            delay_status=DelayStatus.DELAYED,
        )


def test_quote_valid_and_normalized():
    brt = timezone(timedelta(hours=-3))
    quote = Quote(
        instrument_id="B3:PETR4",
        price=Decimal("36.50"),
        timestamp=datetime(2024, 1, 2, 10, tzinfo=brt),
        provider_id="b3",
        delay_status=DelayStatus.DELAYED,
    )
    assert quote.timestamp == _aware()
    assert quote.delay_status.value == "delayed"
    assert quote.price == Decimal("36.50")


def test_quote_rejects_non_positive_price():
    with pytest.raises(ValueError):
        Quote(
            instrument_id="B3:PETR4",
            price=Decimal("0"),
            timestamp=_aware(),
            provider_id="b3",
            delay_status=DelayStatus.DELAYED,
        )


def test_provenance_defaults():
    provenance = _provenance()
    assert provenance.timezone == "UTC"
    assert provenance.served_from_cache is False
    assert provenance.delay_status is DelayStatus.END_OF_DAY
    assert provenance.adjustment is AdjustmentPolicy.RAW


def test_provenance_rejects_naive_timestamps():
    for field in (
        "fetched_at",
        "requested_start",
        "requested_end",
        "actual_start",
        "actual_end",
    ):
        with pytest.raises(ValueError):
            _provenance(**{field: datetime(2024, 1, 2, 12)})


def test_provenance_rejects_blank_provider():
    with pytest.raises(ValueError):
        _provenance(provider_id="  ")


def test_bar_series_holds_bars_and_provenance():
    bar = _bar()
    series = BarSeries(
        instrument_id="B3:PETR4",
        timeframe=Timeframe.D1,
        bars=[bar],
        provenance=_provenance(),
    )
    assert len(series.bars) == 1
    assert series.bars[0] == bar
    assert series.quality is None


def test_corporate_action_dividend():
    action = CorporateAction(
        id="PETR4-2024-DIV-1",
        instrument_id="B3:PETR4",
        action_type=CorporateActionType.DIVIDEND,
        ex_date=date(2024, 4, 26),
        value=Decimal("1.2345"),
        currency="BRL",
        source="b3",
    )
    assert action.action_type.value == "DIVIDEND"
    assert action.ex_date == date(2024, 4, 26)


def test_corporate_action_split():
    action = CorporateAction(
        id="PETR4-2024-SPLIT-1",
        instrument_id="B3:PETR4",
        action_type=CorporateActionType.SPLIT,
        ex_date=date(2024, 4, 26),
        value=Decimal("2"),
        currency=None,
        source="b3",
    )
    assert action.action_type.value == "SPLIT"


def test_corporate_action_dividend_requires_currency():
    with pytest.raises(ValueError):
        CorporateAction(
            id="PETR4-2024-DIV-1",
            instrument_id="B3:PETR4",
            action_type=CorporateActionType.DIVIDEND,
            ex_date=date(2024, 4, 26),
            value=Decimal("1.00"),
            currency=None,
            source="b3",
        )


def test_corporate_action_rejects_non_positive_value():
    for bad in (Decimal("0"), Decimal("-1")):
        with pytest.raises(ValueError):
            CorporateAction(
                id="PETR4-2024-SPLIT-1",
                instrument_id="B3:PETR4",
                action_type=CorporateActionType.SPLIT,
                ex_date=date(2024, 4, 26),
                value=bad,
                currency=None,
                source="b3",
            )


def test_corporate_action_rejects_blank_source_and_id():
    with pytest.raises(ValueError):
        CorporateAction(
            id="x",
            instrument_id="B3:PETR4",
            action_type=CorporateActionType.SPLIT,
            ex_date=date(2024, 4, 26),
            value=Decimal("2"),
            currency=None,
            source=" ",
        )
    with pytest.raises(ValueError):
        CorporateAction(
            id=" ",
            instrument_id="B3:PETR4",
            action_type=CorporateActionType.SPLIT,
            ex_date=date(2024, 4, 26),
            value=Decimal("2"),
            currency=None,
            source="b3",
        )
