from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Any

import pytest
from pydantic import ValidationError

from marketlab.domain.market_data import (
    AdjustmentPolicy,
    Bar,
    BarSeries,
    DataProvenance,
    DelayStatus,
    Timeframe,
)
from marketlab.domain.quality import (
    DataQualityIssue,
    DataQualityReport,
    Severity,
    validate_bars,
)
from marketlab.domain.sessions import get_calendar


def _bar(d: date, h: int = 11) -> Bar:
    return Bar(
        instrument_id="B3:PETR4",
        timeframe=Timeframe.D1,
        open_time=datetime(d.year, d.month, d.day, 13, tzinfo=UTC),
        open=Decimal("10"),
        high=Decimal(h),
        low=Decimal("9"),
        close=Decimal("10"),
        volume=Decimal("100"),
    )


def _bar_at(
    dt: datetime,
    *,
    open_: str = "10",
    high: str = "11",
    low: str = "9",
    close: str = "10",
    volume: str = "100",
    timeframe: Timeframe = Timeframe.D1,
) -> Bar:
    return Bar(
        instrument_id="B3:PETR4",
        timeframe=timeframe,
        open_time=dt,
        open=Decimal(open_),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal(close),
        volume=Decimal(volume),
    )


def _daily(d: date, **overrides: Any) -> Bar:
    data: dict[str, Any] = {
        "instrument_id": "B3:PETR4",
        "timeframe": Timeframe.D1,
        "open_time": datetime(d.year, d.month, d.day, 13, tzinfo=UTC),
        "open": Decimal("10"),
        "high": Decimal("11"),
        "low": Decimal("9"),
        "close": Decimal("10"),
        "volume": Decimal("100"),
    }
    data.update(overrides)
    return Bar(**data)


def _provenance(bar: Bar) -> DataProvenance:
    return DataProvenance(
        provider_id="test",
        fetched_at=bar.open_time,
        requested_start=bar.open_time,
        requested_end=bar.open_time,
        actual_start=bar.open_time,
        actual_end=bar.open_time,
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )


# --- brief contract tests ---------------------------------------------------


def test_empty_data_is_error_not_fabricated():
    r = validate_bars([])
    assert r.has_errors and "no_data" in r.codes()


def test_detects_duplicates_bad_ohlc_and_missing_sessions():
    r = validate_bars(
        [_bar(date(2024, 1, 2)), _bar(date(2024, 1, 2)), _bar(date(2024, 1, 5), h=8)],
        calendar=get_calendar("BVMF"),
    )
    assert {"duplicate_timestamp", "invalid_ohlc", "missing_bars"} <= r.codes()
    missing = [issue for issue in r.issues if issue.code == "missing_bars"]
    assert [issue.bar_time for issue in missing] == [
        get_calendar("BVMF").open_time(date(2024, 1, 3)),
        get_calendar("BVMF").open_time(date(2024, 1, 4)),
    ]


# --- models -----------------------------------------------------------------


def test_severity_values():
    assert issubclass(Severity, StrEnum)
    assert Severity.WARNING == "WARNING"
    assert Severity.ERROR == "ERROR"


def test_empty_report_has_no_errors_and_no_codes():
    report = DataQualityReport(issues=())
    assert report.has_errors is False
    assert report.codes() == set()
    assert report.issues == ()


def test_report_has_errors_only_for_error_severity():
    warning = DataQualityIssue(
        code="off_session", severity=Severity.WARNING, bar_time=None, message="outside session"
    )
    error = DataQualityIssue(
        code="no_data", severity=Severity.ERROR, bar_time=None, message="no bars"
    )
    warning_only = DataQualityReport(issues=[warning])  # type: ignore[arg-type]
    assert isinstance(warning_only.issues, tuple)
    assert warning_only.has_errors is False
    assert warning_only.codes() == {"off_session"}

    mixed = DataQualityReport(issues=(warning, error))
    assert mixed.has_errors is True
    assert mixed.codes() == {"off_session", "no_data"}


def test_issue_normalizes_aware_bar_time_to_utc():
    brt = timezone(timedelta(hours=-3))
    issue = DataQualityIssue(
        code="invalid_ohlc",
        severity=Severity.ERROR,
        bar_time=datetime(2024, 1, 2, 10, tzinfo=brt),
        message="bad bar",
    )
    assert issue.bar_time == datetime(2024, 1, 2, 13, tzinfo=UTC)
    assert issue.bar_time is not None and issue.bar_time.tzinfo is UTC


def test_issue_rejects_naive_bar_time_and_blank_text():
    with pytest.raises(ValueError):
        DataQualityIssue(
            code="x", severity=Severity.ERROR, bar_time=datetime(2024, 1, 2, 13), message="m"
        )
    for field in ("code", "message"):
        kwargs: dict[str, Any] = {
            "code": "x",
            "severity": Severity.ERROR,
            "bar_time": None,
            "message": "m",
        }
        kwargs[field] = "  "
        with pytest.raises(ValueError):
            DataQualityIssue(**kwargs)


def test_issue_rejects_unknown_fields_and_bad_severity():
    with pytest.raises(ValidationError):
        DataQualityIssue(
            code="x",
            severity=Severity.ERROR,
            bar_time=None,
            message="m",
            bogus=1,  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError):
        DataQualityIssue(
            code="x",
            severity="FATAL",  # type: ignore[arg-type]
            bar_time=None,
            message="m",
        )


# --- per-bar checks ---------------------------------------------------------


def test_clean_series_without_calendar_has_no_issues():
    bars = (_bar(date(2024, 1, 2)), _bar(date(2024, 1, 3)))
    report = validate_bars(bars)
    assert report.issues == ()
    assert report.has_errors is False
    assert report.codes() == set()


def test_empty_report_is_single_no_data_error_without_time():
    report = validate_bars([])
    assert len(report.issues) == 1
    issue = report.issues[0]
    assert issue.code == "no_data"
    assert issue.severity is Severity.ERROR
    assert issue.bar_time is None
    assert issue.message


def test_non_monotonic_and_duplicate_timestamps():
    t2 = datetime(2024, 1, 2, 13, tzinfo=UTC)
    t3 = datetime(2024, 1, 3, 13, tzinfo=UTC)

    backward = validate_bars([_bar_at(t3), _bar_at(t2)])
    assert "non_monotonic" in backward.codes()
    assert "duplicate_timestamp" not in backward.codes()
    assert backward.has_errors is True

    duplicate = validate_bars([_bar_at(t2), _bar_at(t2)])
    assert duplicate.codes() == {"duplicate_timestamp"}
    assert duplicate.has_errors is True
    assert duplicate.issues[0].bar_time == t2

    repeated = validate_bars([_bar_at(t2), _bar_at(t3), _bar_at(t2)])
    assert {"non_monotonic", "duplicate_timestamp"} <= repeated.codes()


@pytest.mark.parametrize(
    ("open_", "high", "low", "close", "invalid"),
    [
        ("10", "11", "9", "12", True),  # high < close
        ("10", "9", "8", "8", True),  # high < open
        ("10", "11", "9", "8", True),  # low > close
        ("10", "11", "10.5", "10", True),  # low > open
        ("10", "8", "9", "10", True),  # high < low
        ("10", "11", "9", "10", False),  # canonical valid bar
        ("9", "10", "8", "10", False),  # high == max(open, close)
        ("10", "10", "8", "10", False),  # constant price range bounds
    ],
)
def test_invalid_ohlc_conditions(
    open_: str, high: str, low: str, close: str, invalid: bool
):
    bar = _bar_at(
        datetime(2024, 1, 2, 13, tzinfo=UTC),
        open_=open_,
        high=high,
        low=low,
        close=close,
    )
    report = validate_bars([bar])
    assert ("invalid_ohlc" in report.codes()) is invalid


@pytest.mark.parametrize("field_name", ["open", "high", "low", "close"])
@pytest.mark.parametrize("value", ["0", "-1"])
def test_non_positive_prices_are_errors(field_name: str, value: str):
    bar = _daily(date(2024, 1, 2), **{field_name: Decimal(value)})
    report = validate_bars([bar])
    assert "non_positive_price" in report.codes()
    assert report.has_errors is True


def test_non_finite_prices_are_rejected_before_validation():
    # Pydantic's Decimal field rejects NaN/Infinity at Bar construction, so the
    # validator's finiteness guard is defensive only.
    for bad in (Decimal("NaN"), Decimal("Infinity")):
        with pytest.raises(ValidationError):
            _daily(date(2024, 1, 2), open=bad)


def test_negative_volume_is_error_but_zero_volume_is_allowed():
    negative = validate_bars([_daily(date(2024, 1, 2), volume=Decimal("-1"))])
    assert negative.codes() == {"negative_volume"}
    assert negative.has_errors is True

    zero = validate_bars([_daily(date(2024, 1, 2), volume=Decimal("0"))])
    assert zero.issues == ()


def test_multiple_bar_errors_are_all_reported():
    bar = _daily(
        date(2024, 1, 2),
        open=Decimal("10"),
        high=Decimal("8"),
        low=Decimal("9"),
        close=Decimal("10"),
        volume=Decimal("-5"),
    )
    report = validate_bars([bar])
    assert {"invalid_ohlc", "negative_volume"} <= report.codes()
    assert len(report.issues) == 2
    assert all(issue.severity is Severity.ERROR for issue in report.issues)


# --- calendar checks --------------------------------------------------------


def test_d1_off_session_when_time_is_not_session_open():
    bvmf = get_calendar("BVMF")
    bar = _daily(date(2024, 1, 2), open_time=datetime(2024, 1, 2, 12, tzinfo=UTC))
    report = validate_bars([bar], calendar=bvmf)
    assert report.codes() == {"off_session"}
    assert report.has_errors is False
    issue = report.issues[0]
    assert issue.severity is Severity.WARNING
    assert issue.bar_time == bar.open_time


def test_d1_off_session_on_holiday():
    bvmf = get_calendar("BVMF")
    bar = _daily(date(2024, 1, 1))
    report = validate_bars([bar], calendar=bvmf)
    assert "off_session" in report.codes()
    assert report.has_errors is False
    assert "missing_bars" not in report.codes()


def test_intraday_session_checks_use_half_open_interval():
    bvmf = get_calendar("BVMF")
    inside = _bar_at(datetime(2024, 1, 2, 13, 5, tzinfo=UTC), timeframe=Timeframe.M1)
    assert validate_bars([inside], calendar=bvmf).issues == ()

    before_open = _bar_at(datetime(2024, 1, 2, 12, 59, tzinfo=UTC), timeframe=Timeframe.M1)
    assert validate_bars([before_open], calendar=bvmf).codes() == {"off_session"}

    at_close = _bar_at(datetime(2024, 1, 2, 20, 0, tzinfo=UTC), timeframe=Timeframe.M1)
    assert validate_bars([at_close], calendar=bvmf).codes() == {"off_session"}

    weekend = _bar_at(datetime(2024, 1, 6, 14, 0, tzinfo=UTC), timeframe=Timeframe.M5)
    assert validate_bars([weekend], calendar=bvmf).codes() == {"off_session"}


def test_special_session_open_time_is_respected():
    bvmf = get_calendar("BVMF")
    # Ash Wednesday 2024-02-14 opens at 13:00 America/Sao_Paulo (16:00 UTC).
    special = _daily(date(2024, 2, 14), open_time=datetime(2024, 2, 14, 16, tzinfo=UTC))
    assert validate_bars([special], calendar=bvmf).issues == ()

    regular_time = _daily(date(2024, 2, 14), open_time=datetime(2024, 2, 14, 13, tzinfo=UTC))
    assert validate_bars([regular_time], calendar=bvmf).codes() == {"off_session"}


def test_always_open_calendar_accepts_d1_and_intraday_bars():
    crypto = get_calendar("24/7")
    d1 = _bar_at(datetime(2024, 1, 7, 0, tzinfo=UTC), timeframe=Timeframe.D1)
    m1 = _bar_at(datetime(2024, 1, 7, 3, tzinfo=UTC), timeframe=Timeframe.M1)
    report = validate_bars([d1, m1], calendar=crypto)
    assert report.issues == ()


def test_missing_bars_reports_trading_sessions_between_first_and_last_bar():
    bvmf = get_calendar("BVMF")
    report = validate_bars([_bar(date(2024, 1, 2)), _bar(date(2024, 1, 5))], calendar=bvmf)
    assert report.codes() == {"missing_bars"}
    assert report.has_errors is False
    assert len(report.issues) == 2
    assert all(issue.severity is Severity.WARNING for issue in report.issues)
    assert [issue.bar_time for issue in report.issues] == [
        bvmf.open_time(date(2024, 1, 3)),
        bvmf.open_time(date(2024, 1, 4)),
    ]
    assert "2024-01-03" in report.issues[0].message
    assert "2024-01-04" in report.issues[1].message


def test_missing_bars_ignores_weekends_and_holidays():
    bvmf = get_calendar("BVMF")
    # Friday Jan 5 to Monday Jan 8: weekend is not a trading session.
    weekend_span = [_bar(date(2024, 1, 5)), _bar(date(2024, 1, 8))]
    assert validate_bars(weekend_span, calendar=bvmf).issues == ()

    # Carnival 2024: Feb 12-13 are holidays; Feb 14 is a special session.
    feb9 = _daily(date(2024, 2, 9))
    feb14 = _daily(date(2024, 2, 14), open_time=bvmf.open_time(date(2024, 2, 14)))
    assert validate_bars([feb9, feb14], calendar=bvmf).issues == ()


def test_missing_bars_only_with_calendar():
    report = validate_bars([_bar(date(2024, 1, 2)), _bar(date(2024, 1, 5))])
    assert "missing_bars" not in report.codes()


def test_consecutive_sessions_are_clean_with_calendar():
    bvmf = get_calendar("BVMF")
    bars = [_bar(date(2024, 1, day)) for day in (2, 3, 4, 5)]
    assert validate_bars(bars, calendar=bvmf).issues == ()


def test_invalid_bar_still_covers_its_session():
    bvmf = get_calendar("BVMF")
    # Coverage is literal: any bar on a venue-local date covers that session;
    # corrupt bars are reported by their own error codes, not as missing_bars.
    report = validate_bars([_bar(date(2024, 1, 2)), _bar(date(2024, 1, 3), h=8)], calendar=bvmf)
    assert report.codes() == {"invalid_ohlc"}
    assert "missing_bars" not in report.codes()

    neg_volume = _daily(date(2024, 1, 3), volume=Decimal("-1"))
    report2 = validate_bars([_bar(date(2024, 1, 2)), neg_volume], calendar=bvmf)
    assert report2.codes() == {"negative_volume"}


def test_duplicate_bar_still_covers_its_session():
    bvmf = get_calendar("BVMF")
    bars = [_bar(date(2024, 1, 2)), _bar(date(2024, 1, 2)), _bar(date(2024, 1, 4))]
    report = validate_bars(bars, calendar=bvmf)
    missing = [issue for issue in report.issues if issue.code == "missing_bars"]
    assert len(missing) == 1
    assert missing[0].bar_time == bvmf.open_time(date(2024, 1, 3))


def test_evening_instant_uses_venue_local_date_for_off_session():
    bvmf = get_calendar("BVMF")
    # 2024-01-03 02:00 UTC is 2024-01-02 23:00 BRT: venue-local date Jan 2.
    evening = _daily(date(2024, 1, 2), open_time=datetime(2024, 1, 3, 2, tzinfo=UTC))
    report = validate_bars([evening], calendar=bvmf)
    assert report.codes() == {"off_session"}
    message = report.issues[0].message
    assert "session open 2024-01-02T13:00:00+00:00 for 2024-01-02" in message
    assert "session open 2024-01-03" not in message

    # Same instant for XNYS is 2024-01-02 21:00 EST.
    xnys = get_calendar("XNYS")
    report_us = validate_bars([evening], calendar=xnys)
    assert report_us.codes() == {"off_session"}
    assert "for 2024-01-02" in report_us.issues[0].message


def test_missing_bars_range_uses_venue_local_dates():
    bvmf = get_calendar("BVMF")
    # First bar's venue-local date is Jan 2 (locally 23:00), second is Jan 4,
    # so Jan 3 is genuinely missing. A UTC-date fallback would misattribute
    # the first bar to Jan 3 and hide the gap.
    evening = _daily(date(2024, 1, 2), open_time=datetime(2024, 1, 3, 2, tzinfo=UTC))
    report = validate_bars([evening, _bar(date(2024, 1, 4))], calendar=bvmf)
    missing = [issue for issue in report.issues if issue.code == "missing_bars"]
    assert len(missing) == 1
    assert missing[0].bar_time == bvmf.open_time(date(2024, 1, 3))
    assert report.codes() == {"off_session", "missing_bars"}


# --- BarSeries integration --------------------------------------------------


def test_bar_series_quality_field_accepts_and_validates_report():
    bar = _bar(date(2024, 1, 2))
    report = validate_bars([bar])

    series = BarSeries(
        instrument_id="B3:PETR4",
        timeframe=Timeframe.D1,
        bars=[bar],
        provenance=_provenance(bar),
        quality=report,
    )
    assert series.quality is report
    assert isinstance(series.quality, DataQualityReport)

    default = BarSeries(
        instrument_id="B3:PETR4",
        timeframe=Timeframe.D1,
        bars=[bar],
        provenance=_provenance(bar),
    )
    assert default.quality is None

    with pytest.raises(ValidationError):
        BarSeries(
            instrument_id="B3:PETR4",
            timeframe=Timeframe.D1,
            bars=[bar],
            provenance=_provenance(bar),
            quality={"bogus": True},  # type: ignore[arg-type]
        )
