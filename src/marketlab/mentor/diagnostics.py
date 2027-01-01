"""Deterministic mentor diagnostics: rule-based review packets.

Every function in this module is pure and deterministic (apart from the
``generated_at`` timestamp): it reads backtest or case-study outputs, emits
fixed rule-based observations with pt-BR explanations, attaches numeric
evidence and source references, and lists known limitations. No LLM is called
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
        "Os resultados dependem da qualidade dos dados históricos e do provedor; "
        "lacunas, atrasos ou ajustes diferentes podem alterar as conclusões."
    ),
    (
        "Datas de dividendos e desdobramentos são simplificadas e baseadas nos "
        "dados do provedor."
    ),
    "Impostos e tributos não são modelados.",
    (
        "Há viés de sobrevivência porque o universo considera instrumentos "
        "listados atualmente."
    ),
    "Desempenho passado não garante resultados futuros.",
    "Conteúdo educacional, não é recomendação de investimento.",
]

_CASE_STUDY_EXTRA_LIMITATION = "Impostos não modelados; dividendos não reinvestidos."

#: Paper-trading specific limitations appended to :data:`COMMON_LIMITATIONS`.
PAPER_LIMITATIONS: list[str] = [
    (
        "Execuções simuladas usam a última cotação disponível com os custos e o "
        "slippage configurados; preços praticados no mercado real podem diferir."
    ),
    "Não há execuções parciais: cada ordem é integralmente preenchida ou rejeitada.",
    "Não há livro de ofertas nem modelagem de liquidez ou profundidade de mercado.",
    "Cada conta de paper trading acompanha um único instrumento e uma única moeda.",
    (
        "Não há agendamento automático: stops, ordens abertas e avaliações de "
        "estratégia só são processados quando o usuário solicita."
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
                title="Drawdown elevado",
                detail=(
                    f"O drawdown máximo de {metrics.max_drawdown:.2%} atingiu ou superou "
                    f"{MAX_DRAWDOWN_HIGH:.0%}. Avalie se a queda máxima é compatível com "
                    "seu plano e com o tamanho das posições."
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
                title="Amostra pequena de operações",
                detail=(
                    f"A simulação tem {metrics.trades} operações, abaixo de {MIN_TRADES}; "
                    "estatísticas de acerto e resultado podem ser fruto de sorte ou de "
                    "poucos eventos."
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
                title="Custos consomem parcela relevante do lucro bruto",
                detail=(
                    f"Os custos das operações ({costs_total:.2f}) representam "
                    f"{share:.0%} do lucro bruto das operações vencedoras "
                    f"({gross_profit:.2f}), no limite de {COST_SHARE_HIGH:.0%}. "
                    "Revise o modelo de custos e a frequência de giro."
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
                title="Desempenho abaixo do benchmark",
                detail=(
                    f"O retorno da estratégia ({metrics.total_return:.2%}) ficou abaixo de "
                    f"{target.name} ({target.total_return:.2%}). Pergunte-se se o risco "
                    "assumido se justifica frente à alternativa de referência."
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
                title="Desempenho acima do benchmark",
                detail=(
                    f"O retorno da estratégia ({metrics.total_return:.2%}) superou "
                    f"{target.name} ({target.total_return:.2%}) no período simulado; "
                    "verifique se a vantagem se mantém em outros períodos e custos."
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
                    title="Ganhos assimétricos apesar da taxa de acerto baixa",
                    detail=(
                        f"Taxa de acerto de {metrics.win_rate:.0%} com fator de lucro "
                        f"{metrics.profit_factor:.2f}: poucos acertos grandes compensam "
                        "muitas perdas pequenas. É preciso tolerar sequências de perdas."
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
                    title="Taxa de acerto alta com prejuízo acumulado",
                    detail=(
                        f"Taxa de acerto de {metrics.win_rate:.0%}, porém fator de lucro "
                        f"{metrics.profit_factor:.2f} (abaixo de 1,0): as perdas pontuais "
                        "superam os ganhos frequentes. Revise o controle de risco e os "
                        "stops."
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
            title="Diário de decisão",
            detail=(
                "Escreva a tese de investimento da estratégia, os critérios que "
                "invalidariam a ideia e o que a estratégia ensina sobre o mercado e "
                "sobre seu comportamento."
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
                title="Resultado sensível a pequenas mudanças de parâmetros",
                detail=(
                    f"Variar os parâmetros em ±25% fez o retorno variar "
                    f"{sensitivity_range:.2%} entre {variants_tested} variantes testadas "
                    f"(retorno base {base_return:.2%}). Um resultado que depende "
                    "fortemente dos parâmetros pode indicar sobreajuste ao histórico."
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
                title="Divergência entre amostra interna e externa",
                detail=(
                    f"O retorno na amostra interna (primeiros 70%) foi "
                    f"{in_sample_return:.2%}, mas na amostra externa (últimos 30%) foi "
                    f"{out_of_sample_return:.2%}. A ideia pode não se sustentar fora "
                    "do período usado para calibrar os parâmetros."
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
            title="Exercício de robustez",
            detail=(
                "Varie os parâmetros, compare o resultado na amostra externa e "
                "pergunte-se: o que invalidaria esta ideia? Registre o que mudou o "
                "resultado e por quê."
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
                    title="Retorno abaixo do benchmark",
                    detail=(
                        f"O retorno do estudo ({result.total_return:.2%}) ficou abaixo de "
                        f"{benchmark.name} ({benchmark.total_return:.2%}) no mesmo "
                        "período. Pergunte-se se o risco do ativo se justificou."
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
                    title="Retorno acima do benchmark",
                    detail=(
                        f"O retorno do estudo ({result.total_return:.2%}) superou "
                        f"{benchmark.name} ({benchmark.total_return:.2%}) no período. "
                        "Verifique se vantagem semelhante se repete em outros períodos."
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
                title="Drawdown elevado",
                detail=(
                    f"O drawdown máximo de {result.max_drawdown:.2%} atingiu ou superou "
                    f"{MAX_DRAWDOWN_HIGH:.0%}; avalie a queda máxima frente ao seu "
                    "horizonte e à sua tolerância a risco."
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
                title="Proventos contribuíram para o retorno",
                detail=(
                    f"Os dividendos recebidos somaram {dividends_total} na moeda do "
                    "ativo e fazem parte do retorno total, embora não tenham sido "
                    "reinvestidos."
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
                title="Conversões cambiais no período",
                detail=(
                    f"Foram registradas {fx_conversion_count} conversões cambiais; "
                    "parte do retorno em moeda de referência pode refletir variação "
                    "do câmbio, e não apenas o desempenho do ativo."
                ),
                evidence={"fx_conversions": int(fx_conversion_count)},
                source_refs=refs,
            )
        )

    observations.append(
        MentorObservation(
            kind=ObservationKind.EXERCISE,
            code="journal_prompt",
            title="Diário de decisão",
            detail=(
                "Escreva a tese do investimento neste ativo, os critérios que "
                "invalidariam a ideia e o que o estudo de caso ensina sobre retorno, "
                "risco, proventos e câmbio."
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
                    title="Concentração elevada em um único ativo",
                    detail=(
                        f"A posição representa {weight:.2%} do patrimônio da conta "
                        f"({snapshot.equity.amount:.2f}), acima de 50%. Avalie se a "
                        "concentração é intencional e compatível com sua tolerância a risco."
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
                title="Resultado acumulado negativo",
                detail=(
                    f"O resultado realizado ({snapshot.realized_pnl.amount:.2f}) somado "
                    f"ao não realizado ({snapshot.unrealized_pnl.amount:.2f}) é negativo "
                    f"({total_pnl:.2f}). Revise as teses de entrada e o controle de risco."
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
                title="Ordens rejeitadas na simulação",
                detail=(
                    f"Foram registradas {rejected_count} ordens rejeitadas. Analise os "
                    "motivos (saldo, sessão, posição ou risco) para entender se as regras "
                    "do simulador ou o dimensionamento das ordens precisam de ajuste."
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
                title="Amostra pequena de operações",
                detail=(
                    f"A carteira tem {trade_count} operações encerradas, abaixo de 5; "
                    "os resultados atuais podem refletir poucos eventos e não uma "
                    "vantagem consistente."
                ),
                evidence={"trades": int(trade_count)},
                source_refs=refs,
            )
        )

    observations.append(
        MentorObservation(
            kind=ObservationKind.EXERCISE,
            code="journal_prompt",
            title="Diário de decisão",
            detail=(
                "Registre a tese de cada ordem, os motivos das rejeições e o que a "
                "carteira simulada ensina sobre seu dimensionamento e disciplina."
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
