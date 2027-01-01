"""Benchmark equity-curve helpers.

``cdi_equity_curve`` turns a sourced daily CDI series (percent per day) into an
accumulated index aligned to equity-curve timestamps. The accrual convention is
deliberately strict: at a timestamp, the curve compounds every CDI point whose
calendar date is *strictly before* the timestamp's UTC date. A CDI point
observed on the same date as a mark-to-market timestamp is therefore only
applied from the following UTC date onward, matching the end-of-day nature of
the BCB daily series.

No market values are fabricated: an empty points sequence yields a constant
curve at ``start_value`` and an empty timestamps sequence yields an empty
float series indexed by a UTC ``DatetimeIndex``.
"""

from __future__ import annotations

import bisect
import math
import numbers
from collections.abc import Sequence
from datetime import UTC, datetime

import pandas as pd

from marketlab.ports.market_data import MacroSeriesPoint


def _validate_start_value(start_value: float) -> float:
    if isinstance(start_value, bool) or not isinstance(start_value, numbers.Real):
        raise ValueError(
            f"start_value must be a finite positive number, got {start_value!r}"
        )
    value = float(start_value)
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError(
            f"start_value must be finite and positive, got {start_value!r}"
        )
    return value


def cdi_equity_curve(
    points: Sequence[MacroSeriesPoint],
    timestamps: Sequence[datetime],
    start_value: float = 100.0,
) -> pd.Series:
    """Return a synthetic CDI index value at each equity timestamp.

    For each timestamp ``t`` the value is::

        start_value * prod(1 + point.value / 100 for point in points
                           if point.date < t.astimezone(UTC).date())

    ``points`` are sorted by date before compounding (the input order is not
    trusted). ``timestamps`` must be timezone-aware; naive timestamps raise
    :class:`ValueError`. The returned series is indexed by the timestamps in
    UTC order of presentation (input order is preserved) with float values.
    """
    base = _validate_start_value(start_value)
    utc_timestamps: list[datetime] = []
    for timestamp in timestamps:
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("timestamps must be timezone-aware")
        utc_timestamps.append(timestamp.astimezone(UTC))

    index = pd.DatetimeIndex(utc_timestamps, tz=UTC, name="timestamp")
    if not utc_timestamps:
        return pd.Series([], index=index, dtype=float, name="cdi_equity")

    sorted_points = sorted(points, key=lambda point: point.date)
    point_dates = [point.date for point in sorted_points]
    factors: list[float] = [base]
    for point in sorted_points:
        factors.append(factors[-1] * (1.0 + float(point.value) / 100.0))

    values = [
        factors[bisect.bisect_left(point_dates, timestamp.date())]
        for timestamp in utc_timestamps
    ]
    return pd.Series(values, index=index, dtype=float, name="cdi_equity")
