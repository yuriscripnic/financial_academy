"""Deterministic mentor diagnostics: rule-based review packets.

Every function in this module is pure and deterministic (apart from the
``generated_at`` timestamp): it reads backtest or case-study outputs, emits
fixed rule-based observations with English explanations (preserving important
Brazilian Portuguese terms in parentheses), attaches numeric evidence and
source references, and lists known limitations. No LLM is called
and no market data is fabricated or recomputed differently from the source
engines.

Subject identifiers:

* ``review_backtest``: ``f"{instrument.id}:{strategy_name}"`` because the same
  strategy can be reviewed on several instruments.
* ``review_strategy_robustness``: ``strategy_name``.
* ``review_case_study``: ``result.request.instrument_id``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from marketlab.backtest.costs import CostSchedule
from marketlab.backtest.engine import run_backtest
from marketlab.backtest.models import BacktestConfig
from marketlab.backtest.report import BacktestReport, build_backtest_report
from marketlab.case_study.service import CaseStudyResult
from marketlab.domain.errors import DomainError, InsufficientDataError
from marketlab.domain.execution import OrderStatus
from marketlab.domain.instruments import Instrument
from marketlab.domain.market_data import Bar, BarSeries
from marketlab.domain.sessions import SessionCalendar
from marketlab.mentor.models import MentorObservation, ObservationKind, ReviewPacket
from marketlab.strategies import get_strategy

if TYPE_CHECKING:
    from marketlab.paper.service import PaperSnapshot

MAX_DRAWDOWN_HIGH = 0.20
MIN_TRADES = 30
COST_SHARE_HIGH = 0.5
SENSITIVITY_SPREAD = 0.5

#: Minimum absolute spread (fraction) below which parameter sensitivity is
#: considered immaterial even when the relative threshold is exceeded.
_MIN_SENSITIVITY_RANGE = 0.05

COMMON_LIMITATIONS: list[str] = [
    (
        "Results depend on the quality of historical data and the provider; "
        "gaps, delays or different adjustments may change the conclusions."
    ),
    (
        "Dividend (dividendos) and split (desdobramentos) dates are simplified "
        "and based on provider data."
    ),
    "Taxes (impostos) and levies are not modeled.",
    (
        "There is survivorship bias (viés de sobrevivência) because the universe "
        "considers currently listed instruments."
    ),
    "Past performance does not guarantee future results.",
    "Educational content, not investment advice (não é recomendação de investimento).",
]

_CASE_STUDY_EXTRA_LIMITATION = (
    "Taxes (impostos) not modeled; dividends (dividendos) not reinvested."
)

#: Paper-trading specific limitations appended to :data:`COMMON_LIMITATIONS`.
PAPER_LIMITATIONS: list[str] = [
    (
        "Simulated executions use the last available quote with the configured "
        "costs and slippage; prices in the real market may differ."
    ),
    "There are no partial fills: every order is fully filled or rejected.",
    (
        "There is no order book (livro de ofertas) nor modeling of liquidity or "
        "market depth."
    ),
    "Each paper trading account tracks a single instrument and a single currency.",
    (
        "There is no automatic scheduling: stops (stop de perda), open orders and "
        "strategy evaluations are only processed when the user requests."
    ),
]


def review_backtest(report: BacktestReport) -> ReviewPacket:
    """Build a deterministic review packet from a backtest report."""
    result = report.result
    metrics = report.metrics
    model_id = result.cost_model.model_id
    refs = ["backtest_result", f"cost_model:{model_id}"]
    observations: list[MentorObservation] = []

    if metrics.max_drawdown >= MAX_DRAWDOWN_HIGH:
        observations.append(
            MentorObservation(
                kind=ObservationKind.RISK,
                code="high_drawdown",
                title="High drawdown (queda máxima)",
                detail=(
                    f"The maximum drawdown of {metrics.max_drawdown:.2%} reached or "
                    f"exceeded {MAX_DRAWDOWN_HIGH:.0%}. Assess whether the maximum "
                    "decline is compatible with your plan and position sizes."
                ),
                evidence={"max_drawdown": float(metrics.max_drawdown)},
                source_refs=refs,
            )
        )

    if metrics.trades < MIN_TRADES:
        observations.append(
            MentorObservation(
                kind=ObservationKind.RISK,
                code="small_sample",
                title="Small sample size (tamanho da amostra)",
                detail=(
                    f"The simulation has {metrics.trades} trades, below {MIN_TRADES}; "
                    "win-rate and outcome statistics may be the result of luck or a few "
                    "events."
                ),
                evidence={"trades": int(metrics.trades)},
                source_refs=refs,
            )
        )

    costs_total = sum((float(trade.costs.amount) for trade in result.trades), 0.0)
    gross_profit = sum(
        (
            float(trade.gross_pnl.amount)
            for trade in result.trades
            if trade.gross_pnl.amount > 0
        ),
        0.0,
    )
    if gross_profit > 0 and costs_total / gross_profit >= COST_SHARE_HIGH:
        share = costs_total / gross_profit
        observations.append(
            MentorObservation(
                kind=ObservationKind.RISK,
                code="cost_impact",
                title="Costs (custos) consume a relevant share of gross profit",
                detail=(
                    f"Trading costs ({costs_total:.2f}) represent "
                    f"{share:.0%} of the gross profit of winning trades "
                    f"({gross_profit:.2f}), at the {COST_SHARE_HIGH:.0%} threshold. "
                    "Review the cost model and turnover frequency."
                ),
                evidence={
                    "costs_total": costs_total,
                    "gross_profit": gross_profit,
                    "share": share,
                },
                source_refs=refs,
            )
        )

    target = report.benchmark if report.benchmark is not None else report.buy_and_hold
    if metrics.total_return < target.total_return:
        observations.append(
            MentorObservation(
                kind=ObservationKind.QUESTION,
                code="underperforms_benchmark",
                title="Performance below benchmark (referência)",
                detail=(
                    f"The strategy return ({metrics.total_return:.2%}) was below "
                    f"{target.name} ({target.total_return:.2%}). Ask yourself whether "
                    "the risk taken is justified compared with the reference alternative."
                ),
                evidence={
                    "strategy_return": float(metrics.total_return),
                    "benchmark_name": target.name,
                    "benchmark_return": float(target.total_return),
                },
                source_refs=refs,
            )
        )
    elif metrics.total_return > target.total_return:
        observations.append(
            MentorObservation(
                kind=ObservationKind.STRENGTH,
                code="beats_benchmark",
                title="Performance above benchmark (referência)",
                detail=(
                    f"The strategy return ({metrics.total_return:.2%}) exceeded "
                    f"{target.name} ({target.total_return:.2%}) in the simulated period; "
                    "check whether the advantage holds in other periods and costs."
                ),
                evidence={
                    "strategy_return": float(metrics.total_return),
                    "benchmark_name": target.name,
                    "benchmark_return": float(target.total_return),
                },
                source_refs=refs,
            )
        )

    if metrics.win_rate is not None and metrics.profit_factor is not None:
        if metrics.win_rate < 0.4 and metrics.profit_factor > 1.5:
            observations.append(
                MentorObservation(
                    kind=ObservationKind.STRENGTH,
                    code="asymmetric_payoff",
                    title="Asymmetric gains despite low win rate",
                    detail=(
                        f"Win rate of {metrics.win_rate:.0%} with profit factor "
                        f"{metrics.profit_factor:.2f}: a few large wins offset many "
                        "small losses. You need to tolerate losing streaks."
                    ),
                    evidence={
                        "win_rate": float(metrics.win_rate),
                        "profit_factor": float(metrics.profit_factor),
                    },
                    source_refs=refs,
                )
            )
        elif metrics.win_rate > 0.6 and metrics.profit_factor < 1.0:
            observations.append(
                MentorObservation(
                    kind=ObservationKind.RISK,
                    code="big_losses_hidden",
                    title="High win rate with accumulated loss",
                    detail=(
                        f"Win rate of {metrics.win_rate:.0%}, but profit factor "
                        f"{metrics.profit_factor:.2f} (below 1.0): occasional losses "
                        "exceed the frequent gains. Review risk control and stops "
                        "(stop de perda)."
                    ),
                    evidence={
                        "win_rate": float(metrics.win_rate),
                        "profit_factor": float(metrics.profit_factor),
                    },
                    source_refs=refs,
                )
            )

    observations.append(
        MentorObservation(
            kind=ObservationKind.EXERCISE,
            code="journal_prompt",
            title="Decision journal (diário de decisão)",
            detail=(
                "Write the strategy's investment thesis, the criteria that would "
                "invalidate the idea, and what the strategy teaches about the market "
                "and about your behavior."
            ),
            evidence={"trades": int(metrics.trades)},
            source_refs=refs,
        )
    )

    facts: dict[str, Any] = {
        "strategy_name": result.strategy_name,
        "params": dict(result.params),
        "total_return": float(metrics.total_return),
        "max_drawdown": float(metrics.max_drawdown),
        "trades": int(metrics.trades),
        "win_rate": metrics.win_rate,
        "profit_factor": metrics.profit_factor,
        "benchmark_name": target.name,
        "benchmark_return": float(target.total_return),
        "cost_model_id": model_id,
        "cost_is_default": bool(result.cost_is_default),
        "total_costs": float(metrics.total_costs.amount),
        "realized_pnl": float(metrics.realized_pnl.amount),
    }
    return ReviewPacket(
        subject="backtest",
        subject_id=f"{result.instrument.id}:{result.strategy_name}",
        generated_at=datetime.now(UTC),
        facts=facts,
        observations=observations,
        limitations=list(COMMON_LIMITATIONS),
    )


def _run_backtest(
    instrument: Instrument,
    bars: BarSeries,
    strategy_name: str,
    params: dict[str, Any],
    cost_schedule: CostSchedule,
    calendar: SessionCalendar,
    config: BacktestConfig,
) -> BacktestReport:
    """Run one backtest for the diagnostics (monkeypatchable test seam).

    Builds the strategy from the registry, runs the event-driven engine over
    ``bars`` and wraps the result in a report. Callers pass positional
    arguments so tests can replace this helper with a deterministic stub.
    """
    strategy = get_strategy(strategy_name, params)
    result = run_backtest(instrument, bars, strategy, cost_schedule, calendar, config)
    return build_backtest_report(result)


def _variant_candidates(value: object) -> list[Any]:
    """Return ±25% candidates for numeric (non-bool) strategy parameters."""
    if isinstance(value, bool):
        return []
    if isinstance(value, int):
        return [max(1, int(round(value * 0.75))), int(round(value * 1.25))]
    if isinstance(value, Decimal):
        return [value * Decimal("0.75"), value * Decimal("1.25")]
    if isinstance(value, float):
        return [value * 0.75, value * 1.25]
    return []


def _slice_bars(bars: BarSeries, subset: tuple[Bar, ...]) -> BarSeries:
    """Build a new BarSeries preserving instrument, timeframe and provenance."""
    return BarSeries(
        instrument_id=bars.instrument_id,
        timeframe=bars.timeframe,
        provenance=bars.provenance,
        bars=subset,
    )


def review_strategy_robustness(
    instrument: Instrument,
    bars: BarSeries,
    strategy_name: str,
    params: dict[str, Any],
    cost_schedule: CostSchedule,
    calendar: SessionCalendar,
    config: BacktestConfig,
) -> ReviewPacket:
    """Review robustness via 70/30 split and ±25% parameter sensitivity."""
    n = len(bars.bars)
    if n < 2:
        raise InsufficientDataError(
            f"robustness review requires at least 2 bars, got {n}"
        )
    split_index = int(n * 0.7)
    if split_index == 0 or split_index >= n:
        raise InsufficientDataError(
            "robustness review needs non-empty in-sample and out-of-sample windows; "
            f"got n={n}, split_index={split_index}"
        )
    in_sample = _slice_bars(bars, bars.bars[:split_index])
    out_of_sample = _slice_bars(bars, bars.bars[split_index:])

    base_in = _run_backtest(
        instrument, in_sample, strategy_name, dict(params), cost_schedule, calendar, config
    )
    base_oos = _run_backtest(
        instrument,
        out_of_sample,
        strategy_name,
        dict(params),
        cost_schedule,
        calendar,
        config,
    )
    base_full = _run_backtest(
        instrument, bars, strategy_name, dict(params), cost_schedule, calendar, config
    )

    variant_returns: list[float] = []
    variants_tested = 0
    for key, value in params.items():
        for candidate in _variant_candidates(value):
            if candidate == value:
                continue
            variant_params: dict[str, Any] = {**params, key: candidate}
            try:
                variant_report = _run_backtest(
                    instrument,
                    bars,
                    strategy_name,
                    variant_params,
                    cost_schedule,
                    calendar,
                    config,
                )
            except (ValidationError, ValueError, KeyError, DomainError):
                continue
            variants_tested += 1
            variant_returns.append(float(variant_report.metrics.total_return))

    base_return = float(base_full.metrics.total_return)
    all_returns = [base_return, *variant_returns]
    sensitivity_range = (
        max(all_returns) - min(all_returns) if len(all_returns) >= 2 else 0.0
    )
    in_sample_return = float(base_in.metrics.total_return)
    out_of_sample_return = float(base_oos.metrics.total_return)
    refs = ["backtest_result"]
    observations: list[MentorObservation] = []

    if (
        sensitivity_range > _MIN_SENSITIVITY_RANGE
        and sensitivity_range > SENSITIVITY_SPREAD * max(abs(base_return), 1e-9)
    ):
        observations.append(
            MentorObservation(
                kind=ObservationKind.RISK,
                code="parameter_sensitivity",
                title="Result sensitive to small parameter changes (sensibilidade a parâmetros)",
                detail=(
                    f"Varying the parameters by ±25% made the return vary "
                    f"{sensitivity_range:.2%} across {variants_tested} variants tested "
                    f"(base return {base_return:.2%}). A result that depends strongly "
                    "on parameters may indicate overfitting (sobreajuste) to history."
                ),
                evidence={
                    "sensitivity_range": sensitivity_range,
                    "base_return": base_return,
                    "variants_tested": variants_tested,
                },
                source_refs=refs,
            )
        )

    if in_sample_return > 0 and out_of_sample_return < 0:
        observations.append(
            MentorObservation(
                kind=ObservationKind.RISK,
                code="oos_divergence",
                title="Divergence between in-sample and out-of-sample (fora da amostra)",
                detail=(
                    f"The in-sample return (first 70%) was "
                    f"{in_sample_return:.2%}, but the out-of-sample return (last 30%) "
                    f"was {out_of_sample_return:.2%}. The idea may not hold outside "
                    "the period used to calibrate the parameters."
                ),
                evidence={
                    "in_sample_return": in_sample_return,
                    "out_of_sample_return": out_of_sample_return,
                },
                source_refs=refs,
            )
        )

    observations.append(
        MentorObservation(
            kind=ObservationKind.EXERCISE,
            code="robustness_exercise",
            title="Robustness exercise (exercício de robustez)",
            detail=(
                "Vary the parameters, compare the out-of-sample result, and ask "
                "yourself: what would invalidate this idea? Record what changed the "
                "result and why."
            ),
            evidence={"variants_tested": variants_tested},
            source_refs=refs,
        )
    )

    facts: dict[str, Any] = {
        "strategy_name": strategy_name,
        "params": dict(params),
        "in_sample_return": in_sample_return,
        "out_of_sample_return": out_of_sample_return,
        "base_full_return": base_return,
        "sensitivity_range": sensitivity_range,
        "variants_tested": variants_tested,
    }
    return ReviewPacket(
        subject="strategy",
        subject_id=strategy_name,
        generated_at=datetime.now(UTC),
        facts=facts,
        observations=observations,
        limitations=list(COMMON_LIMITATIONS),
    )


def review_case_study(result: CaseStudyResult) -> ReviewPacket:
    """Build a deterministic review packet from a case-study result."""
    refs = ["case_study"]
    observations: list[MentorObservation] = []
    benchmark = result.benchmark

    if benchmark is not None:
        if result.total_return < benchmark.total_return:
            observations.append(
                MentorObservation(
                    kind=ObservationKind.QUESTION,
                    code="underperforms_benchmark",
                    title="Return below benchmark (referência)",
                    detail=(
                        f"The case-study return ({result.total_return:.2%}) was below "
                        f"{benchmark.name} ({benchmark.total_return:.2%}) in the same "
                        "period. Ask yourself whether the asset's risk was justified."
                    ),
                    evidence={
                        "strategy_return": float(result.total_return),
                        "benchmark_name": benchmark.name,
                        "benchmark_return": float(benchmark.total_return),
                    },
                    source_refs=refs,
                )
            )
        elif result.total_return > benchmark.total_return:
            observations.append(
                MentorObservation(
                    kind=ObservationKind.STRENGTH,
                    code="beats_benchmark",
                    title="Return above benchmark (referência)",
                    detail=(
                        f"The case-study return ({result.total_return:.2%}) exceeded "
                        f"{benchmark.name} ({benchmark.total_return:.2%}) in the period. "
                        "Check whether a similar advantage repeats in other periods."
                    ),
                    evidence={
                        "strategy_return": float(result.total_return),
                        "benchmark_name": benchmark.name,
                        "benchmark_return": float(benchmark.total_return),
                    },
                    source_refs=refs,
                )
            )

    if result.max_drawdown >= MAX_DRAWDOWN_HIGH:
        observations.append(
            MentorObservation(
                kind=ObservationKind.RISK,
                code="high_drawdown",
                title="High drawdown (queda máxima)",
                detail=(
                    f"The maximum drawdown of {result.max_drawdown:.2%} reached or "
                    f"exceeded {MAX_DRAWDOWN_HIGH:.0%}; assess the maximum decline "
                    "against your horizon and risk tolerance."
                ),
                evidence={"max_drawdown": float(result.max_drawdown)},
                source_refs=refs,
            )
        )

    dividends_total = sum(
        (event.total.amount for event in result.dividends), Decimal("0")
    )
    if dividends_total > 0:
        observations.append(
            MentorObservation(
                kind=ObservationKind.STRENGTH,
                code="income_contributed",
                title="Income (proventos) contributed to the return",
                detail=(
                    f"Dividends (dividendos) received totaled {dividends_total} in the "
                    "asset currency and are part of the total return, although they "
                    "were not reinvested."
                ),
                evidence={"dividends_total": float(dividends_total)},
                source_refs=refs,
            )
        )

    fx_conversion_count = len(result.fx_conversions)
    if fx_conversion_count > 0:
        observations.append(
            MentorObservation(
                kind=ObservationKind.QUESTION,
                code="fx_effect",
                title="FX conversions in the period",
                detail=(
                    f"There were {fx_conversion_count} FX conversions; part of the "
                    "return in the reporting currency may reflect exchange-rate "
                    "(câmbio) variation, not only the asset's performance."
                ),
                evidence={"fx_conversions": int(fx_conversion_count)},
                source_refs=refs,
            )
        )

    observations.append(
        MentorObservation(
            kind=ObservationKind.EXERCISE,
            code="journal_prompt",
            title="Decision journal (diário de decisão)",
            detail=(
                "Write the investment thesis for this asset, the criteria that would "
                "invalidate the idea, and what the case study teaches about return, "
                "risk, income (proventos) and FX (câmbio)."
            ),
            source_refs=refs,
        )
    )

    facts: dict[str, Any] = {
        "instrument_id": result.request.instrument_id,
        "total_return": float(result.total_return),
        "annualized_return": (
            None if result.annualized_return is None else float(result.annualized_return)
        ),
        "max_drawdown": float(result.max_drawdown),
        "benchmark_name": benchmark.name if benchmark is not None else None,
        "benchmark_return": (
            float(benchmark.total_return) if benchmark is not None else None
        ),
        "dividends_total": float(dividends_total),
        "costs": float(result.costs.amount),
        "fx_conversion_count": int(fx_conversion_count),
    }
    limitations = list(COMMON_LIMITATIONS) + [_CASE_STUDY_EXTRA_LIMITATION]
    return ReviewPacket(
        subject="case_study",
        subject_id=result.request.instrument_id,
        generated_at=datetime.now(UTC),
        facts=facts,
        observations=observations,
        limitations=limitations,
    )


def review_paper_portfolio(snapshot: PaperSnapshot) -> ReviewPacket:
    """Build a deterministic review packet from a paper portfolio snapshot."""
    refs = ["paper_snapshot"]
    observations: list[MentorObservation] = []
    rejected_count = sum(
        1 for order in snapshot.orders if order.status is OrderStatus.REJECTED
    )

    if snapshot.equity.amount > 0 and snapshot.positions:
        gross_market_value = sum(
            (abs(position.market_value.amount) for position in snapshot.positions),
            Decimal("0"),
        )
        weight = gross_market_value / snapshot.equity.amount
        if weight > Decimal("0.5"):
            observations.append(
                MentorObservation(
                    kind=ObservationKind.RISK,
                    code="concentration",
                    title="High concentration in a single asset",
                    detail=(
                        f"The position represents {weight:.2%} of the account equity "
                        f"({snapshot.equity.amount:.2f}), above 50%. Assess whether the "
                        "concentration is intentional and compatible with your risk "
                        "tolerance."
                    ),
                    evidence={"weight": float(weight)},
                    source_refs=refs,
                )
            )

    total_pnl = snapshot.realized_pnl.amount + snapshot.unrealized_pnl.amount
    if total_pnl < 0:
        observations.append(
            MentorObservation(
                kind=ObservationKind.QUESTION,
                code="negative_pnl",
                title="Negative accumulated result",
                detail=(
                    f"The realized result ({snapshot.realized_pnl.amount:.2f}) plus "
                    f"the unrealized result ({snapshot.unrealized_pnl.amount:.2f}) is "
                    f"negative ({total_pnl:.2f}). Review the entry theses and risk control."
                ),
                evidence={
                    "realized_pnl": float(snapshot.realized_pnl.amount),
                    "unrealized_pnl": float(snapshot.unrealized_pnl.amount),
                    "total_pnl": float(total_pnl),
                },
                source_refs=refs,
            )
        )

    if rejected_count > 0:
        observations.append(
            MentorObservation(
                kind=ObservationKind.QUESTION,
                code="rejected_orders",
                title="Rejected orders in the simulation",
                detail=(
                    f"There were {rejected_count} rejected orders. Analyze the "
                    "reasons (cash, session, position or risk) to understand whether "
                    "the simulator rules or order sizing need adjustment."
                ),
                evidence={"rejected_orders": int(rejected_count)},
                source_refs=refs,
            )
        )

    trade_count = len(snapshot.trades)
    if trade_count < 5:
        observations.append(
            MentorObservation(
                kind=ObservationKind.RISK,
                code="small_sample",
                title="Small sample size (tamanho da amostra)",
                detail=(
                    f"The portfolio has {trade_count} closed trades, below 5; "
                    "current results may reflect a few events rather than a consistent "
                    "edge."
                ),
                evidence={"trades": int(trade_count)},
                source_refs=refs,
            )
        )

    observations.append(
        MentorObservation(
            kind=ObservationKind.EXERCISE,
            code="journal_prompt",
            title="Decision journal (diário de decisão)",
            detail=(
                "Record the thesis for each order, the reasons for rejections, and "
                "what the simulated portfolio teaches about your sizing and discipline."
            ),
            evidence={"trades": int(trade_count)},
            source_refs=refs,
        )
    )

    facts: dict[str, Any] = {
        "account_id": snapshot.account_id,
        "base_currency": snapshot.base_currency,
        "initial_cash": float(snapshot.initial_cash.amount),
        "cash": float(snapshot.cash.amount),
        "equity": float(snapshot.equity.amount),
        "realized_pnl": float(snapshot.realized_pnl.amount),
        "unrealized_pnl": float(snapshot.unrealized_pnl.amount),
        "positions": len(snapshot.positions),
        "trades": len(snapshot.trades),
        "rejected_orders_count": int(rejected_count),
    }
    return ReviewPacket(
        subject="paper_trading",
        subject_id=snapshot.account_id,
        generated_at=datetime.now(UTC),
        facts=facts,
        observations=observations,
        limitations=list(COMMON_LIMITATIONS) + list(PAPER_LIMITATIONS),
    )
