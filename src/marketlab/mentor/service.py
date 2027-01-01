"""Mentor service: grounded reviews and chat with deterministic fallback.

The service never computes market numbers. It formats deterministic review
packets and bounded context, calls the optional :class:`MentorLLM` port, checks
LLM output against the supplied context with :func:`find_ungrounded_numbers`,
persists every review (and chat turn) with provenance flags and returns a
:class:`MentorReply`. Without an LLM it produces deterministic pt-BR text.
"""

from __future__ import annotations

from datetime import UTC, datetime

from marketlab.education.content import EducationArticle, EducationLibrary
from marketlab.mentor.context import build_context, format_value
from marketlab.mentor.grounding import find_ungrounded_numbers
from marketlab.mentor.llm import MentorLLM
from marketlab.mentor.models import (
    ChatMessage,
    JournalEntry,
    LearningProfile,
    MentorObservation,
    MentorReply,
    ObservationKind,
    ReviewPacket,
)
from marketlab.mentor.prompts import SYSTEM_PROMPT
from marketlab.storage.repositories import (
    MentorRepository,
    MentorReviewRecord,
)

_KIND_ORDER: tuple[ObservationKind, ...] = (
    ObservationKind.STRENGTH,
    ObservationKind.RISK,
    ObservationKind.QUESTION,
    ObservationKind.EXERCISE,
)
_KIND_LABELS: dict[ObservationKind, str] = {
    ObservationKind.STRENGTH: "Força",
    ObservationKind.RISK: "Risco",
    ObservationKind.QUESTION: "Pergunta",
    ObservationKind.EXERCISE: "Exercício",
}
_DISCLAIMER = "Este conteúdo é educacional e não é recomendação de investimento."


def _observation_line(observation: MentorObservation) -> str:
    evidence = (
        ", ".join(
            f"{key}={format_value(value)}"
            for key, value in sorted(observation.evidence.items())
        )
        or "nenhuma"
    )
    refs = ", ".join(observation.source_refs) or "nenhuma"
    return (
        f"- {observation.title}: {observation.detail} "
        f"(evidências: {evidence}; refs: {refs})"
    )


def deterministic_review_text(packet: ReviewPacket) -> str:
    """Build a pt-BR deterministic review using only values from ``packet``."""
    lines: list[str] = [
        "Revisão determinística: o mentor com LLM está desativado "
        "(nenhum LLM configurado); este texto foi montado por regras a partir "
        "do pacote de análise, sem gerar novos números.",
        f"Pacote: {packet.subject} ({packet.subject_id})",
        "",
        "Fatos:",
    ]
    if packet.facts:
        lines.extend(
            f"- {key}: {format_value(value)}" for key, value in packet.facts.items()
        )
    else:
        lines.append("- (nenhum fato informado)")

    lines.extend(["", "Observações:"])
    any_observation = False
    for kind in _KIND_ORDER:
        group = [obs for obs in packet.observations if obs.kind is kind]
        if not group:
            continue
        any_observation = True
        lines.append(f"{_KIND_LABELS[kind]}:")
        lines.extend(_observation_line(obs) for obs in group)
    if not any_observation:
        lines.append("- (nenhuma observação)")

    lines.extend(["", "Limitações:"])
    if packet.limitations:
        lines.extend(f"- {limitation}" for limitation in packet.limitations)
    else:
        lines.append("- (nenhuma limitação informada)")

    lines.extend(["", _DISCLAIMER])
    return "\n".join(lines)


def _deterministic_chat_text(packet: ReviewPacket | None) -> str:
    parts: list[str] = [
        "Resposta determinística do mentor: o mentor com LLM não está configurado "
        "(LLM desativado); esta resposta foi montada por regras, sem LLM.",
    ]
    if packet is not None:
        parts.append(deterministic_review_text(packet))
    else:
        parts.append(
            "Nenhum pacote de análise foi fornecido para esta pergunta. "
            "Consulte o material didático e registre seus objetivos no diário de estudos."
        )
    parts.append(_DISCLAIMER)
    return "\n\n".join(parts)


def _grounding_warnings(text: str, context: str) -> list[str]:
    ungrounded = find_ungrounded_numbers(text, context)
    if not ungrounded:
        return []
    return [f"Números não encontrados no contexto: {', '.join(ungrounded)}"]


class MentorService:
    """Application service for mentor reviews, chat, profile and journal."""

    def __init__(
        self,
        repository: MentorRepository,
        llm: MentorLLM | None = None,
        education: EducationLibrary | None = None,
    ) -> None:
        self._repository = repository
        self._llm = llm
        self._education = education

    def profile(self) -> LearningProfile:
        return self._repository.get_profile()

    def save_profile(self, profile: LearningProfile) -> None:
        self._repository.save_profile(profile)

    def journal(self) -> list[JournalEntry]:
        return self._repository.list_journal()

    def add_journal(self, subject_type: str, subject_id: str, note: str) -> JournalEntry:
        return self._repository.add_journal(subject_type, subject_id, note)

    def history(self, limit: int = 20) -> list[ChatMessage]:
        """Return stored chat messages in chronological order."""
        return [
            ChatMessage.model_validate({"role": record.role, "content": record.content})
            for record in self._repository.list_chat(limit)
        ]

    def recent_reviews(self, limit: int = 20) -> list[MentorReviewRecord]:
        return self._repository.list_reviews(limit)

    def _articles(self) -> list[EducationArticle]:
        if self._education is None:
            return []
        return list(self._education.articles())

    def review(self, packet: ReviewPacket) -> MentorReply:
        profile = self.profile()
        articles = self._articles()
        context = build_context(
            packet,
            profile,
            articles,
            self.recent_reviews()[:5],
            self.journal()[:10],
        )
        if self._llm is None:
            text = deterministic_review_text(packet)
            used_llm = False
            warnings: list[str] = []
        else:
            messages = [
                ChatMessage(
                    role="user",
                    content=(
                        "Revise o pacote de análise abaixo e ofereça feedback educativo."
                        f"\n\n{context}"
                    ),
                )
            ]
            text = self._llm.complete(SYSTEM_PROMPT, messages)
            used_llm = True
            warnings = _grounding_warnings(text, context)
        review_id = self._repository.add_review(
            packet,
            response_text=text,
            context_snapshot=context,
            used_llm=used_llm,
            warnings=warnings,
        )
        return MentorReply(
            text=text,
            used_llm=used_llm,
            review_id=review_id,
            warnings=warnings,
        )

    def chat(self, question: str, packet: ReviewPacket | None = None) -> MentorReply:
        if packet is not None:
            chat_packet = packet.model_copy(update={"subject": "chat"})
        else:
            chat_packet = ReviewPacket(
                subject="chat",
                subject_id="",
                generated_at=datetime.now(UTC),
                facts={"question": question},
                observations=[],
                limitations=[],
            )
        profile = self.profile()
        articles = self._articles()
        context = build_context(
            packet,
            profile,
            articles,
            self.recent_reviews()[:5],
            self.journal()[:10],
            question=question,
        )
        if self._llm is None:
            text = _deterministic_chat_text(packet)
            used_llm = False
            warnings: list[str] = []
        else:
            prior = self.history(limit=10)
            new_message = ChatMessage(
                role="user",
                content=f"Contexto:\n{context}\n\nPergunta do usuário: {question}",
            )
            text = self._llm.complete(SYSTEM_PROMPT, [*prior, new_message])
            used_llm = True
            warnings = _grounding_warnings(text, f"{context}\n{question}")
        review_id = self._repository.add_review(
            chat_packet,
            response_text=text,
            context_snapshot=context,
            used_llm=used_llm,
            warnings=warnings,
        )
        self._repository.add_chat(review_id, "user", question)
        self._repository.add_chat(review_id, "assistant", text)
        return MentorReply(
            text=text,
            used_llm=used_llm,
            review_id=review_id,
            warnings=warnings,
        )

