"""Trading session calendars.

A :class:`SessionCalendar` answers whether a date is a trading session and
the session's open/close instants. All datetimes are timezone-aware UTC.

Exchange calendars are delegated to the ``exchange_calendars`` library; the
24/7 calendar models continuously traded markets such as cryptocurrencies.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from typing import Protocol, runtime_checkable
from zoneinfo import ZoneInfo

import exchange_calendars as xc  # type: ignore[import-untyped]
import pandas as pd

from marketlab.domain.errors import DomainError

_ALWAYS_OPEN_NAME = "24/7"
_EXCHANGE_CALENDAR_NAMES = frozenset({"BVMF", "XNYS", "XETR", "XPAR", "XLON", "XTKS", "XHKG"})

# exchange_calendars reports BVMF's regular close as 18:00 America/Sao_Paulo,
# which includes the post-market session. The regular B3 equity session ends at
# 17:00 local time, which is what SessionCalendar.close_time represents.
# Early closes and late opens come from the calendar: only a session whose
# library open/close match the regular schedule is adjusted.
_BVMF_LIBRARY_REGULAR_OPEN = time(10, 0)
_BVMF_LIBRARY_REGULAR_CLOSE = time(18, 0)
_REGULAR_SESSION_OVERRIDES: dict[str, tuple[time, time, time]] = {
    "BVMF": (_BVMF_LIBRARY_REGULAR_OPEN, _BVMF_LIBRARY_REGULAR_CLOSE, time(17, 0)),
}


class CalendarNotFoundError(DomainError, ValueError):
    """Raised when a requested calendar name is not supported."""


@runtime_checkable
class SessionCalendar(Protocol):
    """Calendar of trading sessions for one venue or market."""

    name: str

    def is_open_date(self, day: date) -> bool:
        """Return whether ``day`` is a trading session."""
        ...

    def sessions(self, start: date, end: date) -> list[date]:
        """Return trading session dates in the inclusive range."""
        ...

    def open_time(self, day: date) -> datetime:
        """Return the UTC session open for trading session ``day``."""
        ...

    def close_time(self, day: date) -> datetime:
        """Return the UTC session close for trading session ``day``."""
        ...

    def is_open_at(self, dt: datetime) -> bool:
        """Return whether the aware instant ``dt`` falls inside a session."""
        ...

    def venue_date(self, dt: datetime) -> date:
        """Return the venue-local calendar date of the aware instant ``dt``."""
        ...


def _require_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return dt.astimezone(UTC)


class ExchangeCalendarAdapter:
    """Adapt an ``exchange_calendars`` calendar to :class:`SessionCalendar`."""

    def __init__(self, calendar_name: str) -> None:
        if not calendar_name.strip():
            raise CalendarNotFoundError("calendar name must not be blank")
        try:
            self._calendar = xc.get_calendar(calendar_name)
        except ValueError as exc:
            raise CalendarNotFoundError(f"unknown calendar {calendar_name!r}") from exc
        self.name = calendar_name

    def _timestamp(self, day: date) -> pd.Timestamp:
        return pd.Timestamp(day)

    def is_open_date(self, day: date) -> bool:
        return bool(self._calendar.is_session(self._timestamp(day)))

    def sessions(self, start: date, end: date) -> list[date]:
        if start > end:
            raise ValueError(f"start date {start} is after end date {end}")
        index = self._calendar.sessions_in_range(self._timestamp(start), self._timestamp(end))
        return [session.date() for session in index]

    def open_time(self, day: date) -> datetime:
        if not self.is_open_date(day):
            raise ValueError(f"{day} is not a trading session for {self.name}")
        opened = self._calendar.session_open(self._timestamp(day))
        return _require_aware(opened.to_pydatetime())

    def close_time(self, day: date) -> datetime:
        if not self.is_open_date(day):
            raise ValueError(f"{day} is not a trading session for {self.name}")
        timestamp = self._timestamp(day)
        closed = self._calendar.session_close(timestamp).to_pydatetime()
        override = _REGULAR_SESSION_OVERRIDES.get(self.name)
        if override is not None:
            regular_open, regular_close, session_close = override
            tz = ZoneInfo(str(self._calendar.tz))
            opened_local = self._calendar.session_open(timestamp).to_pydatetime().astimezone(tz)
            closed_local = closed.astimezone(tz)
            if opened_local.time() == regular_open and closed_local.time() == regular_close:
                local_close = datetime.combine(day, session_close, tzinfo=tz)
                return _require_aware(local_close)
        return _require_aware(closed)

    def is_open_at(self, dt: datetime) -> bool:
        instant = _require_aware(dt)
        local_date = self.venue_date(instant)
        if not self.is_open_date(local_date):
            return False
        return self.open_time(local_date) <= instant < self.close_time(local_date)

    def venue_date(self, dt: datetime) -> date:
        instant = _require_aware(dt)
        return instant.astimezone(ZoneInfo(str(self._calendar.tz))).date()


class AlwaysOpenCalendar:
    """Calendar for continuously traded markets (crypto, 24/7 FX)."""

    name = _ALWAYS_OPEN_NAME

    def is_open_date(self, day: date) -> bool:
        return True

    def sessions(self, start: date, end: date) -> list[date]:
        if start > end:
            raise ValueError(f"start date {start} is after end date {end}")
        return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]

    def open_time(self, day: date) -> datetime:
        return datetime.combine(day, time(0, 0), tzinfo=UTC)

    def close_time(self, day: date) -> datetime:
        return self.open_time(day) + timedelta(days=1)

    def is_open_at(self, dt: datetime) -> bool:
        _require_aware(dt)
        return True

    def venue_date(self, dt: datetime) -> date:
        return _require_aware(dt).date()


@cache
def get_calendar(name: str) -> SessionCalendar:
    """Return a cached :class:`SessionCalendar` for a supported calendar name."""
    if name == _ALWAYS_OPEN_NAME:
        return AlwaysOpenCalendar()
    if name not in _EXCHANGE_CALENDAR_NAMES:
        supported = ", ".join(sorted(_EXCHANGE_CALENDAR_NAMES | {_ALWAYS_OPEN_NAME}))
        raise CalendarNotFoundError(f"unknown calendar {name!r}; supported: {supported}")
    return ExchangeCalendarAdapter(name)
