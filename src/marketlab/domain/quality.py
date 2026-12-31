"""Data quality validation for market data series.

The validator never repairs, drops or fabricates bars: it inspects the
supplied sequence and returns a :class:`DataQualityReport` describing every
detected problem, each tied to the offending bar time (or to the session open
for calendar gaps). Rules that consume the data decide whether warnings are
acceptable or errors are fatal.

Calendar rules:

* ``off_session`` — a D1 bar's ``open_time`` must equal the session open of
  its venue-local date; any other timeframe must fall inside
  ``[open, close)`` of an open session.
* ``missing_bars`` — every trading session between the venue-local dates of
  the first and last bars must be covered by at least one *usable* bar (a bar
  free of per-bar errors). Sessions whose only bars are corrupt therefore
  surface both the per-bar error and a missing-coverage warning.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, field_validator

if TYPE_CHECKING:
    from marketlab.domain.market_data import Bar
    from marketlab.domain.sessions import SessionCalendar


class Severity(StrEnum):
    """How severely a data quality issue affects downstream use."""

    WARNING = "WARNING"
    ERROR = "ERROR"


def _validate_non_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value


class DataQualityIssue(BaseModel):
    """One problem detected in a market data series.

    ``bar_time`` is the offending bar's UTC ``open_time``; for series-level
    issues (``no_data``) it is ``None`` and for ``missing_bars`` it is the
    missing session's open instant.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    severity: Severity
    bar_time: datetime | None
    message: str

    @field_validator("code", "message")
    @classmethod
    def _check_non_blank(cls, value: str) -> str:
        return _validate_non_blank(value)

    @field_validator("bar_time")
    @classmethod
    def _check_bar_time(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("datetime must be timezone-aware")
        return value.astimezone(UTC)


class DataQualityReport(BaseModel):
    """Immutable collection of issues found by a validation pass."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    issues: tuple[DataQualityIssue, ...] = ()

    @property
    def has_errors(self) -> bool:
        """Return whether any issue is an error (warnings are acceptable)."""
        return any(issue.severity is Severity.ERROR for issue in self.issues)

    def codes(self) -> set[str]:
        """Return the distinct issue codes present in this report."""
        return {issue.code for issue in self.issues}


def _venue_local_date(calendar: SessionCalendar, instant: datetime) -> date:
    """Return the venue-local trading date containing ``instant``.

    The session calendar protocol does not expose a timezone, so the date is
    inferred from the session bounds: the session ``d`` whose half-open
    interval ``[open_time(d), close_time(d))`` contains the instant is the
    bar's venue-local date. Instants outside every session fall back to the
    UTC date; the calendar checks still flag them as off-session.
    """
    utc_date = instant.astimezone(UTC).date()
    for offset in (0, -1, 1):
        candidate = utc_date + timedelta(days=offset)
        if not calendar.is_open_date(candidate):
            continue
        if calendar.open_time(candidate) <= instant < calendar.close_time(candidate):
            return candidate
    return utc_date


def validate_bars(
    bars: Sequence[Bar], calendar: SessionCalendar | None = None
) -> DataQualityReport:
    """Validate a sequence of bars and return a report of all detected issues.

    Per-bar checks (always run): empty input (``no_data``), ordering
    (``non_monotonic`` when a timestamp precedes its predecessor,
    ``duplicate_timestamp`` when a timestamp was already seen), OHLC
    consistency (``invalid_ohlc``), price positivity (``non_positive_price``)
    and volume sign (``negative_volume``). When ``calendar`` is supplied, also
    checks session alignment (``off_session``) and session coverage
    (``missing_bars``).
    """
    # Imported lazily: market_data imports this module for the BarSeries
    # quality field, so a top-level import here would be circular.
    from marketlab.domain.market_data import Timeframe

    bar_sequence = list(bars)
    if not bar_sequence:
        return DataQualityReport(
            issues=(
                DataQualityIssue(
                    code="no_data",
                    severity=Severity.ERROR,
                    bar_time=None,
                    message="no bars were supplied",
                ),
            )
        )

    issues: list[DataQualityIssue] = []
    seen_times: set[datetime] = set()
    covered_dates: set[date] = set()
    all_dates: list[date] = []
    previous_time: datetime | None = None

    for bar in bar_sequence:
        bar_time = bar.open_time

        if bar_time in seen_times:
            issues.append(
                DataQualityIssue(
                    code="duplicate_timestamp",
                    severity=Severity.ERROR,
                    bar_time=bar_time,
                    message=f"duplicate bar timestamp {bar_time.isoformat()}",
                )
            )
        if previous_time is not None and bar_time < previous_time:
            issues.append(
                DataQualityIssue(
                    code="non_monotonic",
                    severity=Severity.ERROR,
                    bar_time=bar_time,
                    message=(
                        f"bar timestamp {bar_time.isoformat()} is earlier than previous bar "
                        f"timestamp {previous_time.isoformat()}"
                    ),
                )
            )
        seen_times.add(bar_time)
        previous_time = bar_time

        prices = (bar.open, bar.high, bar.low, bar.close)
        finite_prices = all(price.is_finite() for price in prices)
        positive_prices = finite_prices and all(price > 0 for price in prices)
        if not positive_prices:
            issues.append(
                DataQualityIssue(
                    code="non_positive_price",
                    severity=Severity.ERROR,
                    bar_time=bar_time,
                    message="open, high, low and close must be finite and strictly positive",
                )
            )

        volume_ok = bar.volume.is_finite() and bar.volume >= 0
        if not volume_ok:
            issues.append(
                DataQualityIssue(
                    code="negative_volume",
                    severity=Severity.ERROR,
                    bar_time=bar_time,
                    message="volume must be finite and non-negative",
                )
            )

        ohlc_ok = finite_prices and not (
            bar.high < max(bar.open, bar.close)
            or bar.low > min(bar.open, bar.close)
            or bar.high < bar.low
        )
        if not ohlc_ok:
            issues.append(
                DataQualityIssue(
                    code="invalid_ohlc",
                    severity=Severity.ERROR,
                    bar_time=bar_time,
                    message=(
                        "OHLC must satisfy high >= max(open, close), "
                        "low <= min(open, close) and high >= low"
                    ),
                )
            )

        local_date = (
            _venue_local_date(calendar, bar_time) if calendar is not None else bar_time.date()
        )
        all_dates.append(local_date)
        if positive_prices and volume_ok and ohlc_ok:
            covered_dates.add(local_date)

        if calendar is not None:
            off_session_message: str | None = None
            if bar.timeframe == Timeframe.D1:
                if not calendar.is_open_date(local_date):
                    off_session_message = (
                        f"{local_date.isoformat()} is not a trading session for {calendar.name}"
                    )
                else:
                    expected_open = calendar.open_time(local_date)
                    if bar_time != expected_open:
                        off_session_message = (
                            f"D1 bar open_time {bar_time.isoformat()} does not match session "
                            f"open {expected_open.isoformat()} for {local_date.isoformat()}"
                        )
            elif not calendar.is_open_at(bar_time):
                off_session_message = (
                    f"intraday bar open_time {bar_time.isoformat()} falls outside a trading "
                    f"session for {calendar.name}"
                )
            if off_session_message is not None:
                issues.append(
                    DataQualityIssue(
                        code="off_session",
                        severity=Severity.WARNING,
                        bar_time=bar_time,
                        message=off_session_message,
                    )
                )

    if calendar is not None:
        for session_date in calendar.sessions(min(all_dates), max(all_dates)):
            if session_date in covered_dates:
                continue
            issues.append(
                DataQualityIssue(
                    code="missing_bars",
                    severity=Severity.WARNING,
                    bar_time=calendar.open_time(session_date),
                    message=f"session {session_date.isoformat()} has no valid bar",
                )
            )

    return DataQualityReport(issues=tuple(issues))
