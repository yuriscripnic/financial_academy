from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from marketlab.domain.sessions import (
    AlwaysOpenCalendar,
    CalendarNotFoundError,
    ExchangeCalendarAdapter,
    SessionCalendar,
    get_calendar,
)


def test_exchange_sessions_are_utc_and_calendar_aware():
    bvmf = get_calendar("BVMF")
    assert bvmf.is_open_date(date(2024, 1, 1)) is False
    assert bvmf.open_time(date(2024, 1, 2)).hour == 13
    assert bvmf.close_time(date(2024, 1, 2)).hour == 20


def test_us_dst_and_crypto_247():
    xnys = get_calendar("XNYS")
    assert xnys.open_time(date(2024, 1, 2)).hour == 14
    assert xnys.open_time(date(2024, 7, 1)).hour == 13
    crypto = get_calendar("24/7")
    assert crypto.is_open_date(date(2024, 1, 7)) is True
    assert crypto.is_open_at(datetime(2024, 1, 7, 3, tzinfo=UTC)) is True


def test_supported_calendar_names():
    for name in ("BVMF", "XNYS", "XETR", "XPAR", "XLON", "XTKS", "XHKG", "24/7"):
        calendar = get_calendar(name)
        assert isinstance(calendar, SessionCalendar)
        assert calendar.name == name


def test_get_calendar_is_cached():
    assert get_calendar("BVMF") is get_calendar("BVMF")
    assert get_calendar("24/7") is get_calendar("24/7")


def test_unknown_calendar_raises_typed_error():
    with pytest.raises(CalendarNotFoundError):
        get_calendar("NOPE")
    with pytest.raises(ValueError):
        get_calendar("NOPE")


def test_adapter_returns_utc_aware_datetimes():
    bvmf = ExchangeCalendarAdapter("BVMF")
    opened = bvmf.open_time(date(2024, 1, 2))
    closed = bvmf.close_time(date(2024, 1, 2))
    assert opened.tzinfo is not None
    assert opened.utcoffset().total_seconds() == 0  # type: ignore[union-attr]
    assert closed.tzinfo is not None
    assert closed.utcoffset().total_seconds() == 0  # type: ignore[union-attr]
    assert opened == datetime(2024, 1, 2, 13, tzinfo=UTC)
    assert closed == datetime(2024, 1, 2, 20, tzinfo=UTC)


def test_adapter_sessions_inclusive_range():
    bvmf = get_calendar("BVMF")
    assert bvmf.sessions(date(2024, 1, 1), date(2024, 1, 5)) == [
        date(2024, 1, 2),
        date(2024, 1, 3),
        date(2024, 1, 4),
        date(2024, 1, 5),
    ]
    assert bvmf.sessions(date(2024, 1, 6), date(2024, 1, 7)) == []


def test_adapter_sessions_rejects_inverted_range():
    with pytest.raises(ValueError):
        get_calendar("XNYS").sessions(date(2024, 1, 5), date(2024, 1, 1))


def test_adapter_is_open_at_uses_exchange_local_date_and_half_open_interval():
    bvmf = get_calendar("BVMF")
    assert bvmf.is_open_at(datetime(2024, 1, 2, 12, 59, 59, tzinfo=UTC)) is False
    assert bvmf.is_open_at(datetime(2024, 1, 2, 13, 0, tzinfo=UTC)) is True
    assert bvmf.is_open_at(datetime(2024, 1, 2, 19, 59, 59, tzinfo=UTC)) is True
    assert bvmf.is_open_at(datetime(2024, 1, 2, 20, 0, tzinfo=UTC)) is False
    assert bvmf.is_open_at(datetime(2024, 1, 1, 15, 0, tzinfo=UTC)) is False


def test_adapter_converts_non_utc_aware_datetimes():
    from zoneinfo import ZoneInfo

    xnys = get_calendar("XNYS")
    # 09:30 America/New_York on 2024-01-02 is 14:30 UTC.
    assert xnys.is_open_at(datetime(2024, 1, 2, 9, 30, tzinfo=UTC)) is False
    assert (
        xnys.is_open_at(datetime(2024, 1, 2, 9, 30, tzinfo=ZoneInfo("America/New_York")))
        is True
    )
    # After the close (16:00 ET = 21:00 UTC) is closed.
    assert (
        xnys.is_open_at(datetime(2024, 1, 2, 16, 0, tzinfo=ZoneInfo("America/New_York")))
        is False
    )


def test_adapter_rejects_naive_datetimes():
    with pytest.raises(ValueError):
        get_calendar("BVMF").is_open_at(datetime(2024, 1, 2, 15, 0))


def test_adapter_venue_date_uses_exchange_timezone():
    bvmf = get_calendar("BVMF")
    # 2024-01-03 02:00 UTC is 2024-01-02 23:00 in America/Sao_Paulo (UTC-3).
    assert bvmf.venue_date(datetime(2024, 1, 3, 2, tzinfo=UTC)) == date(2024, 1, 2)
    assert bvmf.venue_date(datetime(2024, 1, 3, 3, tzinfo=UTC)) == date(2024, 1, 3)
    # Aware non-UTC input converts correctly too.
    assert bvmf.venue_date(datetime(2024, 1, 2, 23, tzinfo=ZoneInfo("America/Sao_Paulo"))) == date(
        2024, 1, 2
    )
    # 2024-01-03 02:00 UTC is 2024-01-02 21:00 in America/New_York (EST, UTC-5).
    xnys = get_calendar("XNYS")
    assert xnys.venue_date(datetime(2024, 1, 3, 2, tzinfo=UTC)) == date(2024, 1, 2)
    assert xnys.venue_date(datetime(2024, 1, 3, 5, tzinfo=UTC)) == date(2024, 1, 3)
    with pytest.raises(ValueError):
        bvmf.venue_date(datetime(2024, 1, 3, 2))


def test_always_open_calendar_venue_date_is_utc_date():
    crypto = AlwaysOpenCalendar()
    assert crypto.venue_date(datetime(2024, 1, 7, 23, 59, tzinfo=UTC)) == date(2024, 1, 7)
    assert crypto.venue_date(datetime(2024, 1, 8, 0, 0, tzinfo=UTC)) == date(2024, 1, 8)
    with pytest.raises(ValueError):
        crypto.venue_date(datetime(2024, 1, 7, 3))


def test_adapter_open_and_close_reject_non_session_dates():
    bvmf = get_calendar("BVMF")
    with pytest.raises(ValueError):
        bvmf.open_time(date(2024, 1, 1))
    with pytest.raises(ValueError):
        bvmf.close_time(date(2024, 1, 1))


def test_always_open_calendar():
    crypto = AlwaysOpenCalendar()
    assert crypto.name == "24/7"
    assert crypto.is_open_date(date(2024, 1, 6)) is True
    assert crypto.is_open_date(date(2024, 1, 7)) is True
    assert crypto.open_time(date(2024, 1, 7)) == datetime(2024, 1, 7, tzinfo=UTC)
    assert crypto.close_time(date(2024, 1, 7)) == datetime(2024, 1, 8, tzinfo=UTC)
    assert crypto.sessions(date(2024, 1, 6), date(2024, 1, 8)) == [
        date(2024, 1, 6),
        date(2024, 1, 7),
        date(2024, 1, 8),
    ]
    assert crypto.is_open_at(datetime(2024, 1, 7, 3, tzinfo=UTC)) is True
    with pytest.raises(ValueError):
        crypto.is_open_at(datetime(2024, 1, 7, 3))
    with pytest.raises(ValueError):
        crypto.sessions(date(2024, 1, 8), date(2024, 1, 6))


def test_exchange_calendar_is_reusable_protocol():
    calendar: SessionCalendar = ExchangeCalendarAdapter("XETR")
    assert calendar.is_open_date(date(2024, 1, 2)) is True


def test_bvmf_special_session_preserves_calendar_late_open_and_close():
    # Ash Wednesday 2024-02-14 is a BVMF special session: 13:00-18:00 local.
    bvmf = get_calendar("BVMF")
    assert bvmf.is_open_date(date(2024, 2, 14)) is True
    assert bvmf.open_time(date(2024, 2, 14)) == datetime(2024, 2, 14, 16, tzinfo=UTC)
    assert bvmf.close_time(date(2024, 2, 14)) == datetime(2024, 2, 14, 21, tzinfo=UTC)
    assert bvmf.is_open_at(datetime(2024, 2, 14, 20, 30, tzinfo=UTC)) is True
    assert bvmf.is_open_at(datetime(2024, 2, 14, 21, 0, tzinfo=UTC)) is False
    # Regular sessions still use the 17:00 BRT close (20:00 UTC).
    assert bvmf.close_time(date(2024, 1, 2)) == datetime(2024, 1, 2, 20, tzinfo=UTC)


def test_xnys_early_close_comes_from_calendar():
    # Day after Thanksgiving 2024-11-29 closes early at 13:00 ET = 18:00 UTC.
    xnys = get_calendar("XNYS")
    assert xnys.is_open_date(date(2024, 11, 29)) is True
    assert xnys.open_time(date(2024, 11, 29)) == datetime(2024, 11, 29, 14, 30, tzinfo=UTC)
    assert xnys.close_time(date(2024, 11, 29)) == datetime(2024, 11, 29, 18, tzinfo=UTC)
    assert xnys.is_open_at(datetime(2024, 11, 29, 17, 30, tzinfo=UTC)) is True
    assert xnys.is_open_at(datetime(2024, 11, 29, 18, 0, tzinfo=UTC)) is False
