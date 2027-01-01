"""Pure view-model helpers used by the Streamlit pages.

All formatting is deterministic and pt-BR oriented; no values are invented.
``bars_frame`` returns a UTC ``DatetimeIndex`` named ``open_time`` and an
extra ``open_time_utc`` column holding ISO 8601 strings.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC

import pandas as pd

from marketlab.case_study.service import CaseStudyResult
from marketlab.domain.market_data import Bar, BarSeries, DataProvenance
from marketlab.domain.money import Money

_PRICE_COLUMNS: tuple[str, ...] = ("open", "high", "low", "close", "volume")


def bars_frame(bars: Sequence[Bar]) -> pd.DataFrame:
    """Convert bars to a DataFrame ordered by ``open_time`` (UTC index)."""
    index = pd.DatetimeIndex(
        [bar.open_time for bar in bars], tz=UTC, name="open_time"
    )
    if not bars:
        data: dict[str, pd.Series] = {
            column: pd.Series([], dtype="float64", index=index)
            for column in _PRICE_COLUMNS
        }
        data["open_time_utc"] = pd.Series([], dtype="object", index=index)
        return pd.DataFrame(data)

    frame = pd.DataFrame(
        {
            column: [float(getattr(bar, column)) for bar in bars]
            for column in _PRICE_COLUMNS
        },
        index=index,
    )
    frame["open_time_utc"] = [bar.open_time.isoformat() for bar in bars]
    return frame


def format_money(money: Money) -> str:
    """Format an exact money amount as ``<amount> <CURRENCY>``."""
    return f"{money.amount:.2f} {money.currency}"


def format_percent(value: float | None) -> str:
    """Format a decimal ratio as a percentage, or ``n/d`` when undefined."""
    if value is None:
        return "n/d"
    return f"{value * 100:.2f}%"


def _provenance_row(provenance: DataProvenance) -> dict[str, str]:
    return {
        "provider": provenance.provider_id,
        "fetched_at": provenance.fetched_at.isoformat(),
        "actual_start": provenance.actual_start.isoformat(),
        "actual_end": provenance.actual_end.isoformat(),
        "timezone": provenance.timezone,
        "delay_status": provenance.delay_status.value,
        "adjustment": provenance.adjustment.value,
        "served_from_cache": "sim" if provenance.served_from_cache else "não",
    }


def provenance_rows(
    series_list: Sequence[BarSeries | DataProvenance],
) -> list[dict[str, str]]:
    """Build one provenance row per series (or raw provenance record)."""
    rows: list[dict[str, str]] = []
    for item in series_list:
        provenance = item if isinstance(item, DataProvenance) else item.provenance
        rows.append(_provenance_row(provenance))
    return rows


def study_summary_rows(result: CaseStudyResult) -> list[tuple[str, str]]:
    """Build pt-BR (label, value) summary rows for a case study result."""
    quote = result.instrument.quote_currency
    rows: list[tuple[str, str]] = [
        ("Instrumento", f"{result.instrument.id} — {result.instrument.name}"),
        ("Data de entrada", result.entry_date.isoformat()),
        ("Data de saída", result.exit_date.isoformat()),
        (
            "Preço de entrada (execução)",
            f"{result.entry_price:.2f} {quote}",
        ),
        (
            "Preço de saída (execução)",
            f"{result.exit_price:.2f} {quote}",
        ),
        ("Unidades", f"{result.units:.8f}"),
        ("Dividendos em caixa", format_money(result.cash_dividends)),
        ("Custos", format_money(result.costs)),
        ("Valor final (moeda nativa)", format_money(result.final_value_native)),
        (
            "Valor final (moeda de relatório)",
            format_money(result.final_value_reporting),
        ),
        ("Retorno total (%)", format_percent(result.total_return)),
        ("Retorno anualizado (%)", format_percent(result.annualized_return)),
        ("Drawdown máximo (%)", format_percent(result.max_drawdown)),
    ]
    if result.benchmark is not None:
        benchmark = result.benchmark
        rows.append(
            (
                "Benchmark",
                f"{benchmark.name} ({benchmark.series_id}): "
                f"{format_percent(benchmark.total_return)}",
            )
        )
    return rows
