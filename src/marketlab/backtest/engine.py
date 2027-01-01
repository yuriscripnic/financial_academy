"""Deterministic event-driven backtest engine.

The engine walks bars strictly in order and never uses a bar's close before it
has occurred. A strategy decision produced at the close of bar ``i`` is
executed at the open of bar ``i + 1`` (a decision on the last bar is
discarded). Per bar ``i`` the order of operations is:

1. apply corporate actions whose ex-date equals the bar's venue-local date
   (splits before dividends when both fall on the same date);
2. process resting limit orders;
3. execute the pending decision from bar ``i - 1`` at this bar's open, with
   position sizing and the account risk guard for entries;
4. check stop-loss and take-profit orders against the bar;
5. mark to market at the close and append the equity point;
6. call the strategy with history up to and including bar ``i``.

Running ``peak_equity`` and ``day_start_equity`` (reset when the venue-local
date changes) feed the risk guard. All accounting is delegated to the
:class:`~marketlab.backtest.broker.BrokerSimulator`, so no price is fabricated
and no cost is hidden. The module has no storage, UI or network dependencies.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from marketlab.backtest.broker import BrokerSimulator
from marketlab.backtest.costs import CostSchedule
from marketlab.backtest.models import BacktestConfig, BacktestResult
from marketlab.backtest.risk import RiskGuard, size_position
from marketlab.domain.errors import (
    CurrencyMismatchError,
    DataQualityError,
    DomainError,
    InsufficientDataError,
)
from marketlab.domain.execution import EquityPoint, OrderSide
from marketlab.domain.instruments import Instrument
from marketlab.domain.market_data import (
    Bar,
    BarSeries,
    CorporateAction,
    CorporateActionType,
)
from marketlab.domain.money import Money
from marketlab.domain.quality import Severity, validate_bars
from marketlab.domain.sessions import SessionCalendar
from marketlab.domain.signals import SignalType, StrategyDecision
from marketlab.strategies.base import PositionState, Strategy, StrategyContext


def _validate_inputs(
    instrument: Instrument,
    bars: BarSeries,
    calendar: SessionCalendar,
    config: BacktestConfig,
) -> list[Bar]:
    if bars.instrument_id != instrument.id:
        raise DomainError(
            f"bars instrument {bars.instrument_id} does not match instrument {instrument.id}"
        )
    bar_list: list[Bar] = list(bars.bars)
    if not bar_list:
        raise InsufficientDataError("backtest requires at least one bar")
    for index in range(1, len(bar_list)):
        if bar_list[index].open_time <= bar_list[index - 1].open_time:
            raise DomainError(
                "bars must have strictly increasing open_time; "
                f"{bar_list[index].open_time.isoformat()} follows "
                f"{bar_list[index - 1].open_time.isoformat()}"
            )
    report = validate_bars(bar_list, calendar)
    if report.has_errors:
        errors = [issue for issue in report.issues if issue.severity is Severity.ERROR]
        raise DataQualityError(
            "bar data failed quality validation: "
            + "; ".join(f"{issue.code}: {issue.message}" for issue in errors)
        )
    if config.initial_cash.currency != instrument.quote_currency:
        raise CurrencyMismatchError(
            f"initial cash currency {config.initial_cash.currency} does not match "
            f"instrument quote currency {instrument.quote_currency}"
        )
    return bar_list


def _execute_pending(
    broker: BrokerSimulator,
    guard: RiskGuard,
    instrument: Instrument,
    config: BacktestConfig,
    bar: Bar,
    pending: StrategyDecision,
    peak_equity: Money,
    day_start_equity: Money,
) -> None:
    signal = pending.signal_type
    if signal is SignalType.ENTER_LONG or signal is SignalType.ENTER_SHORT:
        side = OrderSide.BUY if signal is SignalType.ENTER_LONG else OrderSide.SELL
        if broker.position is not None:
            broker.record_rejection(side, Decimal("0"), bar.open_time, "position_already_open")
            return
        equity_at_open = broker.mark_to_market(bar.open, bar.open_time).equity
        quantity = size_position(
            config.risk,
            equity=equity_at_open,
            price=bar.open,
            instrument=instrument,
            stop_loss=pending.stop_loss,
        )
        check = guard.approve_entry(
            side,
            quantity,
            equity=equity_at_open,
            price=bar.open,
            instrument=instrument,
            peak_equity=peak_equity,
            day_start_equity=day_start_equity,
        )
        if not check.allowed:
            broker.record_rejection(
                side,
                quantity,
                bar.open_time,
                check.reason if check.reason is not None else "entry_rejected",
            )
            return
        broker.submit_market_order(
            side,
            check.quantity,
            bar.open,
            bar.open_time,
            reason=pending.reason.code,
            stop_loss=pending.stop_loss,
            take_profit=pending.take_profit,
        )
        return
    if signal is SignalType.EXIT:
        position = broker.position
        if position is None:
            broker.record_rejection(OrderSide.SELL, Decimal("0"), bar.open_time, "no_position")
            return
        side = OrderSide.SELL if position.quantity > 0 else OrderSide.BUY
        broker.submit_market_order(
            side,
            abs(position.quantity),
            bar.open,
            bar.open_time,
            reason=pending.reason.code,
        )


def run_backtest(
    instrument: Instrument,
    bars: BarSeries,
    strategy: Strategy,
    cost_schedule: CostSchedule,
    calendar: SessionCalendar,
    config: BacktestConfig,
    corporate_actions: Sequence[CorporateAction] = (),
) -> BacktestResult:
    """Run a deterministic event-driven backtest over ``bars``.

    Inputs are validated before any simulation: the series must belong to
    ``instrument``, be non-empty, strictly ordered and pass
    :func:`~marketlab.domain.quality.validate_bars` without errors; initial
    cash must be in the instrument's quote currency. Decisions are executed at
    the next bar's open and the final bar's decision is discarded, so no
    look-ahead is possible.
    """
    bar_list = _validate_inputs(instrument, bars, calendar, config)
    resolved = cost_schedule.resolve(instrument)
    broker = BrokerSimulator(instrument, resolved.model, calendar, config.initial_cash)
    guard = RiskGuard(config.risk)

    peak_equity = config.initial_cash
    day_start_equity = config.initial_cash
    previous_venue_date: date | None = None
    entry_bar_index: int | None = None
    pending: StrategyDecision | None = None
    equity_curve: list[EquityPoint] = []
    last_index = len(bar_list) - 1

    for index, bar in enumerate(bar_list):
        venue_date = calendar.venue_date(bar.open_time)
        if previous_venue_date is not None and venue_date != previous_venue_date:
            day_start_equity = broker.mark_to_market(bar.open, bar.open_time).equity
        previous_venue_date = venue_date

        # 1. Corporate actions whose ex-date is this bar's venue-local date.
        if corporate_actions:
            due = [action for action in corporate_actions if action.ex_date == venue_date]
            due.sort(
                key=lambda action: 0
                if action.action_type is CorporateActionType.SPLIT
                else 1
            )
            for action in due:
                broker.apply_corporate_action(action)

        # 2. Resting limit orders eligible against this bar.
        broker.process_open_orders(bar)

        # 3. Execute the decision produced at the previous bar's close at this open.
        if pending is not None:
            _execute_pending(
                broker,
                guard,
                instrument,
                config,
                bar,
                pending,
                peak_equity,
                day_start_equity,
            )
        pending = None

        # 4. Stop-loss and take-profit checks (including on the entry bar).
        broker.check_stops(bar)

        # 5. Mark to market at the close and update the running peak.
        point = broker.mark_to_market(bar.close, bar.open_time)
        equity_curve.append(point)
        if point.equity.amount > peak_equity.amount:
            peak_equity = point.equity

        # 6. Strategy observes history up to and including this bar's close.
        position = broker.position
        position_state: PositionState | None
        if position is not None:
            if entry_bar_index is None:
                entry_bar_index = index
            position_state = PositionState(
                quantity=position.quantity,
                avg_price=position.avg_price,
                bars_held=index - entry_bar_index,
            )
        else:
            entry_bar_index = None
            position_state = None
        strategy_decision = strategy.on_bar(
            StrategyContext(
                instrument=instrument,
                bars=tuple(bar_list[: index + 1]),
                position=position_state,
                params=strategy.params,
            )
        )
        pending = strategy_decision if index < last_index else None

    return BacktestResult(
        instrument=instrument,
        strategy_name=strategy.name,
        params=strategy.params.model_dump(mode="json"),
        bars_count=len(bar_list),
        initial_cash=config.initial_cash,
        orders=list(broker.orders),
        fills=list(broker.fills),
        trades=list(broker.trades),
        equity_curve=equity_curve,
        provenance=[bars.provenance],
        cost_model=resolved.model,
        cost_is_default=resolved.is_default,
    )
