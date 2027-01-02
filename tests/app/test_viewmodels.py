"""Tests for the Streamlit view-model helpers."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pandas as pd
import pytest

from marketlab.app.viewmodels import (
    bars_frame,
    date_range_to_utc_window,
    provenance_rows,
    study_summary_rows,
)
from marketlab.case_study.service import (
    BenchmarkResult,
    CaseStudyRequest,
    CaseStudyResult,
    DividendEvent,
    SplitEvent,
)
from marketlab.domain.instruments import AssetClass, Instrument, Venue
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    Bar,
    BarSeries,
    DataProvenance,
    DelayStatus,
    Timeframe,
)
from marketlab.domain.money import FxConversion, FxRate, Money

_T = datetime(2024, 1, 2, 13, tzinfo=UTC)
_T2 = datetime(2024, 1, 3, 13, tzinfo=UTC)


def _bar(t: datetime = _T, close: str = "10.5", instrument_id: str = "B3:X") -> Bar:
    return Bar(
        instrument_id=instrument_id,
        timeframe=Timeframe.D1,
        open_time=t,
        open=Decimal("10"),
        high=Decimal("11"),
        low=Decimal("9"),
        close=Decimal(close),
        volume=Decimal("100"),
    )


def _prov(served_from_cache: bool = False) -> DataProvenance:
    return DataProvenance(
        provider_id="yahoo",
        fetched_at=_T,
        requested_start=datetime(2024, 1, 1, tzinfo=UTC),
        requested_end=datetime(2024, 1, 5, tzinfo=UTC),
        actual_start=_T,
        actual_end=_T2,
        timezone="America/Sao_Paulo",
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
        served_from_cache=served_from_cache,
    )


# Brief test (verbatim; timezone.utc -> UTC for ruff UP017)
def test_bars_frame_columns_and_index():
    b = Bar(
        instrument_id="B3:X",
        timeframe=Timeframe.D1,
        open_time=datetime(2024, 1, 2, 13, tzinfo=UTC),
        open=Decimal("10"),
        high=Decimal("11"),
        low=Decimal("9"),
        close=Decimal("10.5"),
        volume=Decimal("100"),
    )
    df = bars_frame([b])
    assert list(df.columns)[:5] == ["open", "high", "low", "close", "volume"]
    assert df["close"].iloc[0] == 10.5 and df.index[0].tzinfo is not None


def test_bars_frame_index_name_utc_and_open_time_utc_column():
    df = bars_frame([_bar(_T, "10.5"), _bar(_T2, "11.25")])
    assert df.index.name == "open_time"
    assert str(df.index.tz) == "UTC"
    assert list(df.index) == [pd.Timestamp(_T), pd.Timestamp(_T2)]
    assert list(df.columns) == ["open", "high", "low", "close", "volume", "open_time_utc"]
    for column in ("open", "high", "low", "close", "volume"):
        assert df[column].dtype == "float64"
    assert df["close"].tolist() == [10.5, 11.25]
    assert df["open_time_utc"].tolist() == [_T.isoformat(), _T2.isoformat()]


def test_bars_frame_empty_keeps_schema_and_utc_index():
    df = bars_frame([])
    assert len(df) == 0
    assert list(df.columns) == ["open", "high", "low", "close", "volume", "open_time_utc"]
    assert isinstance(df.index, pd.DatetimeIndex)
    assert df.index.name == "open_time"
    assert str(df.index.tz) == "UTC"


def test_provenance_rows_formats_each_provenance():
    series = BarSeries(
        instrument_id="B3:X",
        timeframe=Timeframe.D1,
        bars=(_bar(),),
        provenance=_prov(served_from_cache=False),
    )
    cached = BarSeries(
        instrument_id="B3:X",
        timeframe=Timeframe.D1,
        bars=(_bar(),),
        provenance=_prov(served_from_cache=True),
    )
    rows = provenance_rows([series, cached])
    assert len(rows) == 2
    keys = {
        "provider",
        "fetched_at",
        "actual_start",
        "actual_end",
        "timezone",
        "delay_status",
        "adjustment",
        "served_from_cache",
    }
    assert set(rows[0]) == keys
    assert all(isinstance(value, str) for value in rows[0].values())
    assert rows[0]["provider"] == "yahoo"
    assert rows[0]["fetched_at"] == _T.isoformat()
    assert rows[0]["actual_start"] == _T.isoformat()
    assert rows[0]["actual_end"] == _T2.isoformat()
    assert rows[0]["timezone"] == "America/Sao_Paulo"
    assert rows[0]["delay_status"] == "end_of_day"
    assert rows[0]["adjustment"] == "raw"
    assert rows[0]["served_from_cache"] == "no"
    assert rows[1]["served_from_cache"] == "yes"


def test_provenance_rows_also_accepts_raw_provenance():
    rows = provenance_rows([_prov()])
    assert rows[0]["provider"] == "yahoo"
    assert rows[0]["served_from_cache"] == "no"


def test_provenance_rows_empty():
    assert provenance_rows([]) == []


def _case_study_result(
    *,
    benchmark: BenchmarkResult | None = None,
    annualized: float | None = 0.20,
) -> CaseStudyResult:
    venue = Venue(code="B3", name="B3", timezone="America/Sao_Paulo", calendar_name="B3")
    instrument = Instrument(
        id="B3:PETR4",
        symbol="PETR4",
        name="Petrobras PN",
        asset_class=AssetClass.STOCK,
        venue=venue,
        quote_currency="BRL",
        providers=("yahoo",),
    )
    request = CaseStudyRequest(
        instrument_id="B3:PETR4",
        amount=Money(Decimal("1000"), "BRL"),
        start=date(2024, 1, 1),
        end=date(2024, 12, 31),
        benchmark_series_id="12" if benchmark is not None else None,
        reporting_currency="BRL",
    )
    rate = FxRate(base="USD", quote="BRL", rate=Decimal("5"), as_of=_T, source="bcb_ptax")
    conversion = FxConversion(
        source=Money(Decimal("100"), "USD"),
        target=Money(Decimal("500"), "BRL"),
        rate=rate,
    )
    return CaseStudyResult(
        request=request,
        instrument=instrument,
        entry_date=date(2024, 1, 2),
        entry_price=Decimal("10.00"),
        exit_date=date(2024, 12, 30),
        exit_price=Decimal("12.00"),
        units=Decimal("99.5"),
        dividends=[
            DividendEvent(
                ex_date=date(2024, 6, 1),
                units=Decimal("99.5"),
                per_unit=Money(Decimal("0.5"), "BRL"),
                total=Money(Decimal("49.75"), "BRL"),
            )
        ],
        splits=[
            SplitEvent(
                ex_date=date(2024, 7, 1),
                ratio=Decimal("2"),
                units_before=Decimal("50"),
                units_after=Decimal("100"),
            )
        ],
        cash_dividends=Money(Decimal("5.25"), "BRL"),
        costs=Money(Decimal("1.50"), "BRL"),
        final_value_native=Money(Decimal("1200.00"), "BRL"),
        final_value_reporting=Money(Decimal("1200.00"), "BRL"),
        fx_conversions=[conversion],
        total_return=0.20,
        annualized_return=annualized,
        max_drawdown=-0.10,
        benchmark=benchmark,
        methodology_notes=["nota metodológica"],
        provenance=[_prov()],
    )


def test_study_summary_rows_include_expected_fields():
    rows = study_summary_rows(_case_study_result())
    assert all(isinstance(row, tuple) and len(row) == 2 for row in rows)
    assert all(isinstance(label, str) and isinstance(value, str) for label, value in rows)
    labels = [label for label, _ in rows]
    values = dict(rows)
    assert len(labels) == len(set(labels))
    joined = " | ".join(labels).lower()
    for expected in (
        "instrumento",
        "entrada",
        "saída",
        "unidades",
        "dividendos",
        "custos",
        "valor final",
        "retorno total",
        "retorno anualizado",
        "drawdown",
    ):
        assert expected in joined
    assert "B3:PETR4" in values["Instrument (Instrumento)"]
    assert values["Entry date (Data de entrada)"] == "2024-01-02"
    assert values["Exit date (Data de saída)"] == "2024-12-30"
    assert values["Entry price (Preço de entrada, execução)"] == "10.00 BRL"
    assert values["Exit price (Preço de saída, execução)"] == "12.00 BRL"
    assert values["Units (Unidades)"] == "99.50000000"
    assert values["Cash dividends (Dividendos em caixa)"] == "5.25 BRL"
    assert values["Costs (Custos)"] == "1.50 BRL"
    assert values["Final value (Valor final, moeda nativa)"] == "1200.00 BRL"
    assert values["Final value (Valor final, moeda de relatório)"] == "1200.00 BRL"
    assert values["Total return (%) (Retorno total)"] == "20.00%"
    assert values["Annualized return (%) (Retorno anualizado)"] == "20.00%"
    assert values["Max drawdown (%) (Drawdown máximo)"] == "-10.00%"
    assert not any(label == "Benchmark (Referência)" for label in labels)


def test_study_summary_rows_benchmark_and_missing_annualized():
    benchmark = BenchmarkResult(
        series_id="12",
        name="CDI diário",
        start_date=date(2024, 1, 2),
        end_date=date(2024, 12, 30),
        observations=250,
        total_return=0.105,
    )
    rows = study_summary_rows(_case_study_result(benchmark=benchmark, annualized=None))
    values = dict(rows)
    assert "CDI diário" in values["Benchmark (Referência)"]
    assert "10.50%" in values["Benchmark (Referência)"]
    assert "12" in values["Benchmark (Referência)"]
    assert values["Annualized return (%) (Retorno anualizado)"] == "n/d"


def test_date_range_to_utc_window_asia_hong_kong():
    start, end = date_range_to_utc_window(
        date(2024, 1, 2), date(2024, 1, 2), "Asia/Hong_Kong"
    )
    assert start == datetime(2024, 1, 1, 16, 0, tzinfo=UTC)
    assert end == datetime(2024, 1, 2, 15, 59, 59, 999999, tzinfo=UTC)


def test_date_range_to_utc_window_sao_paulo():
    start, end = date_range_to_utc_window(
        date(2024, 1, 2), date(2024, 1, 3), "America/Sao_Paulo"
    )
    assert start == datetime(2024, 1, 2, 3, 0, tzinfo=UTC)
    assert end == datetime(2024, 1, 4, 2, 59, 59, 999999, tzinfo=UTC)


def test_date_range_to_utc_window_utc_and_247():
    expected = (
        datetime(2024, 1, 2, 0, 0, tzinfo=UTC),
        datetime(2024, 1, 2, 23, 59, 59, 999999, tzinfo=UTC),
    )
    assert date_range_to_utc_window(date(2024, 1, 2), date(2024, 1, 2), "UTC") == expected
    assert date_range_to_utc_window(date(2024, 1, 2), date(2024, 1, 2), "24/7") == expected


def test_date_range_to_utc_window_rejects_reversed_range():
    with pytest.raises(ValueError):
        date_range_to_utc_window(date(2024, 1, 3), date(2024, 1, 2), "UTC")
