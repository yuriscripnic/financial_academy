"""Lump-sum total-return case study service.

Deterministic simulation of buying an instrument with a single amount on the
first available daily bar in a date window and selling it at the last bar,
including splits, cash dividends, explicit costs, FX conversions, benchmark
comparison and auditable provenance.

Documented choices:

* Request ``start``/``end`` are venue-local calendar dates converted to a UTC
  window ``[start 00:00, end 23:59:59.999999]``.
* Bars are RAW D1 bars validated against the venue calendar; quality errors
  abort the study with :class:`DataQualityError`.
* Units are rounded down to 8 decimal places; a non-positive investment amount
  or an amount that buys zero units raises :class:`DomainError`.
* Costs are reported in the instrument quote currency; when the reporting
  currency differs, ``costs`` still uses the quote currency (stated in the
  methodology notes).
* Dividends are credited to cash and never reinvested; splits are applied to
  units before dividends on the same ex-date.
* FX uses the provider's direct pair when available, otherwise the inverse of
  the reverse pair quantized to 8 decimal places. Every conversion is recorded.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, date, datetime, time, tzinfo
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

import pandas as pd
from pydantic import BaseModel, ConfigDict, field_validator

from marketlab.analysis.metrics import cagr, max_drawdown
from marketlab.backtest.costs import CostSchedule, apply_slippage, calculate_costs
from marketlab.domain.errors import DataQualityError, DomainError, InsufficientDataError
from marketlab.domain.execution import OrderSide
from marketlab.domain.instruments import Instrument
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    Bar,
    CorporateAction,
    CorporateActionType,
    DataProvenance,
    Timeframe,
)
from marketlab.domain.money import FxConversion, FxRate, Money, convert_money
from marketlab.domain.quality import validate_bars
from marketlab.domain.sessions import get_calendar
from marketlab.ports.market_data import (
    DataUnavailableError,
    FXRateProvider,
    MacroDataProvider,
    MarketDataProvider,
    ProviderError,
    UnsupportedInstrumentError,
)
from marketlab.providers.bcb import SERIES_CDI_DAILY

_QUANTUM = Decimal("0.00000001")
_CURRENCY_PATTERN = re.compile(r"^[A-Z]+$")
_INSTRUMENT_ID_PATTERN = re.compile(r"^[A-Z0-9_]+:[A-Z0-9._-]+$")


class CaseStudyRequest(BaseModel):
    """Inputs for a lump-sum case study over venue-local calendar dates."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instrument_id: str
    amount: Money
    start: date
    end: date
    benchmark_series_id: str | None = SERIES_CDI_DAILY
    reporting_currency: str | None = None

    @field_validator("instrument_id")
    @classmethod
    def _check_instrument_id(cls, value: str) -> str:
        if _INSTRUMENT_ID_PATTERN.fullmatch(value) is None:
            raise ValueError(
                f"instrument id must match {_INSTRUMENT_ID_PATTERN.pattern!r}, got {value!r}"
            )
        return value

    @field_validator("reporting_currency")
    @classmethod
    def _check_reporting_currency(cls, value: str | None) -> str | None:
        if value is not None and _CURRENCY_PATTERN.fullmatch(value) is None:
            raise ValueError(f"currency code must be uppercase letters, got {value!r}")
        return value


class DividendEvent(BaseModel):
    """A cash dividend credited during the study."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ex_date: date
    units: Decimal
    per_unit: Money
    total: Money


class SplitEvent(BaseModel):
    """A share split applied to the position."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ex_date: date
    ratio: Decimal
    units_before: Decimal
    units_after: Decimal


class BenchmarkResult(BaseModel):
    """Compounded benchmark return over the study holding period."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    series_id: str
    name: str
    start_date: date
    end_date: date
    observations: int
    total_return: float


class CaseStudyResult(BaseModel):
    """Complete, auditable outcome of a lump-sum case study."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    request: CaseStudyRequest
    instrument: Instrument
    entry_date: date
    entry_price: Decimal
    exit_date: date
    exit_price: Decimal
    units: Decimal
    dividends: list[DividendEvent]
    splits: list[SplitEvent]
    cash_dividends: Money
    costs: Money
    final_value_native: Money
    final_value_reporting: Money
    fx_conversions: list[FxConversion]
    total_return: float
    annualized_return: float | None
    max_drawdown: float
    benchmark: BenchmarkResult | None
    methodology_notes: list[str]
    provenance: list[DataProvenance]


def _venue_timezone(instrument: Instrument) -> tzinfo:
    if instrument.venue.calendar_name == "24/7":
        return UTC
    return ZoneInfo(instrument.venue.timezone)


def _window_utc(start: date, end: date, tz: tzinfo) -> tuple[datetime, datetime]:
    start_local = datetime.combine(start, time(0, 0), tzinfo=tz)
    end_local = datetime.combine(end, time(23, 59, 59, 999999), tzinfo=tz)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


def _resolve_fx_rate(source: str, target: str, as_of: datetime, fx: FXRateProvider) -> FxRate:
    if fx.supports_pair(source, target):
        return fx.get_rate(source, target, as_of)
    if fx.supports_pair(target, source):
        reverse = fx.get_rate(target, source, as_of)
        inverse = (Decimal("1") / reverse.rate).quantize(_QUANTUM, rounding=ROUND_HALF_UP)
        return FxRate(
            base=source,
            quote=target,
            rate=inverse,
            as_of=reverse.as_of,
            source=f"{reverse.source}_inverse",
        )
    raise UnsupportedInstrumentError(f"no FX route available to convert {source} to {target}")


def _convert_amount(
    amount: Money,
    target_currency: str,
    as_of: datetime,
    fx: FXRateProvider,
    conversions: list[FxConversion],
) -> Money:
    if amount.currency == target_currency:
        return amount
    rate = _resolve_fx_rate(amount.currency, target_currency, as_of, fx)
    conversion = convert_money(amount, target_currency, rate)
    conversions.append(conversion)
    return conversion.target


def _native_max_drawdown(
    bars: list[Bar],
    initial_units: Decimal,
    effects: list[tuple[date, str, Decimal]],
    entry_costs: Decimal,
    tz: tzinfo,
) -> float:
    if not bars:
        return 0.0
    units = initial_units
    cumulative_dividends = Decimal("0")
    next_effect = 0
    values: list[float] = []
    for bar in bars:
        bar_date = bar.open_time.astimezone(tz).date()
        while next_effect < len(effects) and effects[next_effect][0] <= bar_date:
            _, kind, value = effects[next_effect]
            if kind == "split":
                units *= value
            else:
                cumulative_dividends += value
            next_effect += 1
        values.append(float(units * bar.close + cumulative_dividends - entry_costs))
    return max_drawdown(pd.Series(values, dtype="float64")).max_drawdown


def run_case_study(
    request: CaseStudyRequest,
    *,
    provider: MarketDataProvider,
    macro: MacroDataProvider | None,
    fx: FXRateProvider,
    cost_schedule: CostSchedule,
    reporting_currency: str,
) -> CaseStudyResult:
    """Run a deterministic lump-sum total-return case study."""
    if not request.amount.amount.is_finite() or request.amount.amount <= 0:
        raise DomainError(
            f"investment amount must be finite and positive, got {request.amount.amount!r}"
        )

    try:
        instrument = provider.get_instrument(request.instrument_id)
    except ProviderError as exc:
        raise UnsupportedInstrumentError(
            f"provider could not resolve instrument {request.instrument_id!r}: {exc}"
        ) from exc
    if instrument is None:
        raise UnsupportedInstrumentError(f"unknown instrument {request.instrument_id!r}")

    tz = _venue_timezone(instrument)
    win_start, win_end = _window_utc(request.start, request.end, tz)
    try:
        series = provider.get_bars(
            request.instrument_id,
            Timeframe.D1,
            win_start,
            win_end,
            adjustment=AdjustmentPolicy.RAW,
        )
    except DataUnavailableError as exc:
        raise InsufficientDataError(
            f"no D1 bars for {request.instrument_id!r} between "
            f"{request.start.isoformat()} and {request.end.isoformat()}: {exc}"
        ) from exc
    if not series.bars:
        raise InsufficientDataError(
            f"no D1 bars for {request.instrument_id!r} between "
            f"{request.start.isoformat()} and {request.end.isoformat()}"
        )

    calendar = get_calendar(instrument.venue.calendar_name)
    quality = validate_bars(series.bars, calendar=calendar)
    if quality.has_errors:
        codes = ", ".join(sorted(quality.codes()))
        raise DataQualityError(
            f"bar data for {request.instrument_id!r} failed quality validation: {codes}"
        )

    bars = sorted(series.bars, key=lambda bar: bar.open_time)
    entry_bar = bars[0]
    exit_bar = bars[-1]
    entry_date = entry_bar.open_time.astimezone(tz).date()
    exit_date = exit_bar.open_time.astimezone(tz).date()
    if entry_date > exit_date:
        raise InsufficientDataError(
            f"entry date {entry_date.isoformat()} is after exit date {exit_date.isoformat()}"
        )

    resolved = cost_schedule.resolve(instrument)
    model = resolved.model
    quote = instrument.quote_currency
    report_ccy = request.reporting_currency or reporting_currency

    fx_conversions: list[FxConversion] = []
    entry_time = entry_bar.open_time
    exit_time = exit_bar.open_time

    # Entry: convert the requested amount into the quote currency if needed.
    invested_native = _convert_amount(request.amount, quote, entry_time, fx, fx_conversions)
    entry_fill_price = apply_slippage(entry_bar.close, OrderSide.BUY, model)
    entry_costs = calculate_costs(invested_native, model).cash_costs
    available_native = invested_native.amount - entry_costs.amount
    if available_native <= 0:
        raise DomainError(
            f"investment amount {invested_native.amount} does not cover entry costs "
            f"{entry_costs.amount}"
        )
    units = (available_native / entry_fill_price).quantize(_QUANTUM, rounding=ROUND_DOWN)
    if units <= 0:
        raise DomainError(
            f"investment amount after costs buys zero units at entry price {entry_fill_price}"
        )
    initial_units = units

    # Invested amount expressed in the reporting currency at entry time.
    invested_reporting = _convert_amount(
        request.amount, report_ccy, entry_time, fx, fx_conversions
    )
    if invested_reporting.amount <= 0:
        raise DomainError("invested amount in reporting currency must be positive")

    # Corporate actions with entry_date < ex_date <= exit_date; splits first.
    # Unsupported or unavailable provider action data degrades explicitly to a
    # price-return-only result instead of aborting the study.
    corporate_actions_unavailable = False
    if not provider.capabilities().supports_corporate_actions:
        actions: list[CorporateAction] = []
        corporate_actions_unavailable = True
    else:
        try:
            actions = provider.get_corporate_actions(
                request.instrument_id, request.start, request.end
            )
        except DataUnavailableError:
            actions = []
            corporate_actions_unavailable = True
    in_window = [action for action in actions if entry_date < action.ex_date <= exit_date]
    type_rank = {
        CorporateActionType.SPLIT: 0,
        CorporateActionType.DIVIDEND: 1,
    }
    ordered_actions = sorted(
        in_window, key=lambda action: (action.ex_date, type_rank[action.action_type])
    )

    dividends: list[DividendEvent] = []
    splits: list[SplitEvent] = []
    effects: list[tuple[date, str, Decimal]] = []
    cash_dividends = Money.zero(quote)
    for action in ordered_actions:
        if action.action_type is CorporateActionType.SPLIT:
            units_before = units
            units_after = units_before * action.value
            units = units_after
            splits.append(
                SplitEvent(
                    ex_date=action.ex_date,
                    ratio=action.value,
                    units_before=units_before,
                    units_after=units_after,
                )
            )
            effects.append((action.ex_date, "split", action.value))
        else:
            action_currency = action.currency or quote
            per_unit = Money(action.value, action_currency)
            gross = per_unit * units
            if action_currency == quote:
                total = gross
            else:
                dividend_time = datetime.combine(
                    action.ex_date, time(0, 0), tzinfo=tz
                ).astimezone(UTC)
                total = _convert_amount(gross, quote, dividend_time, fx, fx_conversions)
            dividends.append(
                DividendEvent(
                    ex_date=action.ex_date,
                    units=units,
                    per_unit=per_unit,
                    total=total,
                )
            )
            cash_dividends = cash_dividends + total
            effects.append((action.ex_date, "dividend", total.amount))


    exit_fill_price = apply_slippage(exit_bar.close, OrderSide.SELL, model)
    exit_notional = Money(amount=units * exit_fill_price, currency=quote)
    exit_costs = calculate_costs(exit_notional, model).cash_costs
    final_native = (
        Money(amount=units * exit_fill_price - exit_costs.amount, currency=quote)
        + cash_dividends
    )
    costs = Money(amount=entry_costs.amount + exit_costs.amount, currency=quote)
    final_reporting = _convert_amount(final_native, report_ccy, exit_time, fx, fx_conversions)

    total_return = float(final_reporting.amount / invested_reporting.amount - Decimal("1"))
    annualized_return = cagr(
        float(invested_reporting.amount),
        float(final_reporting.amount),
        entry_time,
        exit_time,
    )
    max_dd = _native_max_drawdown(bars, initial_units, effects, entry_costs.amount, tz)

    provenance: list[DataProvenance] = [series.provenance]
    benchmark: BenchmarkResult | None = None
    benchmark_notes: list[str] = []
    if request.benchmark_series_id is None:
        benchmark_notes.append("Benchmark not requested (benchmark_series_id=None).")
    elif macro is None:
        benchmark_notes.append(
            f"Benchmark '{request.benchmark_series_id}' not calculated: "
            "macro provider (provedor macro) not provided."
        )
    else:
        try:
            macro_series = macro.get_series(request.benchmark_series_id, entry_date, exit_date)
        except ProviderError as exc:
            benchmark_notes.append(
                f"Benchmark '{request.benchmark_series_id}' unavailable: {exc}; "
                "benchmark not calculated."
            )
        else:
            provenance.append(macro_series.provenance)
            points = sorted(
                (
                    point
                    for point in macro_series.points
                    if entry_date <= point.date <= exit_date
                ),
                key=lambda point: point.date,
            )
            if not points:
                benchmark_notes.append(
                    f"Benchmark '{request.benchmark_series_id}' has no observations in the "
                    f"interval [{entry_date.isoformat()}, {exit_date.isoformat()}]; "
                    "benchmark not calculated."
                )
            else:
                growth = math.prod(1.0 + float(point.value) / 100.0 for point in points)
                benchmark = BenchmarkResult(
                    series_id=macro_series.series_id,
                    name=macro_series.name,
                    start_date=entry_date,
                    end_date=exit_date,
                    observations=len(points),
                    total_return=float(growth - 1.0),
                )
                benchmark_notes.append(
                    f"Benchmark '{benchmark.series_id}' ({benchmark.name}): total return "
                    "compounded from the daily capitalization of the percentage values "
                    "(product of (1 + value/100)) of the "
                    f"{benchmark.observations} points in "
                    f"[{entry_date.isoformat()}, {exit_date.isoformat()}]."
                )


    corporate_action_notes: list[str] = []
    if corporate_actions_unavailable:
        corporate_action_notes.append(
            "Corporate actions (proventos e desdobramentos) unavailable from the provider "
            "for this interval (corporate-action support absent or query returned no "
            "response); the result is price-return only (retorno apenas de preço): "
            "dividends (dividendos) and splits (desdobramentos) may be missing from the "
            "calculation."
        )

    notes = [
        (
            "Entry/exit rules: entry at the close of the first D1 bar in the interval "
            f"({entry_date.isoformat()}) and exit at the close of the last D1 bar "
            f"({exit_date.isoformat()}); entry_price and exit_price are the execution prices "
            "(close adjusted by buy and sell slippage, respectively). Request dates are "
            "interpreted as venue-local calendar dates (datas locais da praça)."
        ),
        (
            "Fractional units are allowed, rounded down to 8 decimal places: "
            "units = (amount invested in quote currency − entry costs) ÷ entry price with "
            "slippage."
        ),
        (
            "Dividends (dividendos) with entry_date < ex_date <= exit_date are credited to "
            "cash and not reinvested; splits (desdobramentos) in the same interval multiply "
            "the units and are processed before dividends on the same ex-date."
        ),
        (
            "FX conversions use the rates recorded in fx_conversions with source and "
            "timestamp (as_of); inverse rates are derived from the available reverse rate "
            "(source with suffix _inverse, rounded to 8 decimal places). The invested amount "
            "is converted to the reporting currency on the entry date and the final value on "
            "the exit date."
        ),
        (
            f"Costs (custos): model '{model.model_id}'"
            + (" (default/fallback model)" if resolved.is_default else "")
            + f", source '{model.source}', effective since {model.effective_date.isoformat()}; "
            f"fixed commission {model.commission_fixed}, commission {model.commission_bps} bps, "
            f"exchange fees {model.exchange_fee_bps} bps, slippage {model.slippage_bps} bps. "
            f"Explicit costs (costs) reported in the quote currency ({quote})"
            + (
                f", different from the reporting currency ({report_ccy})."
                if quote != report_ccy
                else f", same as the reporting currency ({report_ccy})."
            )
        ),
        (
            "Maximum drawdown calculated over the native mark-to-market series (units "
            "adjusted for splits × close + accumulated dividends − entry costs) on the D1 "
            "bars of the period, without FX adjustment; an approximation that excludes exit "
            "costs and reinvestment."
        ),
        *benchmark_notes,
        *corporate_action_notes,
        (
            "Limitations: does not consider taxes (impostos) or withholding (retenção na "
            "fonte); lump-sum only (aporte único); no intraday data (sem dados intradiários); "
            "simplified corporate-action dates (ex-date); past performance does not guarantee "
            "future results."
        ),
    ]

    return CaseStudyResult(
        request=request,
        instrument=instrument,
        entry_date=entry_date,
        entry_price=entry_fill_price,
        exit_date=exit_date,
        exit_price=exit_fill_price,
        units=units,
        dividends=dividends,
        splits=splits,
        cash_dividends=cash_dividends,
        costs=costs,
        final_value_native=final_native,
        final_value_reporting=final_reporting,
        fx_conversions=fx_conversions,
        total_return=total_return,
        annualized_return=annualized_return,
        max_drawdown=max_dd,
        benchmark=benchmark,
        methodology_notes=notes,
        provenance=provenance,
    )




