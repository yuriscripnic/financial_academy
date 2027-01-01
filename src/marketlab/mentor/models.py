"""Immutable models for deterministic mentor review packets.

A review packet separates three layers so an AI assistant (or a human reader)
never confuses them:

* ``facts``: raw values copied deterministically from backtest or case-study
  outputs, with no interpretation;
* ``observations``: rule-based interpretations, each with a ``kind``, a
  machine-readable ``code``, a pt-BR explanation, numeric ``evidence`` and
  ``source_refs`` pointing back to the originating artifact;
* ``limitations``: known methodological caveats that always travel with the
  packet.

Generating a packet never calls an LLM and never fabricates market data.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

EvidenceValue = str | float | int


class ObservationKind(StrEnum):
    """Nature of a mentor observation, kept distinct from raw facts."""

    STRENGTH = "strength"
    RISK = "risk"
    QUESTION = "question"
    EXERCISE = "exercise"


class MentorObservation(BaseModel):
    """One deterministic interpretation with supporting evidence."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ObservationKind
    code: str
    title: str
    detail: str
    evidence: dict[str, EvidenceValue] = Field(default_factory=dict)
    source_refs: list[str] = Field(default_factory=list)

    @field_validator("code", "title", "detail")
    @classmethod
    def _check_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class ReviewPacket(BaseModel):
    """Deterministic review packet for a backtest, strategy or case study."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    subject: Literal["backtest", "strategy", "paper_trading", "case_study"]
    subject_id: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    facts: dict[str, Any]
    observations: list[MentorObservation]
    limitations: list[str]

    @field_validator("subject_id")
    @classmethod
    def _check_subject_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    @field_validator("generated_at")
    @classmethod
    def _check_generated_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value.astimezone(UTC)


class LearningProfile(BaseModel):
    """Self-declared learner profile used to tailor mentor explanations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    experience_level: Literal["beginner", "intermediate", "advanced"] = "beginner"
    goals: list[str] = Field(default_factory=list)
    self_declared_risk_tolerance: Literal["low", "medium", "high"] = "medium"
    topics_studied: list[str] = Field(default_factory=list)


class JournalEntry(BaseModel):
    """A timestamped learning-journal note about a subject."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    created_at: datetime
    subject_type: str
    subject_id: str
    note: str

    @field_validator("created_at")
    @classmethod
    def _check_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value.astimezone(UTC)
