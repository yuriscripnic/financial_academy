"""Mentor page: grounded reviews, chat, profile and learning journal.

Rendering never calls the LLM or the network: the optional LLM adapter is only
instantiated to show its status, and every ``complete`` call happens inside a
button handler ("Generate review" or "Ask"). The OpenCode Go adapter
(``OPENCODE_API_KEY``) is preferred when configured; otherwise the Anthropic
adapter is used if its key is set. Without a key, or when the adapter cannot be
initialised, the page falls back to the deterministic mentor and explains that
in a banner. The mentor explains and never replaces the deterministic
calculations of the platform.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

import pandas as pd
import streamlit as st

from marketlab.app.container import AppServices, build_services
from marketlab.backtest.report import BacktestReport
from marketlab.case_study.service import CaseStudyResult
from marketlab.domain.errors import DomainError
from marketlab.mentor.context import format_value
from marketlab.mentor.diagnostics import (
    review_backtest,
    review_case_study,
    review_paper_portfolio,
)
from marketlab.mentor.llm import (
    AnthropicMentorLLM,
    MentorLLM,
    MentorUnavailableError,
    OpenCodeGoMentorLLM,
)
from marketlab.mentor.models import (
    LearningProfile,
    MentorReply,
    ObservationKind,
    ReviewPacket,
)
from marketlab.mentor.service import MentorService
from marketlab.paper import PaperSnapshot

st.set_page_config(page_title="Mentor", layout="wide")

_DISCLAIMER = (
    "Educational content — not investment advice (não é recomendação de "
    "investimento)."
)
_KIND_LABELS: dict[ObservationKind, str] = {
    ObservationKind.STRENGTH: "Strength (Força)",
    ObservationKind.RISK: "Risk (Risco)",
    ObservationKind.QUESTION: "Question (Pergunta)",
    ObservationKind.EXERCISE: "Exercise (Exercício)",
}
_ExperienceLevel = Literal["beginner", "intermediate", "advanced"]
_RiskTolerance = Literal["low", "medium", "high"]
_EXPERIENCE_CHOICES: dict[_ExperienceLevel, str] = {
    "beginner": "Beginner (Iniciante)",
    "intermediate": "Intermediate (Intermediário)",
    "advanced": "Advanced (Avançado)",
}
_RISK_CHOICES: dict[_RiskTolerance, str] = {
    "low": "Low (Baixa)",
    "medium": "Medium (Média)",
    "high": "High (Alta)",
}
_EXPERIENCE_TEXT: dict[str, str] = {
    "beginner": "beginner (iniciante)",
    "intermediate": "intermediate (intermediário)",
    "advanced": "advanced (avançado)",
}
_RISK_TEXT: dict[str, str] = {
    "low": "low (baixa)",
    "medium": "medium (média)",
    "high": "high (alta)",
}
_SUBJECT_TYPES: tuple[str, ...] = (
    "strategy",
    "backtest",
    "case_study",
    "paper_trading",
)
_HANDLED_ERRORS = (MentorUnavailableError, DomainError, ValueError, KeyError)
_FLASH_KEY = "mentor_flash"
_PACKET_CHOICE_KEY = "mentor_packet_choice"


def _push_flash(level: str, message: str) -> None:
    """Queue a message to be rendered on the next script rerun."""
    current = st.session_state.get(_FLASH_KEY)
    items: list[tuple[str, str]] = list(current) if isinstance(current, list) else []
    items.append((level, message))
    st.session_state[_FLASH_KEY] = items


@st.cache_resource
def _get_services() -> AppServices:
    return build_services()


def _build_mentor_service(services: AppServices) -> tuple[MentorService, str, str]:
    """Build the mentor service plus the LLM status banner (level, message)."""
    llm: MentorLLM | None = None
    settings = services.settings
    opencode_key = settings.opencode_api_key
    anthropic_key = settings.anthropic_api_key
    if opencode_key is not None and opencode_key.get_secret_value().strip():
        try:
            llm = OpenCodeGoMentorLLM(
                api_key=opencode_key.get_secret_value(),
                model=settings.opencode_model,
                base_url=settings.opencode_base_url,
                session_id=settings.opencode_session,
            )
        except Exception as exc:
            banner = (
                "Mentor LLM disabled — could not initialize OpenCode Go "
                f"({exc}). Reviews and chats use deterministic mode, without "
                "network calls."
            )
            banner_level = "warning"
        else:
            banner = (
                f"LLM active — OpenCode Go, model {settings.opencode_model}. "
                "Responses are checked against the deterministic context and "
                "the mentor never replaces the platform's calculations."
            )
            banner_level = "success"
    elif anthropic_key is not None and anthropic_key.get_secret_value().strip():
        try:
            llm = AnthropicMentorLLM(
                api_key=anthropic_key.get_secret_value(),
                model=settings.mentor_model,
            )
        except Exception as exc:
            banner = (
                "Mentor LLM disabled — could not initialize the Anthropic LLM "
                f"({exc}). Reviews and chats use deterministic mode, without "
                "network calls."
            )
            banner_level = "warning"
        else:
            banner = (
                f"LLM active — Anthropic, model {settings.mentor_model}. "
                "Responses are checked against the deterministic context and "
                "the mentor never replaces the platform's calculations."
            )
            banner_level = "success"
    else:
        banner = (
            "Mentor LLM disabled — no OPENCODE_API_KEY or "
            "MARKETLAB_ANTHROPIC_API_KEY configured. Reviews and chats use "
            "deterministic mode (modo determinístico), without network calls."
        )
        banner_level = "info"
    service = MentorService(
        repository=services.mentor_repository,
        llm=llm,
        education=services.education,
    )
    return service, banner_level, banner


def _evidence_text(evidence: Mapping[str, object]) -> str:
    if not evidence:
        return "—"
    return ", ".join(
        f"{key}={format_value(value)}" for key, value in sorted(evidence.items())
    )


def _render_reply(reply: MentorReply) -> None:
    badge = "LLM response" if reply.used_llm else "Deterministic review"
    st.markdown(f"**{badge}**")
    st.markdown(reply.text)
    for warning in reply.warnings:
        st.warning(warning)
    if not reply.used_llm:
        st.caption(
            "Deterministic mode (modo determinístico): no LLM call was made; "
            "the text was assembled by rules from the packet and the "
            "pedagogical context."
        )
    st.markdown(f"**Disclaimer:** {_DISCLAIMER}")


def _render_profile(service: MentorService) -> None:
    profile = service.profile()
    st.subheader("Profile (Perfil)")
    level_text = _EXPERIENCE_TEXT.get(
        profile.experience_level, profile.experience_level
    )
    risk_text = _RISK_TEXT.get(
        profile.self_declared_risk_tolerance, profile.self_declared_risk_tolerance
    )
    goals_text = "; ".join(profile.goals) if profile.goals else "(none)"
    topics_text = (
        ", ".join(profile.topics_studied) if profile.topics_studied else "(none)"
    )
    st.markdown(
        f"**Current profile:** level {level_text}; self-declared risk "
        f"tolerance (tolerância a risco): {risk_text}.\n\n"
        f"- **Goals:** {goals_text}\n"
        f"- **Topics studied:** {topics_text}"
    )
    experience_labels = list(_EXPERIENCE_CHOICES.values())
    experience_index = list(_EXPERIENCE_CHOICES).index(profile.experience_level)
    risk_labels = list(_RISK_CHOICES.values())
    risk_index = list(_RISK_CHOICES).index(profile.self_declared_risk_tolerance)
    with st.form("mentor_profile_form"):
        selected_experience = st.selectbox(
            "Experience level",
            options=experience_labels,
            index=experience_index,
            key="mentor_profile_experience",
        )
        selected_risk = st.selectbox(
            "Self-declared risk tolerance (tolerância a risco)",
            options=risk_labels,
            index=risk_index,
            key="mentor_profile_risk",
        )
        goals_text_input = st.text_area(
            "Goals (one per line)",
            value="\n".join(profile.goals),
            key="mentor_profile_goals",
        )
        topics_text_input = st.text_input(
            "Topics studied (comma-separated)",
            value=", ".join(profile.topics_studied),
            key="mentor_profile_topics",
        )
        submitted = st.form_submit_button("Save profile")
    if submitted:
        experience_value = next(
            value
            for value, label in _EXPERIENCE_CHOICES.items()
            if label == selected_experience
        )
        risk_value = next(
            value for value, label in _RISK_CHOICES.items() if label == selected_risk
        )
        try:
            new_profile = LearningProfile(
                experience_level=experience_value,
                goals=[
                    line.strip()
                    for line in goals_text_input.splitlines()
                    if line.strip()
                ],
                self_declared_risk_tolerance=risk_value,
                topics_studied=[
                    item.strip()
                    for item in topics_text_input.split(",")
                    if item.strip()
                ],
            )
            service.save_profile(new_profile)
        except _HANDLED_ERRORS as exc:
            st.error(f"Could not save the profile: {exc}")
        else:
            _push_flash("success", "Profile saved.")
            st.rerun()


def _render_journal(service: MentorService) -> None:
    st.subheader("Journal (Diário)")
    note = st.text_area(
        "Journal note",
        key="mentor_journal_note",
        placeholder="Record the thesis, questions and lessons from this analysis...",
    )
    col_type, col_id = st.columns(2)
    with col_type:
        subject_type = st.selectbox(
            "Subject type",
            options=list(_SUBJECT_TYPES),
            index=0,
            key="mentor_journal_subject_type",
        )
    with col_id:
        subject_id = st.text_input(
            "Subject identifier",
            key="mentor_journal_subject_id",
            placeholder="e.g. B3:PETR4:sma_cross or acc-1234",
        )
    if st.button("Add to journal", key="mentor_journal_add"):
        if not note.strip() or not subject_id.strip():
            st.error("Enter the subject and the journal note before adding.")
        else:
            try:
                service.add_journal(subject_type, subject_id.strip(), note.strip())
            except _HANDLED_ERRORS as exc:
                st.error(f"Could not add to journal: {exc}")
            else:
                st.success("Journal entry added.")
    entries = service.journal()[:20]
    if entries:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Created at (UTC)": entry.created_at.isoformat(),
                        "Type": entry.subject_type,
                        "Subject": entry.subject_id,
                        "Note": entry.note,
                    }
                    for entry in entries
                ]
            ),
            hide_index=True,
        )
    else:
        st.info("No journal entries yet.")


def _packet_options() -> list[tuple[str, ReviewPacket]]:
    """Build selectable review packets from session state without network."""
    options: list[tuple[str, ReviewPacket]] = []
    seen: set[str] = set()

    def _add(label: str, packet: ReviewPacket) -> None:
        final = label
        if final in seen:
            suffix = 2
            while f"{label} [{suffix}]" in seen:
                suffix += 1
            final = f"{label} [{suffix}]"
        seen.add(final)
        options.append((final, packet))

    stored_packet = st.session_state.get("last_review_packet")
    if isinstance(stored_packet, ReviewPacket):
        _add(
            f"Saved packet — {stored_packet.subject} ({stored_packet.subject_id})",
            stored_packet,
        )

    report = st.session_state.get("last_backtest_report")
    if isinstance(report, BacktestReport):
        try:
            backtest_packet = review_backtest(report)
        except _HANDLED_ERRORS as exc:
            st.warning(
                f"Could not build the packet for the saved backtest: {exc}"
            )
        else:
            _add(f"Backtest — {report.result.strategy_name}", backtest_packet)

    case_study = st.session_state.get("last_case_study")
    if isinstance(case_study, CaseStudyResult):
        try:
            case_packet = review_case_study(case_study)
        except _HANDLED_ERRORS as exc:
            st.warning(
                f"Could not build the packet for the saved case study: {exc}"
            )
        else:
            _add(
                f"Case study — {case_study.request.instrument_id}",
                case_packet,
            )

    snapshot = st.session_state.get("last_paper_snapshot")
    if isinstance(snapshot, PaperSnapshot):
        try:
            paper_packet = review_paper_portfolio(snapshot)
        except _HANDLED_ERRORS as exc:
            st.warning(
                f"Could not build the packet for the saved paper trading "
                f"snapshot: {exc}"
            )
        else:
            _add(f"Paper trading — {snapshot.account_id}", paper_packet)
    return options


def _render_packet(packet: ReviewPacket, label: str) -> None:
    st.markdown(f"**Selected packet:** {label}")
    st.caption(
        f"Subject: {packet.subject} ({packet.subject_id}) | "
        f"Generated at (UTC): {packet.generated_at.isoformat()}"
    )
    rows = [
        {
            "Kind": _KIND_LABELS.get(observation.kind, observation.kind.value),
            "Code": observation.code,
            "Title": observation.title,
            "Detail": observation.detail,
            "Evidence": _evidence_text(observation.evidence),
        }
        for observation in packet.observations
    ]
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True)
    else:
        st.info("No pedagogical observations were generated for this packet.")
    if packet.limitations:
        st.markdown("**Limitations:**")
        st.markdown("\n".join(f"- {item}" for item in packet.limitations))
    else:
        st.caption("No limitations reported for this packet.")


def _render_flashes() -> None:
    flashes = st.session_state.pop(_FLASH_KEY, None)
    if not flashes:
        return
    items = flashes if isinstance(flashes, list) else [("success", str(flashes))]
    for level, message in items:
        if level == "error":
            st.error(message)
        elif level == "info":
            st.info(message)
        else:
            st.success(message)


def main() -> None:
    services = _get_services()
    st.title("Mentor")
    st.write(
        "Educational mentor with reviews grounded in deterministic packets from "
        "backtests (testes históricos), case studies (estudos de caso) and "
        "paper trading (simulação), plus a study journal (diário) and guided "
        "chat. The mentor explains results and never replaces the platform's "
        "calculations; no number is invented."
    )
    service, banner_level, banner = _build_mentor_service(services)
    if banner_level == "success":
        st.success(banner)
    elif banner_level == "warning":
        st.warning(banner)
    else:
        st.info(banner)
    _render_flashes()

    _render_profile(service)
    _render_journal(service)

    st.subheader("Packet under review")
    options = _packet_options()
    selected_packet: ReviewPacket | None = None
    if not options:
        st.info(
            "Run a backtest, case study or paper trading action to generate an "
            "analysis packet."
        )
    else:
        labels = [label for label, _ in options]
        if len(options) == 1:
            selected_label, selected_packet = options[0]
        else:
            stored_choice = st.session_state.get(_PACKET_CHOICE_KEY)
            if isinstance(stored_choice, str) and stored_choice not in labels:
                st.session_state.pop(_PACKET_CHOICE_KEY, None)
            selected_label = st.radio(
                "Select the packet to review",
                options=labels,
                index=0,
                key=_PACKET_CHOICE_KEY,
            )
            selected_packet = dict(options)[selected_label]
        _render_packet(selected_packet, selected_label)
        if st.button("Generate review", key="mentor_generate_review"):
            try:
                review_reply = service.review(selected_packet)
            except _HANDLED_ERRORS as exc:
                st.session_state.pop("last_mentor_reply", None)
                st.error(f"Could not generate the review: {exc}")
            else:
                st.session_state["last_mentor_reply"] = review_reply
    stored_reply = st.session_state.get("last_mentor_reply")
    if isinstance(stored_reply, MentorReply):
        st.markdown("**Latest mentor review**")
        _render_reply(stored_reply)

    st.subheader("Conversation (Conversa)")
    question = st.text_input(
        "Question for the mentor",
        key="mentor_chat_question",
        placeholder="e.g. What does this drawdown (queda máxima) mean for my plan?",
    )
    if st.button("Ask", key="mentor_chat_ask"):
        cleaned_question = question.strip()
        if not cleaned_question:
            st.error("Type a question for the mentor before asking.")
        else:
            try:
                chat_reply = service.chat(cleaned_question, selected_packet)
            except _HANDLED_ERRORS as exc:
                st.session_state.pop("last_mentor_chat", None)
                st.error(f"Could not get a reply from the mentor: {exc}")
            else:
                st.session_state["last_mentor_chat"] = chat_reply
    stored_chat = st.session_state.get("last_mentor_chat")
    if isinstance(stored_chat, MentorReply):
        st.markdown("**Latest mentor reply**")
        _render_reply(stored_chat)
    st.markdown("**Conversation history**")
    history = service.history(limit=20)
    if history:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Role": "User" if message.role == "user" else "Mentor",
                        "Message": message.content,
                    }
                    for message in history
                ]
            ),
            hide_index=True,
        )
    else:
        st.info("No conversation recorded yet.")


main()
