"""Tests for the lump-sum total-return case study service."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from marketlab.backtest.costs import CostModel, CostRule, CostSchedule
from marketlab.case_study.service import (
    BenchmarkResult,
    CaseStudyRequest,
    CaseStudyResult,
    DividendEvent,
    SplitEvent,
    run_case_study,
)
from marketlab.domain.errors import DataQualityError, DomainError, InsufficientDataError
from marketlab.domain.instruments import AssetClass, Instrument, Venue
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    Bar,
    BarSeries,
    CorporateAction,
    CorporateActionType,
    DataProvenance,
    DelayStatus,
    Timeframe,
)
from marketlab.domain.money import FxRate, Money
from marketlab.ports.market_data import (
    DataUnavailableError,
    MacroSeries,
    MacroSeriesPoint,
    ProviderCapabilities,
    ProviderError,
    UnsupportedInstrumentError,
)
from marketlab.providers.bcb import SERIES_CDI_DAILY


def _b3_time(day: date) -> datetime:
    """B3 D1 bar open: 10:00 America/Sao_Paulo (13:00 UTC in January)."""
    return datetime(day.year, day.month, day.day, 13, 0, tzinfo=UTC)


def _xnys_time(day: date) -> datetime:
    """XNYS D1 bar open: 9:30 America/New_York (14:30 UTC in January)."""
    return datetime(day.year, day.month, day.day, 14, 30, tzinfo=UTC)


def _bars_provenance(provider_id: str = "fake") -> DataProvenance:
    return DataProvenance(
        provider_id=provider_id,
        fetched_at=datetime(2024, 1, 5, 12, 0, tzinfo=UTC),
        requested_start=datetime(2024, 1, 1, tzinfo=UTC),
        requested_end=datetime(2024, 1, 6, tzinfo=UTC),
        actual_start=datetime(2024, 1, 2, 13, 0, tzinfo=UTC),
        actual_end=datetime(2024, 1, 4, 13, 0, tzinfo=UTC),
        timezone="UTC",
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )


def _macro_provenance(provider_id: str = "fake_macro") -> DataProvenance:
    return DataProvenance(
        provider_id=provider_id,
        fetched_at=datetime(2024, 1, 5, 12, 0, tzinfo=UTC),
        requested_start=datetime(2024, 1, 2, tzinfo=UTC),
        requested_end=datetime(2024, 1, 4, tzinfo=UTC),
        actual_start=datetime(2024, 1, 2, tzinfo=UTC),
        actual_end=datetime(2024, 1, 3, tzinfo=UTC),
        timezone="UTC",
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )


class FakeProvider:
    provider_id = "fake"

    def __init__(
        self,
        instrument: Instrument | None,
        bars: list[Bar] | tuple[Bar, ...] = (),
        actions: list[CorporateAction] | tuple[CorporateAction, ...] = (),
        *,
        get_instrument_error: Exception | None = None,
        get_bars_error: Exception | None = None,
        actions_error: Exception | None = None,
        supports_actions: bool = True,
    ) -> None:
        self._instrument = instrument
        self._bars = tuple(bars)
        self._actions = tuple(actions)
        self._get_instrument_error = get_instrument_error
        self._get_bars_error = get_bars_error
        self._actions_error = actions_error
        self._supports_actions = supports_actions
        self.bar_requests: list[tuple[str, Timeframe, datetime, datetime, AdjustmentPolicy]] = []
        self.action_requests: list[tuple[str, date, date]] = []

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self.provider_id,
            asset_classes=frozenset(),
            timeframes=frozenset(),
            markets=frozenset(),
            supports_quotes=False,
            supports_corporate_actions=self._supports_actions,
        )

    def search_instruments(self, query: str) -> list[Any]:  # pragma: no cover - unused
        raise NotImplementedError

    def get_instrument(self, instrument_id: str) -> Instrument | None:
        if self._get_instrument_error is not None:
            raise self._get_instrument_error
        if self._instrument is None or self._instrument.id != instrument_id:
            return None
        return self._instrument

    def get_bars(
        self,
        instrument_id: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
        adjustment: AdjustmentPolicy = AdjustmentPolicy.RAW,
    ) -> BarSeries:
        self.bar_requests.append((instrument_id, timeframe, start, end, adjustment))
        if self._get_bars_error is not None:
            raise self._get_bars_error
        selected = tuple(
            bar
            for bar in self._bars
            if bar.instrument_id == instrument_id and start <= bar.open_time <= end
        )
        return BarSeries(
            instrument_id=instrument_id,
            timeframe=timeframe,
            bars=selected,
            provenance=_bars_provenance(self.provider_id),
        )

    def get_latest_quote(self, instrument_id: str) -> Any:  # pragma: no cover - unused
        raise NotImplementedError

    def get_corporate_actions(
        self, instrument_id: str, start: date, end: date
    ) -> list[CorporateAction]:
        self.action_requests.append((instrument_id, start, end))
        if self._actions_error is not None:
            raise self._actions_error
        return [action for action in self._actions if action.instrument_id == instrument_id]


class FakeMacro:
    def __init__(
        self,
        points: list[tuple[str, str]] | tuple[tuple[str, str], ...] = (),
        *,
        name: str = "CDI diário",
        error: Exception | None = None,
    ) -> None:
        self._points = tuple(points)
        self._name = name
        self._error = error
        self.calls: list[tuple[str, date, date]] = []

    def get_series(self, series_id: str, start: date, end: date) -> MacroSeries:
        self.calls.append((series_id, start, end))
        if self._error is not None:
            raise self._error
        return MacroSeries(
            series_id=series_id,
            name=self._name,
            points=[
                MacroSeriesPoint(date=date.fromisoformat(day), value=Decimal(value))
                for day, value in self._points
            ],
            provenance=_macro_provenance(),
        )


class FakeFx:
    """Fake FXRateProvider with fixed or date-keyed rates per pair."""

    def __init__(self, rates: dict[tuple[str, str], Decimal | dict[date, Decimal]]) -> None:
        self._rates = rates
        self.calls: list[tuple[str, str, datetime]] = []

    def supports_pair(self, base: str, quote: str) -> bool:
        return (base, quote) in self._rates

    def get_rate(self, base: str, quote: str, as_of: datetime) -> FxRate:
        assert as_of.tzinfo is not None and as_of.utcoffset() is not None
        self.calls.append((base, quote, as_of))
        if (base, quote) not in self._rates:
            raise UnsupportedInstrumentError(f"unsupported pair {base}/{quote}")
        rate = self._rates[(base, quote)]
        if isinstance(rate, dict):
            value = rate.get(as_of.astimezone(UTC).date())
            if value is None:
                raise DataUnavailableError(f"no fx rate for {base}/{quote} on {as_of.isoformat()}")
            rate = value
        return FxRate(base=base, quote=quote, rate=rate, as_of=as_of, source="fake_fx")


def _model(model_id: str = "zero", **overrides: Any) -> CostModel:
    values: dict[str, Any] = {
        "model_id": model_id,
        "source": "test",
        "effective_date": date(2024, 1, 1),
    }
    values.update(overrides)
    return CostModel(**values)


def _schedule(model: CostModel, venue_code: str = "B3") -> CostSchedule:
    return CostSchedule(rules=[CostRule(venue_code=venue_code, asset_class=None, model=model)])


ZERO_B3 = _schedule(_model("zero"), "B3")
ZERO_XNYS = _schedule(_model("zero"), "XNYS")
FEE_B3 = _schedule(_model("fee", commission_fixed=Decimal("10")), "B3")


def _b3_instrument() -> Instrument:
    return Instrument(
        id="B3:X",
        symbol="X",
        name="Empresa X",
        asset_class=AssetClass.STOCK,
        venue=Venue(
            code="B3",
            name="B3",
            timezone="America/Sao_Paulo",
            calendar_name="BVMF",
        ),
        quote_currency="BRL",
    )


def _xnys_instrument() -> Instrument:
    return Instrument(
        id="XNYS:X",
        symbol="X",
        name="US Corp",
        asset_class=AssetClass.STOCK,
        venue=Venue(
            code="XNYS",
            name="NYSE",
            timezone="America/New_York",
            calendar_name="XNYS",
        ),
        quote_currency="USD",
    )


def _bar(
    instrument_id: str,
    open_time: datetime,
    close: str | Decimal,
    *,
    open_price: str | Decimal | None = None,
    high: str | Decimal | None = None,
    low: str | Decimal | None = None,
) -> Bar:
    close_dec = Decimal(close)
    open_dec = close_dec if open_price is None else Decimal(open_price)
    high_dec = max(open_dec, close_dec) if high is None else Decimal(high)
    low_dec = min(open_dec, close_dec) if low is None else Decimal(low)
    return Bar(
        instrument_id=instrument_id,
        timeframe=Timeframe.D1,
        open_time=open_time,
        open=open_dec,
        high=high_dec,
        low=low_dec,
        close=close_dec,
        volume=Decimal("1000"),
    )


def _b3_bar(day: date, close: str | Decimal, **kwargs: Any) -> Bar:
    return _bar("B3:X", _b3_time(day), close, **kwargs)


def _xnys_bar(day: date, close: str | Decimal) -> Bar:
    return _bar("XNYS:X", _xnys_time(day), close)


def _action(
    action_type: CorporateActionType,
    ex_date: date,
    value: str | Decimal,
    *,
    instrument_id: str = "B3:X",
    currency: str | None = None,
    action_id: str | None = None,
) -> CorporateAction:
    return CorporateAction(
        id=action_id or f"{action_type.value}-{ex_date.isoformat()}-{value}",
        instrument_id=instrument_id,
        action_type=action_type,
        ex_date=ex_date,
        value=Decimal(value),
        currency=currency,
        source="test",
    )


def test_dividend_split_and_returns() -> None:
    instrument = _b3_instrument()
    bars = [
        _b3_bar(date(2024, 1, 2), "10"),
        _b3_bar(date(2024, 1, 3), "5"),
        _b3_bar(date(2024, 1, 4), "6"),
    ]
    actions = [
        # Listed before the split on purpose: split must be processed first.
        _action(CorporateActionType.DIVIDEND, date(2024, 1, 3), "0.5", currency="BRL"),
        _action(CorporateActionType.SPLIT, date(2024, 1, 3), "2"),
        # Outside the (entry_date, exit_date] window: must be ignored.
        _action(
            CorporateActionType.DIVIDEND,
            date(2024, 1, 2),
            "1",
            currency="BRL",
            action_id="too-early",
        ),
        _action(CorporateActionType.SPLIT, date(2024, 1, 5), "3", action_id="too-late"),
    ]
    provider = FakeProvider(instrument, bars, actions)
    request = CaseStudyRequest(
        instrument_id="B3:X",
        amount=Money(Decimal("1000"), "BRL"),
        start=date(2024, 1, 2),
        end=date(2024, 1, 4),
        benchmark_series_id=None,
    )
    res = run_case_study(
        request,
        provider=provider,
        macro=None,
        fx=FakeFx({}),
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",
    )
    assert isinstance(res, CaseStudyResult)
    assert res.request == request
    assert res.instrument == instrument
    assert res.entry_date == date(2024, 1, 2)
    assert res.exit_date == date(2024, 1, 4)
    assert res.entry_price == Decimal("10")
    assert res.exit_price == Decimal("6")
    assert res.units == Decimal("200")
    assert res.splits == [
        SplitEvent(
            ex_date=date(2024, 1, 3),
            ratio=Decimal("2"),
            units_before=Decimal("100"),
            units_after=Decimal("200"),
        )
    ]
    assert res.dividends == [
        DividendEvent(
            ex_date=date(2024, 1, 3),
            units=Decimal("200"),
            per_unit=Money(Decimal("0.5"), "BRL"),
            total=Money(Decimal("100"), "BRL"),
        )
    ]
    assert res.cash_dividends == Money(Decimal("100"), "BRL")
    assert res.costs == Money(Decimal("0"), "BRL")
    assert res.final_value_native == Money(Decimal("1300"), "BRL")
    assert res.final_value_reporting == Money(Decimal("1300"), "BRL")
    assert res.total_return == pytest.approx(0.30)
    assert res.annualized_return is not None
    assert res.max_drawdown == pytest.approx(0.0)
    assert res.fx_conversions == []
    assert res.benchmark is None
    assert res.provenance == [_bars_provenance("fake")]
    assert res.methodology_notes
    joined = " ".join(res.methodology_notes).lower()
    assert "entry_date < ex_date <= exit_date" in joined
    assert "not reinvested" in joined
    assert "lump-sum" in joined

    # Request window: venue-local calendar dates converted to UTC.
    assert provider.bar_requests == [
        (
            "B3:X",
            Timeframe.D1,
            datetime(2024, 1, 2, 3, 0, tzinfo=UTC),
            datetime(2024, 1, 5, 2, 59, 59, 999999, tzinfo=UTC),
            AdjustmentPolicy.RAW,
        )
    ]
    assert provider.action_requests == [("B3:X", date(2024, 1, 2), date(2024, 1, 4))]


def test_usd_investment_records_two_fx_conversions() -> None:
    instrument = _xnys_instrument()
    bars = [
        _xnys_bar(date(2024, 1, 2), "10"),
        _xnys_bar(date(2024, 1, 4), "12"),
    ]
    fx = FakeFx(
        {
            ("USD", "BRL"): {
                date(2024, 1, 2): Decimal("5.0"),
                date(2024, 1, 4): Decimal("5.5"),
            }
        }
    )
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="XNYS:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 4),
            benchmark_series_id=None,
        ),
        provider=FakeProvider(instrument, bars),
        macro=None,
        fx=fx,
        cost_schedule=ZERO_XNYS,
        reporting_currency="BRL",
    )
    assert res.units == Decimal("20")
    assert res.final_value_native == Money(Decimal("240"), "USD")
    assert res.final_value_reporting == Money(Decimal("1320"), "BRL")
    assert res.costs == Money(Decimal("0"), "USD")
    assert res.total_return == pytest.approx(0.32)
    assert res.annualized_return is not None
    assert len(res.fx_conversions) == 2

    entry_conv, exit_conv = res.fx_conversions
    assert entry_conv.source == Money(Decimal("1000"), "BRL")
    assert entry_conv.target == Money(Decimal("200"), "USD")
    assert entry_conv.rate.base == "BRL"
    assert entry_conv.rate.quote == "USD"
    assert entry_conv.rate.rate == Decimal("0.2")
    assert entry_conv.rate.source == "fake_fx_inverse"
    assert entry_conv.rate.as_of == _xnys_time(date(2024, 1, 2))

    assert exit_conv.source == Money(Decimal("240"), "USD")
    assert exit_conv.target == Money(Decimal("1320"), "BRL")
    assert exit_conv.rate.base == "USD"
    assert exit_conv.rate.quote == "BRL"
    assert exit_conv.rate.rate == Decimal("5.5")
    assert exit_conv.rate.source == "fake_fx"
    assert exit_conv.rate.as_of == _xnys_time(date(2024, 1, 4))


def test_fees_and_missing_range() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 2), "10"), _b3_bar(date(2024, 1, 3), "12")]
    provider = FakeProvider(instrument, bars)
    res_fee = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
            benchmark_series_id=None,
        ),
        provider=provider,
        macro=None,
        fx=FakeFx({}),
        cost_schedule=FEE_B3,
        reporting_currency="BRL",
    )
    assert res_fee.units == Decimal("99")
    assert res_fee.costs == Money(Decimal("20"), "BRL")
    assert res_fee.final_value_native == Money(Decimal("1178"), "BRL")
    assert res_fee.total_return == pytest.approx(0.178)
    notes = " ".join(res_fee.methodology_notes)
    assert "fee" in notes
    assert "test" in notes
    assert "2024-01-01" in notes

    with pytest.raises(InsufficientDataError):
        run_case_study(
            CaseStudyRequest(
                instrument_id="B3:X",
                amount=Money(Decimal("1000"), "BRL"),
                start=date(2030, 1, 1),
                end=date(2030, 1, 2),
                benchmark_series_id=None,
            ),
            provider=provider,
            macro=None,
            fx=FakeFx({}),
            cost_schedule=FEE_B3,
            reporting_currency="BRL",
        )


def test_cdi_benchmark_compounds_daily_percent() -> None:
    instrument = _b3_instrument()
    bars = [
        _b3_bar(date(2024, 1, 2), "10"),
        _b3_bar(date(2024, 1, 3), "11"),
        _b3_bar(date(2024, 1, 4), "12"),
    ]
    provider = FakeProvider(instrument, bars)
    macro = FakeMacro(
        [
            ("2024-01-03", "0.05"),
            ("2024-01-02", "0.05"),
            ("2024-01-01", "9.99"),  # before entry_date: ignored
            ("2024-01-05", "9.99"),  # after exit_date: ignored
        ]
    )
    res_bench = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 4),
        ),
        provider=provider,
        macro=macro,
        fx=FakeFx({}),
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",
    )
    benchmark = res_bench.benchmark
    assert isinstance(benchmark, BenchmarkResult)
    assert benchmark.series_id == SERIES_CDI_DAILY
    assert benchmark.name == "CDI diário"
    assert benchmark.start_date == date(2024, 1, 2)
    assert benchmark.end_date == date(2024, 1, 4)
    assert benchmark.observations == 2
    assert benchmark.total_return == pytest.approx(1.0005**2 - 1)
    assert macro.calls == [(SERIES_CDI_DAILY, date(2024, 1, 2), date(2024, 1, 4))]
    assert res_bench.provenance == [_bars_provenance("fake"), _macro_provenance()]


def test_no_benchmark_when_series_id_is_none() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 2), "10"), _b3_bar(date(2024, 1, 3), "11")]
    macro = FakeMacro([("2024-01-02", "0.05")])
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
            benchmark_series_id=None,
        ),
        provider=FakeProvider(instrument, bars),
        macro=macro,
        fx=FakeFx({}),
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",
    )
    assert res.benchmark is None
    assert macro.calls == []
    assert res.provenance == [_bars_provenance("fake")]


def test_missing_macro_points_yield_no_benchmark_with_note() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 2), "10"), _b3_bar(date(2024, 1, 3), "11")]
    macro = FakeMacro([("2023-12-29", "0.05")])
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
        ),
        provider=FakeProvider(instrument, bars),
        macro=macro,
        fx=FakeFx({}),
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",
    )
    assert res.benchmark is None
    assert len(res.provenance) == 2
    assert any("no observations" in note for note in res.methodology_notes)


def test_macro_provider_error_yields_no_benchmark_with_note() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 2), "10"), _b3_bar(date(2024, 1, 3), "11")]
    macro = FakeMacro(error=DataUnavailableError("series unavailable"))
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
        ),
        provider=FakeProvider(instrument, bars),
        macro=macro,
        fx=FakeFx({}),
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",
    )
    assert res.benchmark is None
    assert res.provenance == [_bars_provenance("fake")]
    assert any("unavailable" in note for note in res.methodology_notes)


def test_missing_macro_provider_yields_no_benchmark_with_note() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 2), "10"), _b3_bar(date(2024, 1, 3), "11")]
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
        ),
        provider=FakeProvider(instrument, bars),
        macro=None,
        fx=FakeFx({}),
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",
    )
    assert res.benchmark is None
    assert any("macro" in note for note in res.methodology_notes)


def test_max_drawdown_uses_native_mark_to_market_series() -> None:
    instrument = _b3_instrument()
    bars = [
        _b3_bar(date(2024, 1, 2), "10"),
        _b3_bar(date(2024, 1, 3), "8"),
        _b3_bar(date(2024, 1, 4), "12"),
    ]
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 4),
            benchmark_series_id=None,
        ),
        provider=FakeProvider(instrument, bars),
        macro=None,
        fx=FakeFx({}),
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",
    )
    assert res.final_value_native == Money(Decimal("1200"), "BRL")
    # Native curve: 1000 -> 800 -> 1200 => max drawdown 20%.
    assert res.max_drawdown == pytest.approx(0.2)


def test_dividend_in_foreign_currency_is_converted_and_recorded() -> None:
    instrument = _b3_instrument()
    bars = [
        _b3_bar(date(2024, 1, 2), "10"),
        _b3_bar(date(2024, 1, 3), "10"),
    ]
    actions = [
        _action(CorporateActionType.DIVIDEND, date(2024, 1, 3), "0.5", currency="USD"),
    ]
    fx = FakeFx({("USD", "BRL"): Decimal("5.0")})
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
            benchmark_series_id=None,
        ),
        provider=FakeProvider(instrument, bars, actions),
        macro=None,
        fx=fx,
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",
    )
    assert res.cash_dividends == Money(Decimal("250"), "BRL")
    assert res.dividends == [
        DividendEvent(
            ex_date=date(2024, 1, 3),
            units=Decimal("100"),
            per_unit=Money(Decimal("0.5"), "USD"),
            total=Money(Decimal("250"), "BRL"),
        )
    ]
    assert res.final_value_native == Money(Decimal("1250"), "BRL")
    assert res.total_return == pytest.approx(0.25)
    assert len(res.fx_conversions) == 1
    conversion = res.fx_conversions[0]
    assert conversion.source == Money(Decimal("50"), "USD")
    assert conversion.target == Money(Decimal("250"), "BRL")
    assert conversion.rate.rate == Decimal("5.0")
    # ex_date local midnight in Sao Paulo (UTC-3) is 03:00 UTC.
    assert conversion.rate.as_of == datetime(2024, 1, 3, 3, 0, tzinfo=UTC)


def test_reporting_currency_conversions_recorded_at_entry_and_exit() -> None:
    instrument = _b3_instrument()
    bars = [
        _b3_bar(date(2024, 1, 2), "10"),
        _b3_bar(date(2024, 1, 3), "12"),
    ]
    fx = FakeFx(
        {
            ("USD", "BRL"): {
                date(2024, 1, 2): Decimal("5.0"),
                date(2024, 1, 3): Decimal("5.0"),
            }
        }
    )
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
            benchmark_series_id=None,
            reporting_currency="USD",
        ),
        provider=FakeProvider(instrument, bars),
        macro=None,
        fx=fx,
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",  # request.reporting_currency takes precedence
    )
    assert res.final_value_native == Money(Decimal("1200"), "BRL")
    assert res.final_value_reporting == Money(Decimal("240"), "USD")
    assert res.total_return == pytest.approx(0.20)
    assert len(res.fx_conversions) == 2
    invested_conv, final_conv = res.fx_conversions
    assert invested_conv.source == Money(Decimal("1000"), "BRL")
    assert invested_conv.target == Money(Decimal("200"), "USD")
    assert invested_conv.rate.source == "fake_fx_inverse"
    assert invested_conv.rate.as_of == _b3_time(date(2024, 1, 2))
    assert final_conv.source == Money(Decimal("1200"), "BRL")
    assert final_conv.target == Money(Decimal("240"), "USD")
    assert final_conv.rate.source == "fake_fx_inverse"
    assert final_conv.rate.as_of == _b3_time(date(2024, 1, 3))


def test_single_bar_entry_equals_exit() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 3), "10")]
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 3),
            end=date(2024, 1, 3),
            benchmark_series_id=None,
        ),
        provider=FakeProvider(instrument, bars),
        macro=None,
        fx=FakeFx({}),
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",
    )
    assert res.entry_date == res.exit_date == date(2024, 1, 3)
    assert res.units == Decimal("100")
    assert res.final_value_native == Money(Decimal("1000"), "BRL")
    assert res.total_return == pytest.approx(0.0)
    assert res.annualized_return is None
    assert res.max_drawdown == 0.0


def test_invalid_bar_raises_data_quality_error_with_codes() -> None:
    instrument = _b3_instrument()
    bad_bar = _bar(
        "B3:X",
        _b3_time(date(2024, 1, 2)),
        "10",
        high="1",
        low="1",
    )
    provider = FakeProvider(instrument, [bad_bar])
    with pytest.raises(DataQualityError) as exc_info:
        run_case_study(
            CaseStudyRequest(
                instrument_id="B3:X",
                amount=Money(Decimal("1000"), "BRL"),
                start=date(2024, 1, 2),
                end=date(2024, 1, 2),
                benchmark_series_id=None,
            ),
            provider=provider,
            macro=None,
            fx=FakeFx({}),
            cost_schedule=ZERO_B3,
            reporting_currency="BRL",
        )
    assert "invalid_ohlc" in str(exc_info.value)


def test_unknown_instrument_raises_unsupported_instrument_error() -> None:
    provider = FakeProvider(None)
    with pytest.raises(UnsupportedInstrumentError):
        run_case_study(
            CaseStudyRequest(
                instrument_id="B3:UNKNOWN",
                amount=Money(Decimal("1000"), "BRL"),
                start=date(2024, 1, 2),
                end=date(2024, 1, 3),
                benchmark_series_id=None,
            ),
            provider=provider,
            macro=None,
            fx=FakeFx({}),
            cost_schedule=ZERO_B3,
            reporting_currency="BRL",
        )


def test_provider_instrument_error_maps_to_unsupported_instrument_error() -> None:
    provider = FakeProvider(None, get_instrument_error=ProviderError("provider failure"))
    with pytest.raises(UnsupportedInstrumentError):
        run_case_study(
            CaseStudyRequest(
                instrument_id="B3:X",
                amount=Money(Decimal("1000"), "BRL"),
                start=date(2024, 1, 2),
                end=date(2024, 1, 3),
                benchmark_series_id=None,
            ),
            provider=provider,
            macro=None,
            fx=FakeFx({}),
            cost_schedule=ZERO_B3,
            reporting_currency="BRL",
        )


def test_default_cost_model_note_mentions_default() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 2), "10"), _b3_bar(date(2024, 1, 3), "10")]
    schedule = CostSchedule(
        rules=[],
        fallback=_model("fallback-model", commission_fixed=Decimal("1")),
    )
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
            benchmark_series_id=None,
        ),
        provider=FakeProvider(instrument, bars),
        macro=None,
        fx=FakeFx({}),
        cost_schedule=schedule,
        reporting_currency="BRL",
    )
    joined = " ".join(res.methodology_notes).lower()
    assert "default" in joined
    assert "fallback-model" in joined


def test_insufficient_amount_for_units_raises_domain_error() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 2), "10"), _b3_bar(date(2024, 1, 3), "10")]
    expensive = _schedule(_model("expensive", commission_fixed=Decimal("1000")), "B3")
    with pytest.raises(DomainError):
        run_case_study(
            CaseStudyRequest(
                instrument_id="B3:X",
                amount=Money(Decimal("1000"), "BRL"),
                start=date(2024, 1, 2),
                end=date(2024, 1, 3),
                benchmark_series_id=None,
            ),
            provider=FakeProvider(instrument, bars),
            macro=None,
            fx=FakeFx({}),
            cost_schedule=expensive,
            reporting_currency="BRL",
        )


def test_non_positive_amount_raises_domain_error() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 2), "10")]
    with pytest.raises(DomainError):
        run_case_study(
            CaseStudyRequest(
                instrument_id="B3:X",
                amount=Money(Decimal("0"), "BRL"),
                start=date(2024, 1, 2),
                end=date(2024, 1, 2),
                benchmark_series_id=None,
            ),
            provider=FakeProvider(instrument, bars),
            macro=None,
            fx=FakeFx({}),
            cost_schedule=ZERO_B3,
            reporting_currency="BRL",
        )


def test_provider_data_unavailable_on_range_raises_insufficient_data_error() -> None:
    instrument = _b3_instrument()
    provider = FakeProvider(
        instrument, get_bars_error=DataUnavailableError("no bars for range")
    )
    with pytest.raises(InsufficientDataError):
        run_case_study(
            CaseStudyRequest(
                instrument_id="B3:X",
                amount=Money(Decimal("1000"), "BRL"),
                start=date(2030, 1, 1),
                end=date(2030, 1, 2),
                benchmark_series_id=None,
            ),
            provider=provider,
            macro=None,
            fx=FakeFx({}),
            cost_schedule=ZERO_B3,
            reporting_currency="BRL",
        )


def test_corporate_actions_data_unavailable_degrades_with_price_return_note() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 2), "10"), _b3_bar(date(2024, 1, 3), "12")]
    provider = FakeProvider(
        instrument,
        bars,
        actions=[_action(CorporateActionType.DIVIDEND, date(2024, 1, 3), "1", currency="BRL")],
        actions_error=DataUnavailableError("corporate actions unavailable"),
    )
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
            benchmark_series_id=None,
        ),
        provider=provider,
        macro=None,
        fx=FakeFx({}),
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",
    )
    assert res.dividends == []
    assert res.cash_dividends == Money(Decimal("0"), "BRL")
    assert res.final_value_native == Money(Decimal("1200"), "BRL")
    joined = " ".join(res.methodology_notes)
    assert "price-return only" in joined
    assert "retorno apenas de preço" in joined
    assert "dividends (dividendos)" in joined.lower()
    assert "splits (desdobramentos)" in joined.lower()


def test_provider_without_corporate_action_support_is_labeled_price_return_only() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 2), "10"), _b3_bar(date(2024, 1, 3), "12")]
    provider = FakeProvider(
        instrument,
        bars,
        actions=[_action(CorporateActionType.DIVIDEND, date(2024, 1, 3), "1", currency="BRL")],
        supports_actions=False,
    )
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
            benchmark_series_id=None,
        ),
        provider=provider,
        macro=None,
        fx=FakeFx({}),
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",
    )
    assert res.dividends == []
    assert provider.action_requests == []
    joined = " ".join(res.methodology_notes)
    assert "price-return only" in joined
    assert "retorno apenas de preço" in joined


def test_normal_empty_corporate_actions_list_is_not_labeled_unavailable() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 2), "10"), _b3_bar(date(2024, 1, 3), "12")]
    provider = FakeProvider(instrument, bars, actions=[])
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
            benchmark_series_id=None,
        ),
        provider=provider,
        macro=None,
        fx=FakeFx({}),
        cost_schedule=ZERO_B3,
        reporting_currency="BRL",
    )
    assert provider.action_requests == [("B3:X", date(2024, 1, 2), date(2024, 1, 3))]
    joined = " ".join(res.methodology_notes).lower()
    assert "price-return only" not in joined
    assert "retorno apenas de preço" not in joined
    assert "unavailable" not in joined


def test_slippage_adjusts_execution_prices_and_units() -> None:
    instrument = _b3_instrument()
    bars = [_b3_bar(date(2024, 1, 2), "10"), _b3_bar(date(2024, 1, 3), "12")]
    slip_schedule = _schedule(_model("slip", slippage_bps=Decimal("10")), "B3")
    res = run_case_study(
        CaseStudyRequest(
            instrument_id="B3:X",
            amount=Money(Decimal("1000"), "BRL"),
            start=date(2024, 1, 2),
            end=date(2024, 1, 3),
            benchmark_series_id=None,
        ),
        provider=FakeProvider(instrument, bars),
        macro=None,
        fx=FakeFx({}),
        cost_schedule=slip_schedule,
        reporting_currency="BRL",
    )
    # BUY fill = 10 * 1.001, SELL fill = 12 * 0.999.
    assert res.entry_price == Decimal("10.01")
    assert res.exit_price == Decimal("11.988")
    expected_units = (Decimal("1000") / Decimal("10.01")).quantize(
        Decimal("0.00000001"), rounding="ROUND_DOWN"
    )
    assert res.units == expected_units
    assert res.units == Decimal("99.90009990")
    assert res.final_value_native == Money(expected_units * Decimal("11.988"), "BRL")
    assert res.costs == Money(Decimal("0"), "BRL")
    assert res.total_return == pytest.approx(float(expected_units * Decimal("11.988") / 1000 - 1))
    joined = " ".join(res.methodology_notes).lower()
    assert "execution prices" in joined









