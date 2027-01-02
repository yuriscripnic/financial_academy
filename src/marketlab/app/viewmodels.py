"""Pure view-model helpers used by the Streamlit pages.

All formatting is deterministic; no values are invented. Labels are in
English with important Brazilian Portuguese terms in parentheses.
``bars_frame`` returns a UTC ``DatetimeIndex`` named ``open_time`` and an
extra ``open_time_utc`` column holding ISO 8601 strings.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, tzinfo
from zoneinfo import ZoneInfo

import pandas as pd

from marketlab.case_study.service import CaseStudyResult
from marketlab.domain.execution import Order, Trade
from marketlab.domain.market_data import Bar, BarSeries, DataProvenance
from marketlab.domain.money import Money

_PRICE_COLUMNS: tuple[str, ...] = ("open", "high", "low", "close", "volume")
_ORDER_COLUMNS: tuple[str, ...] = (
    "status",
    "side",
    "type",
    "quantity",
    "filled_quantity",
    "avg_fill_price",
    "limit_price",
    "reason",
    "created_at",
    "client_tag",
)
_TRADE_COLUMNS: tuple[str, ...] = (
    "instrument_id",
    "side",
    "entry_time",
    "exit_time",
    "entry_price",
    "exit_price",
    "quantity",
    "gross_pnl",
    "costs",
    "pnl",
    "entry_reason",
    "exit_reason",
)


def date_range_to_utc_window(
    start: date, end: date, timezone_name: str
) -> tuple[datetime, datetime]:
    """Convert venue-local calendar dates to an inclusive UTC window.

    ``start`` maps to 00:00 local time and ``end`` to 23:59:59.999999 local
    time in ``timezone_name`` (``"24/7"`` is treated as UTC). Reversed ranges
    raise :class:`ValueError`.
    """
    if start > end:
        raise ValueError(
            f"start date {start.isoformat()} must not be after end date {end.isoformat()}"
        )
    tz: tzinfo = UTC if timezone_name == "24/7" else ZoneInfo(timezone_name)
    start_local = datetime.combine(start, time(0, 0), tzinfo=tz)
    end_local = datetime.combine(end, time(23, 59, 59, 999999), tzinfo=tz)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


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
        "served_from_cache": "yes" if provenance.served_from_cache else "no",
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
    """Build English (label, value) summary rows for a case study result."""
    quote = result.instrument.quote_currency
    rows: list[tuple[str, str]] = [
        (
            "Instrument (Instrumento)",
            f"{result.instrument.id} — {result.instrument.name}",
        ),
        ("Entry date (Data de entrada)", result.entry_date.isoformat()),
        ("Exit date (Data de saída)", result.exit_date.isoformat()),
        (
            "Entry price (Preço de entrada, execução)",
            f"{result.entry_price:.2f} {quote}",
        ),
        (
            "Exit price (Preço de saída, execução)",
            f"{result.exit_price:.2f} {quote}",
        ),
        ("Units (Unidades)", f"{result.units:.8f}"),
        ("Cash dividends (Dividendos em caixa)", format_money(result.cash_dividends)),
        ("Costs (Custos)", format_money(result.costs)),
        (
            "Final value (Valor final, moeda nativa)",
            format_money(result.final_value_native),
        ),
        (
            "Final value (Valor final, moeda de relatório)",
            format_money(result.final_value_reporting),
        ),
        ("Total return (%) (Retorno total)", format_percent(result.total_return)),
        (
            "Annualized return (%) (Retorno anualizado)",
            format_percent(result.annualized_return),
        ),
        (
            "Max drawdown (%) (Drawdown máximo)",
            format_percent(result.max_drawdown),
        ),
    ]
    if result.benchmark is not None:
        benchmark = result.benchmark
        rows.append(
            (
                "Benchmark (Referência)",
                f"{benchmark.name} ({benchmark.series_id}): "
                f"{format_percent(benchmark.total_return)}",
            )
        )
    return rows


def orders_frame(orders: Sequence[Order]) -> pd.DataFrame:
    """Convert orders to a deterministic DataFrame for display.

    Enum fields (``status``, ``side``, ``type``) use their string values,
    ``created_at`` is an ISO 8601 string, Decimal amounts are rendered as exact
    strings and missing optional values become empty strings. Empty input
    yields an empty DataFrame with the full column set.
    """
    if not orders:
        return pd.DataFrame(columns=list(_ORDER_COLUMNS))
    rows = [
        {
            "status": order.status.value,
            "side": order.side.value,
            "type": order.order_type.value,
            "quantity": str(order.quantity),
            "filled_quantity": str(order.filled_quantity),
            "avg_fill_price": (
                "" if order.avg_fill_price is None else str(order.avg_fill_price)
            ),
            "limit_price": (
                "" if order.limit_price is None else str(order.limit_price)
            ),
            "reason": order.reason or "",
            "created_at": order.created_at.isoformat(),
            "client_tag": order.client_tag or "",
        }
        for order in orders
    ]
    return pd.DataFrame(rows, columns=list(_ORDER_COLUMNS))


def trades_frame(trades: Sequence[Trade]) -> pd.DataFrame:
    """Convert completed paper trades to a deterministic DataFrame.

    ``side`` uses the entry side string value, timestamps are ISO 8601
    strings, prices/quantities are exact strings and money amounts are
    formatted as ``<amount> <CURRENCY>`` via :func:`format_money`. Empty input
    yields an empty DataFrame with the full column set.
    """
    if not trades:
        return pd.DataFrame(columns=list(_TRADE_COLUMNS))
    rows = [
        {
            "instrument_id": trade.instrument_id,
            "side": trade.side.value,
            "entry_time": trade.entry_time.isoformat(),
            "exit_time": trade.exit_time.isoformat(),
            "entry_price": str(trade.entry_price),
            "exit_price": str(trade.exit_price),
            "quantity": str(trade.quantity),
            "gross_pnl": format_money(trade.gross_pnl),
            "costs": format_money(trade.costs),
            "pnl": format_money(trade.pnl),
            "entry_reason": trade.entry_reason or "",
            "exit_reason": trade.exit_reason or "",
        }
        for trade in trades
    ]
    return pd.DataFrame(rows, columns=list(_TRADE_COLUMNS))
