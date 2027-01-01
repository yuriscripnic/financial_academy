"""Parquet-backed local bar lake with exact decimal storage.

Layout:
``<root>/<provider_id>/<namespace>/<symbol>/<timeframe>/<adjustment>/bars.parquet``
with ``meta.json`` alongside holding a compatibility copy of the
:class:`DataProvenance` JSON.

Provenance is embedded in the Parquet schema metadata under the
``marketlab.provenance`` key, so the single atomic ``os.replace`` of the
Parquet file publishes bars and provenance together. ``meta.json`` is written
best-effort as a compatibility copy; reads prefer the embedded metadata. Each
write uses unique temporary files in the target directory, so concurrent
writers to the same key do not collide.

Prices and volumes are stored as ``decimal128(28, 10)``. Values that cannot be
represented exactly (non-finite, more than 10 fractional digits, or absolute
value >= 10**18) raise :class:`DomainError` instead of being rounded or
truncated. Timestamps are stored as UTC epoch milliseconds; sub-millisecond
precision is truncated because bar timestamps are minute-aligned in practice.

``read`` returns ``None`` when no ``bars.parquet`` exists for the requested
key. When the file exists but the inclusive ``[start, end]`` window contains
no bars, an empty ``BarSeries`` is returned with the stored provenance and a
``validate_bars`` quality report (which reports ``no_data``).
"""

from __future__ import annotations

import os
import tempfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]

from marketlab.domain.errors import DomainError
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    Bar,
    BarSeries,
    DataProvenance,
    Timeframe,
)
from marketlab.domain.quality import validate_bars

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_DECIMAL_QUANTUM = Decimal("0.0000000001")
_MAX_ABS_DECIMAL = Decimal(10) ** 18
_DECIMAL_FIELDS = ("open", "high", "low", "close", "volume")
_PARQUET_NAME = "bars.parquet"
_META_NAME = "meta.json"
_PROVENANCE_METADATA_KEY = b"marketlab.provenance"


def _make_temp_path(directory: Path, name: str) -> Path:
    """Create a unique temporary file path in ``directory``."""
    fd, raw_path = tempfile.mkstemp(dir=directory, prefix=f".{name}.", suffix=".tmp")
    os.close(fd)
    return Path(raw_path)


def parse_instrument_id(instrument_id: str) -> tuple[str, str]:
    """Split ``NAMESPACE:SYMBOL`` and validate path-safe segments."""
    parts = instrument_id.split(":")
    if len(parts) != 2:
        raise DomainError(
            f"malformed instrument_id {instrument_id!r}: expected 'NAMESPACE:SYMBOL'"
        )
    namespace, symbol = parts
    for label, part in (("namespace", namespace), ("symbol", symbol)):
        if (
            not part
            or "/" in part
            or "\\" in part
            or part in {".", ".."}
            or any(char in part for char in "*?[]")
        ):
            raise DomainError(f"malformed instrument_id {instrument_id!r}: invalid {label}")
    return namespace, symbol


def _validate_segment(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DomainError(f"{name} must be a non-blank string")
    if "/" in value or "\\" in value or value in {".", ".."} or "\x00" in value:
        raise DomainError(f"{name} {value!r} is not a safe path segment")
    return value


def _to_storage_decimal(value: Decimal, field: str) -> Decimal:
    if not value.is_finite():
        raise DomainError(f"{field} must be finite, got {value!r}")
    try:
        quantized = value.quantize(_DECIMAL_QUANTUM)
    except InvalidOperation as exc:
        raise DomainError(f"{field} value {value!r} does not fit decimal128(28, 10)") from exc
    if quantized != value:
        raise DomainError(
            f"{field} value {value!r} exceeds the 10-decimal storage scale; refusing to round"
        )
    if abs(quantized) >= _MAX_ABS_DECIMAL:
        raise DomainError(f"{field} value {value!r} exceeds decimal128(28, 10) range")
    return quantized


def _to_epoch_ms(value: datetime) -> int:
    delta = value.astimezone(UTC) - _EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1000 + delta.microseconds // 1000


def _from_epoch_ms(milliseconds: int) -> datetime:
    return _EPOCH + timedelta(milliseconds=milliseconds)


def _require_aware_utc(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise DomainError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


class ParquetBarStore:
    """Read/write :class:`BarSeries` as Parquet files under ``root``."""

    def __init__(self, root: Path) -> None:
        self._root = Path(root)

    @property
    def root(self) -> Path:
        return self._root

    def _series_dir(
        self,
        provider_id: str,
        instrument_id: str,
        timeframe: Timeframe | str,
        adjustment: AdjustmentPolicy | str,
    ) -> Path:
        provider_segment = _validate_segment(provider_id, "provider_id")
        namespace, symbol = parse_instrument_id(instrument_id)
        try:
            timeframe_value = Timeframe(timeframe).value
            adjustment_value = AdjustmentPolicy(adjustment).value
        except ValueError as exc:
            raise DomainError(f"invalid timeframe or adjustment: {exc}") from exc
        return (
            self._root
            / provider_segment
            / namespace
            / symbol
            / timeframe_value
            / adjustment_value
        )

    def write(self, series: BarSeries) -> Path:
        """Persist ``series`` atomically-ish and return the Parquet path."""
        directory = self._series_dir(
            series.provenance.provider_id,
            series.instrument_id,
            series.timeframe,
            series.provenance.adjustment,
        )
        bars = sorted(series.bars, key=lambda bar: bar.open_time)
        # Validate every decimal before touching the filesystem.
        columns: dict[str, list[object]] = {field: [] for field in _DECIMAL_FIELDS}
        for bar in bars:
            for field in _DECIMAL_FIELDS:
                columns[field].append(_to_storage_decimal(getattr(bar, field), field))

        provenance_json = series.provenance.model_dump_json()
        table = pa.table(
            {
                "open_time": pa.array(
                    [_to_epoch_ms(bar.open_time) for bar in bars], type=pa.int64()
                ),
                **{
                    field: pa.array(columns[field], type=pa.decimal128(28, 10))
                    for field in _DECIMAL_FIELDS
                },
                "instrument_id": pa.array(
                    [bar.instrument_id for bar in bars], type=pa.string()
                ),
                "timeframe": pa.array([bar.timeframe.value for bar in bars], type=pa.string()),
            }
        ).replace_schema_metadata(
            {_PROVENANCE_METADATA_KEY: provenance_json.encode("utf-8")}
        )

        directory.mkdir(parents=True, exist_ok=True)
        parquet_path = directory / _PARQUET_NAME
        meta_path = directory / _META_NAME

        tmp_parquet = _make_temp_path(directory, _PARQUET_NAME)
        try:
            pq.write_table(table, tmp_parquet)
            tmp_parquet.replace(parquet_path)
        finally:
            tmp_parquet.unlink(missing_ok=True)

        tmp_meta: Path | None = None
        try:
            tmp_meta = _make_temp_path(directory, _META_NAME)
            tmp_meta.write_text(provenance_json, encoding="utf-8")
            tmp_meta.replace(meta_path)
        except OSError:
            # meta.json is a compatibility copy; provenance is embedded in Parquet.
            pass
        finally:
            if tmp_meta is not None:
                tmp_meta.unlink(missing_ok=True)
        return parquet_path

    def read(
        self,
        provider_id: str,
        instrument_id: str,
        timeframe: Timeframe,
        adjustment: AdjustmentPolicy,
        start: datetime,
        end: datetime,
    ) -> BarSeries | None:
        """Read bars in the inclusive ``[start, end]`` window, or ``None``."""
        directory = self._series_dir(provider_id, instrument_id, timeframe, adjustment)
        parquet_path = directory / _PARQUET_NAME
        if not parquet_path.is_file():
            return None
        meta_path = directory / _META_NAME
        start_utc = _require_aware_utc(start, "start")
        end_utc = _require_aware_utc(end, "end")

        table = pq.read_table(parquet_path)
        schema_metadata = table.schema.metadata or {}
        raw_provenance = schema_metadata.get(_PROVENANCE_METADATA_KEY)
        if raw_provenance is not None:
            provenance = DataProvenance.model_validate_json(raw_provenance.decode("utf-8"))
        elif meta_path.is_file():
            provenance = DataProvenance.model_validate_json(
                meta_path.read_text(encoding="utf-8")
            )
        else:
            raise DomainError(f"bar store provenance missing for {parquet_path}")
        bars: list[Bar] = []
        for row in table.to_pylist():
            open_time = _from_epoch_ms(row["open_time"])
            if not (start_utc <= open_time <= end_utc):
                continue
            bars.append(
                Bar(
                    instrument_id=row["instrument_id"],
                    timeframe=Timeframe(row["timeframe"]),
                    open_time=open_time,
                    open=Decimal(str(row["open"])),
                    high=Decimal(str(row["high"])),
                    low=Decimal(str(row["low"])),
                    close=Decimal(str(row["close"])),
                    volume=Decimal(str(row["volume"])),
                )
            )
        bars.sort(key=lambda bar: bar.open_time)
        return BarSeries(
            instrument_id=instrument_id,
            timeframe=Timeframe(timeframe),
            bars=tuple(bars),
            provenance=provenance,
            quality=validate_bars(bars),
        )


