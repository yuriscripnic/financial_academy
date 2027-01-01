"""Deterministic mentor diagnostics: rule-based review packets.

The mentor package turns backtest results, strategy robustness checks and case
studies into immutable :class:`ReviewPacket` objects that separate facts,
interpretations (observations) and limitations. It never calls an LLM and
never produces financial numbers on its own.
"""

from marketlab.mentor.diagnostics import (
    COMMON_LIMITATIONS,
    COST_SHARE_HIGH,
    MAX_DRAWDOWN_HIGH,
    MIN_TRADES,
    PAPER_LIMITATIONS,
    SENSITIVITY_SPREAD,
    review_backtest,
    review_case_study,
    review_paper_portfolio,
    review_strategy_robustness,
)
from marketlab.mentor.models import (
    MentorObservation,
    ObservationKind,
    ReviewPacket,
)

__all__ = [
    "COMMON_LIMITATIONS",
    "COST_SHARE_HIGH",
    "MAX_DRAWDOWN_HIGH",
    "MIN_TRADES",
    "PAPER_LIMITATIONS",
    "SENSITIVITY_SPREAD",
    "MentorObservation",
    "ObservationKind",
    "ReviewPacket",
    "review_backtest",
    "review_case_study",
    "review_paper_portfolio",
    "review_strategy_robustness",
]
