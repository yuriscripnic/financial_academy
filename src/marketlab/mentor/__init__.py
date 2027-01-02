"""Deterministic mentor diagnostics and grounded mentoring primitives.

The diagnostics turn backtest results, strategy robustness checks, paper
portfolios and case studies into immutable :class:`ReviewPacket` objects that
separate facts, interpretations (observations) and limitations, never calling
an LLM and never producing financial numbers on their own.

The optional LLM path lives in :mod:`marketlab.mentor.llm` and
:mod:`marketlab.mentor.service`: it receives only the bounded deterministic
context, is guarded by :mod:`marketlab.mentor.grounding`, and falls back to
deterministic English text (preserving important Brazilian Portuguese terms in
parentheses) when no LLM is configured.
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
    ChatMessage,
    JournalEntry,
    LearningProfile,
    MentorObservation,
    MentorReply,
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
    "ChatMessage",
    "JournalEntry",
    "LearningProfile",
    "MentorObservation",
    "MentorReply",
    "ObservationKind",
    "ReviewPacket",
    "review_backtest",
    "review_case_study",
    "review_paper_portfolio",
    "review_strategy_robustness",
]
