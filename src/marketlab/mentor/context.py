"""Build the bounded English context supplied to the mentor LLM.

The context is assembled only from deterministic artifacts: the review packet
(facts, observations, limitations), the learner profile, the recent learning
journal, previous mentor reviews (truncated), educational article excerpts and
the user's question. It never includes raw market bars and never computes new
market numbers; every number in the context comes from the packet itself.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from marketlab.education.content import EducationArticle
from marketlab.mentor.models import JournalEntry, LearningProfile, ReviewPacket
from marketlab.storage.repositories import MentorReviewRecord

MAX_JOURNAL_ENTRIES = 10
MAX_RECENT_REVIEWS = 5
MAX_REVIEW_CHARS = 500
MAX_ARTICLE_CHARS = 1200
_EXPLANATION_SECTIONS = ("Explanation", "Explicação")


def format_value(value: Any) -> str:
    """Render a packet fact or evidence value deterministically."""
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    if isinstance(value, (list, tuple)):
        return json.dumps(list(value), ensure_ascii=False, default=str)
    return str(value)


def _packet_section(packet: ReviewPacket | None) -> list[str]:
    if packet is None:
        return ["no packet provided."]
    lines = [
        f"subject={packet.subject}",
        f"subject_id={packet.subject_id}",
        f"generated_at={packet.generated_at.isoformat()}",
    ]
    if packet.facts:
        lines.append("facts:")
        for key, value in packet.facts.items():
            lines.append(f"{key}={format_value(value)}")
    else:
        lines.append("facts: (none)")
    if packet.observations:
        lines.append("observations:")
        for observation in packet.observations:
            kind = observation.kind.value.upper()
            evidence = (
                ", ".join(
                    f"{key}={format_value(value)}"
                    for key, value in sorted(observation.evidence.items())
                )
                or "none"
            )
            refs = ", ".join(observation.source_refs) or "none"
            lines.append(
                f"[{kind}] {observation.code}: {observation.title} — "
                f"{observation.detail} (evidence: {evidence}; refs: {refs})"
            )
    else:
        lines.append("observations: (none)")
    if packet.limitations:
        lines.append("limitations:")
        lines.extend(f"- {item}" for item in packet.limitations)
    else:
        lines.append("limitations: (none)")
    return lines


def _profile_section(profile: LearningProfile) -> list[str]:
    goals = "; ".join(profile.goals) if profile.goals else "(none)"
    topics = "; ".join(profile.topics_studied) if profile.topics_studied else "(none)"
    return [
        f"level={profile.experience_level}",
        f"risk_tolerance={profile.self_declared_risk_tolerance}",
        f"goals={goals}",
        f"topics_studied={topics}",
    ]


def _journal_section(journal: Sequence[JournalEntry]) -> list[str]:
    entries = list(journal)[:MAX_JOURNAL_ENTRIES]
    if not entries:
        return ["(no journal entries)"]
    return [
        f"- [{entry.subject_type}:{entry.subject_id}] "
        f"{entry.created_at.isoformat()}: {entry.note}"
        for entry in entries
    ]


def _reviews_section(reviews: Sequence[MentorReviewRecord]) -> list[str]:
    records = list(reviews)[:MAX_RECENT_REVIEWS]
    if not records:
        return ["(no previous reviews)"]
    return [
        f"- [{record.subject}] {record.subject_id} (id={record.id}): "
        f"{record.response_text[:MAX_REVIEW_CHARS]}"
        for record in records
    ]


def _articles_section(articles: Sequence[EducationArticle]) -> list[str]:
    if not articles:
        return ["(no learning material available)"]
    lines: list[str] = []
    for article in articles:
        explanation = next(
            (
                (article.sections.get(heading) or "").strip()
                for heading in _EXPLANATION_SECTIONS
                if (article.sections.get(heading) or "").strip()
            ),
            "",
        )
        excerpt = explanation[:MAX_ARTICLE_CHARS]
        lines.append(f"- {article.title} (slug={article.slug}): {excerpt}")
    return lines


def build_context(
    packet: ReviewPacket | None,
    profile: LearningProfile,
    articles: Sequence[EducationArticle] = (),
    recent_reviews: Sequence[MentorReviewRecord] = (),
    journal: Sequence[JournalEntry] = (),
    question: str | None = None,
) -> str:
    """Render the bounded English context for the mentor LLM."""
    sections: list[tuple[str, list[str]]] = [
        ("PACKET", _packet_section(packet)),
        ("PROFILE", _profile_section(profile)),
        ("JOURNAL", _journal_section(journal)),
        ("PREVIOUS REVIEWS", _reviews_section(recent_reviews)),
        ("LEARNING MATERIAL", _articles_section(articles)),
        ("QUESTION", [question if question is not None else "(no question)"]),
    ]
    blocks = [heading + "\n" + "\n".join(lines) for heading, lines in sections]
    return "\n\n".join(blocks)
