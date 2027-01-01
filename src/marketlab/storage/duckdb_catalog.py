"""DuckDB catalog for querying the Parquet bar lake across providers.

``query_bars`` locates ``<root>/*/<namespace>/<symbol>/<timeframe>/<adjustment>/bars.parquet``
files, reads them with DuckDB (``read_parquet(..., filename=true,
hive_partitioning=false)``), derives ``provider_id`` from the path segment
after ``root`` and returns a pandas DataFrame ordered by ``open_time`` then
``provider_id``. Decimal columns stay exact :class:`~decimal.Decimal` objects
via Arrow conversion, and ``open_time`` is returned as a timezone-aware UTC
pandas timestamp (``datetime64[us, UTC]``) matching the stored epoch
milliseconds; the connection's session timezone is pinned to UTC.

When no files match, an empty DataFrame with the expected columns is returned
rather than raising, so callers can treat missing data uniformly.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from marketlab.domain.market_data import AdjustmentPolicy, Timeframe
from marketlab.storage.bar_store import parse_instrument_id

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

_EMPTY_QUERY = """
SELECT
    CAST(NULL AS VARCHAR) AS provider_id,
    CAST(NULL AS VARCHAR) AS instrument_id,
    timezone('UTC', epoch_ms(CAST(NULL AS BIGINT))) AS open_time,
    CAST(NULL AS DECIMAL(28, 10)) AS open,
    CAST(NULL AS DECIMAL(28, 10)) AS high,
    CAST(NULL AS DECIMAL(28, 10)) AS low,
    CAST(NULL AS DECIMAL(28, 10)) AS close,
    CAST(NULL AS DECIMAL(28, 10)) AS volume
WHERE FALSE
"""

_BARS_QUERY = """
SELECT
    split_part(split_part(filename, ?, 2), '/', 1) AS provider_id,
    instrument_id,
    timezone('UTC', epoch_ms(open_time)) AS open_time,
    open,
    high,
    low,
    close,
    volume
FROM read_parquet(?, filename=true, hive_partitioning=false)
ORDER BY open_time, provider_id
"""


class DuckDBCatalog:
    """Read-only query facade over a Parquet bar lake."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._db_path = db_path

    def query_bars(
        self,
        root: Path,
        instrument_id: str,
        timeframe: str,
        adjustment: str,
    ) -> pd.DataFrame:
        """Return all providers' bars for one instrument/timeframe/adjustment."""
        namespace, symbol = parse_instrument_id(instrument_id)
        timeframe_value = Timeframe(timeframe).value
        adjustment_value = AdjustmentPolicy(adjustment).value

        root_path = Path(root).resolve()
        files: list[str] = []
        if root_path.is_dir():
            pattern = f"*/{namespace}/{symbol}/{timeframe_value}/{adjustment_value}/bars.parquet"
            files = sorted(str(path) for path in root_path.glob(pattern) if path.is_file())

        con = duckdb.connect(self._db_path)
        try:
            con.execute("SET TimeZone = 'UTC'")
            if not files:
                empty: pd.DataFrame = con.sql(_EMPTY_QUERY).to_arrow_table().to_pandas()
                return empty
            prefix = root_path.as_posix().rstrip("/") + "/"
            table = con.sql(_BARS_QUERY, params=[prefix, files]).to_arrow_table()
            frame: pd.DataFrame = table.to_pandas()
            return frame
        finally:
            con.close()
