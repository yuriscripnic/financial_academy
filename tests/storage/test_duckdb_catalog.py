"""Tests for the DuckDB catalog over the Parquet bar lake."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from marketlab.domain.errors import DomainError
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    Bar,
    BarSeries,
    DataProvenance,
    DelayStatus,
    Timeframe,
)
from marketlab.storage.bar_store import ParquetBarStore
from marketlab.storage.duckdb_catalog import DuckDBCatalog

_T = datetime(2024, 1, 3, 13, tzinfo=UTC)
_COLUMNS = [
    "provider_id",
    "instrument_id",
    "open_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
]


def _series(
    provider_id: str = "yahoo",
    t: datetime = _T,
    close: str = "10.5",
    instrument_id: str = "B3:PETR4",
    timeframe: Timeframe = Timeframe.D1,
    adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
) -> BarSeries:
    bar = Bar(
        instrument_id=instrument_id,
        timeframe=timeframe,
        open_time=t,
        open=Decimal("10.1234567890"),
        high=Decimal("11"),
        low=Decimal("9"),
        close=Decimal(close),
        volume=Decimal("100.5"),
    )
    provenance = DataProvenance(
        provider_id=provider_id,
        fetched_at=t,
        requested_start=t,
        requested_end=t,
        actual_start=t,
        actual_end=t,
        delay_status=DelayStatus.DELAYED,
        adjustment=adjustment,
    )
    return BarSeries(
        instrument_id=instrument_id, timeframe=timeframe, bars=[bar], provenance=provenance
    )


def test_query_bars_returns_rows_from_two_providers(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    store.write(_series(provider_id="yahoo", t=_T, close="10.5"))
    store.write(_series(provider_id="binance", t=_T + timedelta(days=1), close="11.5"))

    df = DuckDBCatalog().query_bars(tmp_path, "B3:PETR4", "1d", "raw")

    assert list(df.columns) == _COLUMNS
    assert isinstance(df["open_time"].dtype, pd.DatetimeTZDtype)
    assert str(df["open_time"].dtype.tz) == "UTC"
    assert df["provider_id"].tolist() == ["yahoo", "binance"]
    assert df["instrument_id"].tolist() == ["B3:PETR4", "B3:PETR4"]
    assert pd.to_datetime(df["open_time"], utc=True).tolist() == [
        pd.Timestamp(_T),
        pd.Timestamp(_T + timedelta(days=1)),
    ]
    assert df["open"].tolist() == [Decimal("10.1234567890"), Decimal("10.1234567890")]
    assert df["high"].tolist() == [Decimal("11"), Decimal("11")]
    assert df["low"].tolist() == [Decimal("9"), Decimal("9")]
    assert df["close"].tolist() == [Decimal("10.5"), Decimal("11.5")]
    assert df["volume"].tolist() == [Decimal("100.5"), Decimal("100.5")]


def test_query_bars_sorts_by_time_then_provider_and_accepts_enums(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    store.write(_series(provider_id="yahoo", t=_T))
    store.write(_series(provider_id="binance", t=_T))

    df = DuckDBCatalog().query_bars(tmp_path, "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW)
    assert df["provider_id"].tolist() == ["binance", "yahoo"]
    assert df["open_time"].nunique() == 1


def test_query_bars_filters_instrument_timeframe_and_adjustment(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    store.write(_series(provider_id="yahoo", t=_T, close="10"))
    store.write(
        _series(provider_id="yahoo", t=_T + timedelta(hours=1), close="11", timeframe=Timeframe.H1)
    )
    store.write(
        _series(
            provider_id="yahoo",
            t=_T + timedelta(days=1),
            close="12",
            adjustment=AdjustmentPolicy.SPLIT,
        )
    )
    store.write(
        _series(
            provider_id="yahoo", t=_T + timedelta(days=2), close="13", instrument_id="B3:VALE3"
        )
    )

    catalog = DuckDBCatalog()
    assert catalog.query_bars(tmp_path, "B3:PETR4", "1d", "raw")["close"].tolist() == [
        Decimal("10")
    ]
    assert catalog.query_bars(tmp_path, "B3:PETR4", "1d", "split")["close"].tolist() == [
        Decimal("12")
    ]
    assert catalog.query_bars(tmp_path, "B3:PETR4", "1h", "raw")["close"].tolist() == [
        Decimal("11")
    ]
    assert catalog.query_bars(tmp_path, "B3:VALE3", "1d", "raw")["close"].tolist() == [
        Decimal("13")
    ]


def test_query_bars_no_files_returns_empty_frame_with_columns(tmp_path: Path):
    catalog = DuckDBCatalog()
    df = catalog.query_bars(tmp_path, "B3:VALE3", "1d", "raw")
    assert df.empty
    assert list(df.columns) == _COLUMNS
    assert isinstance(df["open_time"].dtype, pd.DatetimeTZDtype)
    assert str(df["open_time"].dtype.tz) == "UTC"

    missing = catalog.query_bars(tmp_path / "missing", "B3:VALE3", "1d", "raw")
    assert missing.empty
    assert list(missing.columns) == _COLUMNS
    assert isinstance(missing["open_time"].dtype, pd.DatetimeTZDtype)
    assert str(missing["open_time"].dtype.tz) == "UTC"


def test_query_bars_accepts_file_database_path(tmp_path: Path):
    root = tmp_path / "lake"
    ParquetBarStore(root).write(_series())
    catalog = DuckDBCatalog(str(tmp_path / "catalog.duckdb"))
    df = catalog.query_bars(root, "B3:PETR4", "1d", "raw")
    assert len(df) == 1
    assert df["provider_id"].iloc[0] == "yahoo"


@pytest.mark.parametrize(
    "instrument_id", ["PETR4", "B3:", ":PETR4", "B3:PETR4:EXTRA", "B3:PETR/4", "B3:..", "B3:*"]
)
def test_query_bars_rejects_malformed_instrument_id(tmp_path: Path, instrument_id: str):
    with pytest.raises(DomainError):
        DuckDBCatalog().query_bars(tmp_path, instrument_id, "1d", "raw")


def test_query_bars_rejects_unknown_timeframe_or_adjustment(tmp_path: Path):
    catalog = DuckDBCatalog()
    with pytest.raises(ValueError):
        catalog.query_bars(tmp_path, "B3:PETR4", "2h", "raw")
    with pytest.raises(ValueError):
        catalog.query_bars(tmp_path, "B3:PETR4", "1d", "weird")

