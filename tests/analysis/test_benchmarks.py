# ruff: noqa: UP017, I001, E401  # brief test verbatim
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pandas as pd
import pytest

from marketlab.analysis.benchmarks import cdi_equity_curve
from marketlab.ports.market_data import MacroSeriesPoint


# Brief test (verbatim)
def test_cdi_equity_curve_compounds_strictly_before_timestamp_date():
    pts = [MacroSeriesPoint(date=date(2024, 1, 2), value=0.05), MacroSeriesPoint(date=date(2024, 1, 3), value=0.05)]
    ts = [datetime(2024, 1, 2, 13, tzinfo=timezone.utc), datetime(2024, 1, 3, 13, tzinfo=timezone.utc),
          datetime(2024, 1, 4, 13, tzinfo=timezone.utc)]
    s = cdi_equity_curve(pts, ts)
    assert s.iloc[0] == pytest.approx(100.0)
    assert s.iloc[1] == pytest.approx(100.05)
    assert s.iloc[2] == pytest.approx(100.100025)


# ---------------------------------------------------------------------------
# Additional coverage beyond the brief's pinned test.
# ---------------------------------------------------------------------------


def test_empty_timestamps_return_empty_float_series():
    pts = [MacroSeriesPoint(date=date(2024, 1, 2), value=Decimal("0.05"))]
    s = cdi_equity_curve(pts, [])
    assert s.empty
    assert s.dtype == float
    assert isinstance(s.index, pd.DatetimeIndex)
    assert str(s.index.tz) == "UTC"


def test_empty_points_return_constant_start_value():
    ts = [
        datetime(2024, 1, 2, 13, tzinfo=UTC),
        datetime(2024, 1, 4, 13, tzinfo=UTC),
    ]
    s = cdi_equity_curve([], ts, start_value=250.0)
    assert list(s) == pytest.approx([250.0, 250.0])
    assert list(s.index) == [pd.Timestamp(ts[0]), pd.Timestamp(ts[1])]
    assert str(s.index.tz) == "UTC"


def test_naive_timestamps_raise_value_error():
    with pytest.raises(ValueError, match="timezone-aware"):
        cdi_equity_curve([], [datetime(2024, 1, 2, 13)])


@pytest.mark.parametrize(
    "bad", [0.0, -1.0, float("nan"), float("inf"), float("-inf")]
)
def test_invalid_start_value_raises_value_error(bad: float):
    with pytest.raises(ValueError, match="start_value"):
        cdi_equity_curve(
            [], [datetime(2024, 1, 2, 13, tzinfo=UTC)], start_value=bad
        )


def test_bool_start_value_is_rejected():
    with pytest.raises(ValueError, match="start_value"):
        cdi_equity_curve([], [datetime(2024, 1, 2, 13, tzinfo=UTC)], start_value=True)


def test_points_are_sorted_by_date_before_compounding():
    pts = [
        MacroSeriesPoint(date=date(2024, 1, 3), value=Decimal("0.05")),
        MacroSeriesPoint(date=date(2024, 1, 2), value=Decimal("0.05")),
    ]
    ts = [
        datetime(2024, 1, 2, 13, tzinfo=UTC),
        datetime(2024, 1, 3, 13, tzinfo=UTC),
        datetime(2024, 1, 4, 13, tzinfo=UTC),
    ]
    s = cdi_equity_curve(pts, ts)
    assert list(s) == pytest.approx([100.0, 100.05, 100.100025])


def test_cutoff_uses_timestamp_utc_date_not_local_date():
    pts = [MacroSeriesPoint(date=date(2024, 1, 2), value=Decimal("0.05"))]
    # 2024-01-03 01:00 UTC is still 2024-01-02 in Brazil (UTC-3), but the
    # cutoff uses the UTC date, so the Jan 2 point is included.
    ts = [datetime(2024, 1, 3, 1, 0, tzinfo=UTC)]
    s = cdi_equity_curve(pts, ts)
    assert s.iloc[0] == pytest.approx(100.05)


def test_non_utc_aware_timestamps_are_converted_to_utc_index():
    sao_paulo = datetime(
        2024, 1, 3, 22, 0, tzinfo=timezone(timedelta(hours=-3))
    )
    expected_utc = datetime(2024, 1, 4, 1, 0, tzinfo=UTC)
    ts = [sao_paulo]
    pts = [MacroSeriesPoint(date=date(2024, 1, 3), value=Decimal("0.05"))]
    s = cdi_equity_curve(pts, ts)
    assert str(s.index.tz) == "UTC"
    assert s.index[0] == pd.Timestamp(expected_utc)
    # UTC date is 2024-01-04, so the Jan 3 point is strictly before it.
    assert s.iloc[0] == pytest.approx(100.05)


def test_result_index_preserves_timestamp_order():
    ts = [
        datetime(2024, 1, 4, 13, tzinfo=UTC),
        datetime(2024, 1, 2, 13, tzinfo=UTC),
    ]
    pts = [MacroSeriesPoint(date=date(2024, 1, 2), value=Decimal("0.05"))]
    s = cdi_equity_curve(pts, ts)
    assert list(s.index) == [pd.Timestamp(ts[0]), pd.Timestamp(ts[1])]
    assert list(s) == pytest.approx([100.05, 100.0])


def test_custom_start_value_scales_curve():
    pts = [MacroSeriesPoint(date=date(2024, 1, 2), value=Decimal("1.0"))]
    ts = [datetime(2024, 1, 3, 13, tzinfo=UTC)]
    s = cdi_equity_curve(pts, ts, start_value=50.0)
    assert s.iloc[0] == pytest.approx(50.5)
