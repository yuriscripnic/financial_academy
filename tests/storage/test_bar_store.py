"""Tests for the Parquet-backed bar lake."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import marketlab.storage.bar_store as bar_store_module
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

_T = datetime(2024, 1, 3, 13, tzinfo=UTC)
_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 1, 5, tzinfo=UTC)


def _brief_series(close: str = "10.5") -> BarSeries:
    t = datetime(2024, 1, 3, 13, tzinfo=UTC)
    return BarSeries(
        instrument_id="B3:PETR4",
        timeframe=Timeframe.D1,
        bars=[
            Bar(
                instrument_id="B3:PETR4",
                timeframe=Timeframe.D1,
                open_time=t,
                open=Decimal("10.1234567890"),
                high=Decimal("11"),
                low=Decimal("9"),
                close=Decimal(close),
                volume=Decimal("100.5"),
            )
        ],
        provenance=DataProvenance(
            provider_id="yahoo",
            fetched_at=t,
            requested_start=t,
            requested_end=t,
            actual_start=t,
            actual_end=t,
            delay_status=DelayStatus.DELAYED,
            adjustment=AdjustmentPolicy.RAW,
        ),
    )


def _bar(
    t: datetime = _T,
    instrument_id: str = "B3:PETR4",
    timeframe: Timeframe = Timeframe.D1,
    open: str | Decimal = "10.1234567890",
    high: str | Decimal = "11",
    low: str | Decimal = "9",
    close: str | Decimal = "10.5",
    volume: str | Decimal = "100.5",
) -> Bar:
    return Bar(
        instrument_id=instrument_id,
        timeframe=timeframe,
        open_time=t,
        open=Decimal(open),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal(close),
        volume=Decimal(volume),
    )


def _provenance(
    provider_id: str = "yahoo",
    adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
) -> DataProvenance:
    return DataProvenance(
        provider_id=provider_id,
        fetched_at=_T,
        requested_start=_START,
        requested_end=_END,
        actual_start=_T,
        actual_end=_T,
        delay_status=DelayStatus.DELAYED,
        adjustment=adjustment,
    )


def _series(
    bars: list[Bar] | None = None,
    provider_id: str = "yahoo",
    instrument_id: str = "B3:PETR4",
    timeframe: Timeframe = Timeframe.D1,
    adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
) -> BarSeries:
    return BarSeries(
        instrument_id=instrument_id,
        timeframe=timeframe,
        bars=tuple(bars if bars is not None else [_bar()]),
        provenance=_provenance(provider_id=provider_id, adjustment=adjustment),
    )


# ---------------------------------------------------------------------------
# Brief test
# ---------------------------------------------------------------------------


def test_roundtrip_exact_and_adjustments_isolated(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    store.write(_brief_series())
    got = store.read(
        "yahoo",
        "B3:PETR4",
        Timeframe.D1,
        AdjustmentPolicy.RAW,
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 5, tzinfo=UTC),
    )
    assert got is not None
    assert got.bars[0].open == Decimal("10.1234567890") and got.bars[0].close == Decimal("10.5")
    assert got.provenance.provider_id == "yahoo"
    assert (
        store.read(
            "yahoo",
            "B3:PETR4",
            Timeframe.D1,
            AdjustmentPolicy.SPLIT_DIVIDEND,
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 5, tzinfo=UTC),
        )
        is None
    )

# ---------------------------------------------------------------------------
# Layout, schema and metadata
# ---------------------------------------------------------------------------


def test_write_layout_schema_and_metadata(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    original = _brief_series()
    path = store.write(original)
    expected = tmp_path / "yahoo" / "B3" / "PETR4" / "1d" / "raw" / "bars.parquet"
    assert path == expected
    meta_path = expected.parent / "meta.json"
    assert meta_path.is_file()

    table = pq.read_table(path)
    assert table.schema.names == [
        "open_time",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "instrument_id",
        "timeframe",
    ]
    assert table.schema.field("open_time").type == pa.int64()
    for name in ("open", "high", "low", "close", "volume"):
        assert table.schema.field(name).type == pa.decimal128(28, 10)
    assert table.schema.field("instrument_id").type == pa.string()
    assert table.schema.field("timeframe").type == pa.string()

    row = table.to_pylist()[0]
    assert row["open_time"] == 1704286800000
    assert row["instrument_id"] == "B3:PETR4"
    assert row["timeframe"] == "1d"

    meta = DataProvenance.model_validate_json(meta_path.read_text(encoding="utf-8"))
    assert meta == original.provenance


def test_read_accepts_string_enum_values(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    store.write(_brief_series())
    got = store.read("yahoo", "B3:PETR4", "1d", "raw", _START, _END)  # type: ignore[arg-type]
    assert got is not None
    assert got.bars[0].close == Decimal("10.5")


# ---------------------------------------------------------------------------
# Decimal exactness and validation
# ---------------------------------------------------------------------------


def test_decimal_scale_ten_is_preserved_exactly(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    store.write(_brief_series())
    got = store.read("yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END)
    assert got is not None
    assert str(got.bars[0].open) == "10.1234567890"


@pytest.mark.parametrize("field", ["open", "high", "low", "close", "volume"])
@pytest.mark.parametrize("raw_value", ["1.12345678901", "1e18", "-1e18"])
def test_write_rejects_unrepresentable_decimals_without_touching_store(
    tmp_path: Path, field: str, raw_value: str
):
    store = ParquetBarStore(tmp_path)
    series = _series(bars=[_bar(**{field: raw_value})], provider_id="bad")
    with pytest.raises(DomainError):
        store.write(series)
    assert not (tmp_path / "bad").exists()


def test_write_rejects_unsafe_provider_id(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    base = _brief_series()
    for provider_id in ("../escape", "a/b", "", "   ", ".."):
        series = base.model_copy(
            update={
                "provenance": base.provenance.model_copy(update={"provider_id": provider_id})
            }
        )
        with pytest.raises(DomainError):
            store.write(series)
    assert not (tmp_path.parent / "escape").exists()

# ---------------------------------------------------------------------------
# Reading: missing files, filtering, ordering, empty windows
# ---------------------------------------------------------------------------


def test_read_missing_file_returns_none(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    assert (
        store.read("yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END) is None
    )


@pytest.mark.parametrize(
    "instrument_id", ["PETR4", "B3:", ":PETR4", "B3:PETR4:EXTRA", "B3:PETR/4", "B3:..", "B3:\\x", "B3:*"]
)
def test_malformed_instrument_id_raises_domain_error(tmp_path: Path, instrument_id: str):
    store = ParquetBarStore(tmp_path)
    with pytest.raises(DomainError):
        store.read("yahoo", instrument_id, Timeframe.D1, AdjustmentPolicy.RAW, _START, _END)


@pytest.mark.parametrize("provider_id", ["", "   ", "..", "a/b", "a\\b"])
def test_unsafe_provider_id_on_read_raises_domain_error(tmp_path: Path, provider_id: str):
    store = ParquetBarStore(tmp_path)
    with pytest.raises(DomainError):
        store.read(provider_id, "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END)


def test_read_filters_inclusively_and_sorts_ascending(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    t0 = datetime(2024, 1, 3, 13, tzinfo=UTC)
    bars = [
        _bar(t=t0 + timedelta(days=2), close="12"),
        _bar(t=t0, close="10"),
        _bar(t=t0 + timedelta(days=4), close="14"),
        _bar(t=t0 + timedelta(days=1), close="11"),
    ]
    store.write(_series(bars=bars))

    got = store.read(
        "yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, t0, t0 + timedelta(days=2)
    )
    assert got is not None
    assert [bar.open_time for bar in got.bars] == [
        t0,
        t0 + timedelta(days=1),
        t0 + timedelta(days=2),
    ]
    assert [bar.close for bar in got.bars] == [Decimal("10"), Decimal("11"), Decimal("12")]

    table = pq.read_table(tmp_path / "yahoo" / "B3" / "PETR4" / "1d" / "raw" / "bars.parquet")
    stored_times = table.column("open_time").to_pylist()
    assert stored_times == sorted(stored_times)


def test_read_empty_window_returns_series_with_no_data_quality(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    original = _brief_series()
    store.write(original)
    got = store.read(
        "yahoo",
        "B3:PETR4",
        Timeframe.D1,
        AdjustmentPolicy.RAW,
        datetime(2025, 1, 1, tzinfo=UTC),
        datetime(2025, 1, 5, tzinfo=UTC),
    )
    assert got is not None
    assert got.bars == ()
    assert got.provenance == original.provenance
    assert got.quality is not None
    assert "no_data" in got.quality.codes()


def test_read_rejects_naive_range_boundaries(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    store.write(_brief_series())
    with pytest.raises(DomainError):
        store.read(
            "yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, datetime(2024, 1, 1), _END
        )


def test_provenance_embedded_in_parquet_survives_meta_deletion(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    original = _brief_series()
    path = store.write(original)
    table = pq.read_table(path)
    assert b"marketlab.provenance" in (table.schema.metadata or {})
    meta_path = path.parent / "meta.json"
    assert meta_path.is_file()
    meta_path.unlink()

    got = store.read("yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END)
    assert got is not None
    assert got.provenance == original.provenance
    assert got.bars[0].close == Decimal("10.5")


def test_read_falls_back_to_meta_json_for_legacy_parquet(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    original = _brief_series()
    path = store.write(original)
    legacy = pq.read_table(path).replace_schema_metadata(None)
    pq.write_table(legacy, path)

    got = store.read("yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END)
    assert got is not None
    assert got.provenance == original.provenance

    (path.parent / "meta.json").unlink()
    with pytest.raises(DomainError):
        store.read("yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END)


# ---------------------------------------------------------------------------
# Provenance, adjustments, overwrite behaviour
# ---------------------------------------------------------------------------


def test_provenance_roundtrips_exactly(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    provenance = DataProvenance(
        provider_id="yahoo",
        fetched_at=_T,
        requested_start=_START,
        requested_end=_END,
        actual_start=_T,
        actual_end=_T,
        timezone="America/Sao_Paulo",
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
        served_from_cache=True,
    )
    series = BarSeries(
        instrument_id="B3:PETR4",
        timeframe=Timeframe.D1,
        bars=(_bar(),),
        provenance=provenance,
    )
    store.write(series)
    fresh = ParquetBarStore(tmp_path)
    got = fresh.read("yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END)
    assert got is not None
    assert got.provenance == provenance


def test_adjustments_and_timeframes_are_isolated(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    raw = _brief_series()
    split = raw.model_copy(
        update={
            "provenance": raw.provenance.model_copy(
                update={"adjustment": AdjustmentPolicy.SPLIT}
            )
        }
    )
    store.write(split)
    assert (tmp_path / "yahoo" / "B3" / "PETR4" / "1d" / "split" / "bars.parquet").is_file()
    assert (
        store.read("yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END) is None
    )

    store.write(raw)
    assert (
        store.read("yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END)
        is not None
    )
    assert (
        store.read("yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.SPLIT, _START, _END)
        is not None
    )

    h1_bar = _bar(timeframe=Timeframe.H1)
    h1 = BarSeries(
        instrument_id="B3:PETR4",
        timeframe=Timeframe.H1,
        bars=(h1_bar,),
        provenance=raw.provenance,
    )
    store.write(h1)
    assert (tmp_path / "yahoo" / "B3" / "PETR4" / "1h" / "raw" / "bars.parquet").is_file()
    got_h1 = store.read("yahoo", "B3:PETR4", Timeframe.H1, AdjustmentPolicy.RAW, _START, _END)
    assert got_h1 is not None
    assert got_h1.bars[0].timeframe is Timeframe.H1


def test_write_overwrites_and_leaves_no_temp_files(tmp_path: Path):
    store = ParquetBarStore(tmp_path)
    store.write(_brief_series(close="10.5"))
    store.write(_brief_series(close="20.0"))
    got = store.read("yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END)
    assert got is not None
    assert got.bars[0].close == Decimal("20.0")
    directory = tmp_path / "yahoo" / "B3" / "PETR4" / "1d" / "raw"
    assert sorted(path.name for path in directory.iterdir()) == ["bars.parquet", "meta.json"]


def test_interleaved_concurrent_writes_use_unique_temps_and_stay_consistent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    store = ParquetBarStore(tmp_path)
    real_write_table = bar_store_module.pq.write_table
    barrier = threading.Barrier(2, timeout=5)
    lock = threading.Lock()
    temp_paths: list[Path] = []

    def coordinated_write_table(table, where, *args, **kwargs):
        with lock:
            temp_paths.append(Path(where))
        barrier.wait()
        return real_write_table(table, where, *args, **kwargs)

    monkeypatch.setattr(bar_store_module.pq, "write_table", coordinated_write_table)

    def run(close: str, fetched_at: datetime) -> Path:
        base = _series(bars=[_bar(close=close)], provider_id="yahoo")
        series = base.model_copy(
            update={"provenance": base.provenance.model_copy(update={"fetched_at": fetched_at})}
        )
        return store.write(series)

    fetched_a = datetime(2024, 1, 3, 13, 1, tzinfo=UTC)
    fetched_b = datetime(2024, 1, 3, 13, 2, tzinfo=UTC)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [
            future.result(timeout=10)
            for future in (
                pool.submit(run, "10.5", fetched_a),
                pool.submit(run, "20.5", fetched_b),
            )
        ]

    assert results[0] == results[1]
    assert len(temp_paths) == 2
    assert len(set(temp_paths)) == 2
    assert all(path.parent == results[0].parent for path in temp_paths)
    assert all(path.name != "bars.parquet" and path.name != "meta.json" for path in temp_paths)

    got = store.read("yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END)
    assert got is not None
    expected_fetched = {Decimal("10.5"): fetched_a, Decimal("20.5"): fetched_b}
    assert got.bars[0].close in expected_fetched
    assert got.provenance.fetched_at == expected_fetched[got.bars[0].close]

    # Delete the compatibility meta.json and confirm the embedded provenance matches.
    (results[0].parent / "meta.json").unlink()
    reloaded = store.read("yahoo", "B3:PETR4", Timeframe.D1, AdjustmentPolicy.RAW, _START, _END)
    assert reloaded is not None
    assert reloaded.provenance == got.provenance
    assert reloaded.bars == got.bars
    assert sorted(path.name for path in results[0].parent.iterdir()) == ["bars.parquet"]



