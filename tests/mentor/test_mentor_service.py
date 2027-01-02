# ruff: noqa: UP017, E702  # brief tests kept verbatim
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from marketlab.education.content import EducationArticle
from marketlab.mentor.context import build_context
from marketlab.mentor.grounding import find_ungrounded_numbers
from marketlab.mentor.models import (
    ChatMessage,
    JournalEntry,
    LearningProfile,
    MentorObservation,
    MentorReply,
    ObservationKind,
    ReviewPacket,
)
from marketlab.mentor.service import MentorService, deterministic_review_text
from marketlab.storage.db import init_db, make_engine, make_session_factory
from marketlab.storage.repositories import MentorRepository, MentorReviewRecord


class FakeLLM:
    def __init__(self, reply): self.reply = reply; self.calls = []
    def complete(self, system, messages):
        self.calls.append((system, messages)); return self.reply


def _repo(tmp_path: Path):
    e = make_engine(f"sqlite:///{tmp_path / 'm.db'}"); init_db(e)
    return MentorRepository(make_session_factory(e))


def _packet():
    return ReviewPacket(subject="backtest", subject_id="sma_cross", generated_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
        facts={"total_return": 0.12, "trades": 4},
        observations=[MentorObservation(kind=ObservationKind.RISK, code="small_sample", title="Amostra pequena",
                      detail="Poucos trades para concluir.", evidence={"trades": 4}, source_refs=["backtest_result"])],
        limitations=["Resultados passados não garantem resultados futuros."])


def test_review_llm_grounding_and_persistence(tmp_path):
    fake = FakeLLM("Fatos: retorno total 0.12, 4 trades. Interpretações: ... Hipóteses: ...")
    svc = MentorService(_repo(tmp_path), llm=fake)
    reply = svc.review(_packet())
    assert reply.used_llm and reply.warnings == []
    assert (
        fake.calls[0][0].startswith("You are a mentor for Financial Market Lab")
        and "Amostra pequena" in fake.calls[0][1][0].content
    )
    assert svc.recent_reviews()[0].id == reply.review_id
    bad = MentorService(_repo(tmp_path), llm=FakeLLM("Retorno 0.12 e risco 77.7")).review(_packet())
    assert bad.warnings == ["Numbers not found in context: 77.7"]


def test_deterministic_review_without_llm_and_chat_persistence(tmp_path):
    svc = MentorService(_repo(tmp_path), llm=None)
    reply = svc.review(_packet())
    assert reply.used_llm is False and "Amostra pequena" in reply.text and "not investment advice" in reply.text.lower() and "não é recomendação de investimento" in reply.text.lower()
    chat = svc.chat("O que é drawdown?", packet=_packet())
    assert chat.used_llm is False and "LLM" in chat.text and "not configured" in chat.text.lower()
    fake = FakeLLM("Fatos: drawdown é a queda do topo. Interpretações: ...")
    svc2 = MentorService(_repo(tmp_path), llm=fake)
    svc2.save_profile(LearningProfile(experience_level="beginner", goals=["investir com método"]))
    svc2.add_journal("strategy", "sma_cross", "minha tese")
    r2 = svc2.chat("Explique o pacote")
    assert r2.used_llm and "minha tese" in fake.calls[-1][1][-1].content
    assert svc2.profile().goals == ["investir com método"] and svc2.history()[-1].role == "assistant"


# ---------------------------------------------------------------------------
# Additional coverage beyond the brief's pinned tests.
# ---------------------------------------------------------------------------


class _FakeEducation:
    def __init__(self, articles):
        self._articles = articles

    def articles(self):
        return list(self._articles)


def _packet_all_kinds():
    return ReviewPacket(
        subject="backtest",
        subject_id="sma_cross",
        generated_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
        facts={"total_return": 0.12, "trades": 4},
        observations=[
            MentorObservation(
                kind=ObservationKind.STRENGTH,
                code="beats",
                title="Superou referência",
                detail="Retorno acima do benchmark.",
                evidence={"strategy_return": 0.12},
                source_refs=["backtest_result"],
            ),
            MentorObservation(
                kind=ObservationKind.RISK,
                code="small_sample",
                title="Amostra pequena",
                detail="Poucos trades para concluir.",
                evidence={"trades": 4},
                source_refs=["backtest_result"],
            ),
            MentorObservation(
                kind=ObservationKind.QUESTION,
                code="risk_check",
                title="O risco se justifica?",
                detail="Pergunte-se se o risco assumido compensa.",
                source_refs=["backtest_result"],
            ),
            MentorObservation(
                kind=ObservationKind.EXERCISE,
                code="journal_prompt",
                title="Diário de decisão",
                detail="Escreva a tese da estratégia.",
                source_refs=["backtest_result"],
            ),
        ],
        limitations=["Resultados passados não garantem resultados futuros."],
    )


def test_deterministic_text_groups_kinds_and_uses_only_packet_numbers():
    pkt = _packet_all_kinds()
    text = deterministic_review_text(pkt)
    assert "Facts" in text
    assert "total_return: 0.12" in text and "trades: 4" in text
    for label in ["Strength", "Risk", "Question", "Exercise"]:
        assert label in text
    assert text.index("Strength") < text.index("Risk") < text.index("Question") < text.index("Exercise")
    assert "Amostra pequena" in text and "Poucos trades para concluir." in text
    assert "Superou referência" in text and "Retorno acima do benchmark." in text
    assert "Diário de decisão" in text
    assert "evidence" in text.lower()
    assert "Resultados passados não garantem resultados futuros." in text
    assert "not investment advice" in text.lower()
    assert "não é recomendação de investimento" in text.lower()
    assert "LLM" in text and "deterministic" in text.lower()
    assert find_ungrounded_numbers(text, "total_return=0.12 trades=4 strategy_return=0.12") == []
    data = json.loads(pkt.model_dump_json())
    assert data["subject"] == "backtest"


def test_build_context_sections_limits_truncation_and_no_packet():
    profile = LearningProfile(
        experience_level="intermediate",
        goals=["entender risco"],
        self_declared_risk_tolerance="low",
        topics_studied=["drawdown"],
    )
    journal = [
        JournalEntry(
            id=f"j{i}",
            created_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
            subject_type="strategy",
            subject_id="sma_cross",
            note=f"nota-{i}",
        )
        for i in range(12)
    ]
    reviews = [
        MentorReviewRecord(
            id=f"r{i}",
            created_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
            subject="backtest",
            subject_id=f"rev-{i}",
            response_text=f"revisao-{i} " + "z" * 600,
            used_llm=True,
            warnings=[],
        )
        for i in range(7)
    ]
    long_explanation = "EXPL" + "a" * 1300 + "TAIL"
    article = EducationArticle(
        slug="drawdown",
        title="Drawdown",
        category="technical-analysis",
        path=Path("drawdown.md"),
        body="",
        sections={"Explicação": long_explanation, "Exemplo": "x"},
    )
    empty_article = EducationArticle(
        slug="sem-explicacao",
        title="Sem Explicação",
        category="technical-analysis",
        path=Path("sem.md"),
        body="",
        sections={},
    )
    ctx = build_context(
        _packet(),
        profile,
        [article, empty_article],
        reviews,
        journal,
        question="O que é drawdown?",
    )
    for heading in [
        "PACKET",
        "PROFILE",
        "JOURNAL",
        "PREVIOUS REVIEWS",
        "LEARNING MATERIAL",
        "QUESTION",
    ]:
        assert heading in ctx
    assert "subject=backtest" in ctx and "subject_id=sma_cross" in ctx
    assert "total_return=0.12" in ctx and "trades=4" in ctx
    assert "[RISK] small_sample: Amostra pequena — Poucos trades para concluir." in ctx
    assert "evidence: trades=4" in ctx and "refs: backtest_result" in ctx
    assert "Resultados passados não garantem resultados futuros." in ctx
    assert "intermediate" in ctx and "low" in ctx
    assert "entender risco" in ctx and "drawdown" in ctx
    for i in range(10):
        assert f"nota-{i}" in ctx
    assert "nota-10" not in ctx and "nota-11" not in ctx
    for i in range(5):
        assert f"revisao-{i}" in ctx
    assert "revisao-5" not in ctx and "revisao-6" not in ctx
    assert "z" * 491 not in ctx
    assert "EXPL" in ctx and "TAIL" not in ctx
    assert "a" * 1197 not in ctx
    assert "Drawdown" in ctx and "slug=drawdown" in ctx
    assert "Sem Explicação" in ctx and "slug=sem-explicacao" in ctx
    assert "O que é drawdown?" in ctx

    no_packet = build_context(None, profile)
    assert "no packet provided" in no_packet.lower()
    for heading in ["PACKET", "PROFILE", "JOURNAL", "PREVIOUS REVIEWS", "LEARNING MATERIAL", "QUESTION"]:
        assert heading in no_packet


def test_review_includes_education_and_persists_warnings(tmp_path):
    article = EducationArticle(
        slug="drawdown",
        title="Drawdown",
        category="technical-analysis",
        path=Path("d.md"),
        body="",
        sections={"Explicação": "Queda do topo."},
    )
    fake = FakeLLM("Fatos: risco 88.8")
    svc = MentorService(_repo(tmp_path), llm=fake, education=_FakeEducation([article]))
    reply = svc.review(_packet())
    assert reply.used_llm is True
    assert reply.warnings == ["Numbers not found in context: 88.8"]
    assert "Drawdown" in fake.calls[0][1][0].content
    assert "Review the analysis packet" in fake.calls[0][1][0].content
    record = svc.recent_reviews()[0]
    assert record.id == reply.review_id
    assert record.used_llm is True
    assert record.warnings == reply.warnings
    assert record.subject == "backtest"

    det = MentorService(_repo(tmp_path), llm=None).review(_packet())
    det_record = MentorService(_repo(tmp_path), llm=None).recent_reviews()[0]
    assert det_record.id == det.review_id
    assert det_record.used_llm is False
    assert det_record.warnings == []


def test_chat_persists_chat_reviews_and_history_order(tmp_path):
    svc = MentorService(_repo(tmp_path), llm=None)
    c1 = svc.chat("O que é drawdown?", packet=_packet())
    assert c1.used_llm is False and "LLM" in c1.text and "not configured" in c1.text.lower()
    review = svc.recent_reviews()[0]
    assert review.id == c1.review_id and review.subject == "chat"
    assert svc.history() == [
        ChatMessage(role="user", content="O que é drawdown?"),
        ChatMessage(role="assistant", content=c1.text),
    ]

    fake = FakeLLM("Fatos: drawdown é a queda do topo.")
    svc2 = MentorService(_repo(tmp_path), llm=fake)
    c2 = svc2.chat("E o risco?")
    assert c2.used_llm is True
    hist = svc2.history()
    assert [m.role for m in hist] == ["user", "assistant", "user", "assistant"]
    assert hist[2].content == "E o risco?"
    assert hist[3].content == c2.text
    assert svc2.recent_reviews()[0].subject == "chat"
    assert fake.calls[0][1][-1].role == "user"
    assert "E o risco?" in fake.calls[0][1][-1].content
    assert fake.calls[0][1][0].role == "user"
    assert svc2.history(limit=2) == hist[-2:]


def test_chat_grounding_includes_question_and_persists_warnings(tmp_path):
    fake = FakeLLM("Fatos: em 2031 e risco 77.7")
    svc = MentorService(_repo(tmp_path), llm=fake)
    reply = svc.chat("Qual o ano 2031?", packet=None)
    assert reply.warnings and "77.7" in reply.warnings[0]
    assert "2031" not in reply.warnings[0]
    assert svc.recent_reviews()[0].warnings == reply.warnings

    svc2 = MentorService(_repo(tmp_path), llm=FakeLLM("Fatos: ano 2031."))
    r2 = svc2.chat("Qual o ano 2031?")
    assert r2.used_llm is True and r2.warnings == []


def test_deterministic_chat_without_packet(tmp_path):
    svc = MentorService(_repo(tmp_path))
    reply = svc.chat("O que é RSI?")
    assert reply.used_llm is False and "LLM" in reply.text and "not configured" in reply.text.lower()
    assert "not investment advice" in reply.text.lower()
    assert "não é recomendação de investimento" in reply.text.lower()
    assert svc.recent_reviews()[0].subject == "chat"
    assert len(svc.history()) == 2


def test_profile_journal_and_recent_reviews_delegate(tmp_path):
    svc = MentorService(_repo(tmp_path))
    assert svc.profile() == LearningProfile()
    svc.save_profile(
        LearningProfile(experience_level="advanced", goals=["a"], topics_studied=["b"])
    )
    assert svc.profile().goals == ["a"]
    entry = svc.add_journal("strategy", "sma_cross", "nota")
    assert entry.note == "nota"
    assert [j.id for j in svc.journal()] == [entry.id]
    assert svc.recent_reviews() == []


def test_models_chat_message_and_reply_are_frozen_extra_forbid():
    msg = ChatMessage(role="user", content="oi")
    with pytest.raises(ValidationError):
        msg.content = "x"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        ChatMessage(role="system", content="x")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ChatMessage(role="user", content="oi", extra="x")  # type: ignore[call-arg]
    reply = MentorReply(text="t", used_llm=False, review_id="r")
    assert reply.warnings == []
    with pytest.raises(ValidationError):
        reply.text = "x"  # type: ignore[misc]
    assert json.loads(reply.model_dump_json())["warnings"] == []


def test_review_packet_chat_subject_allows_blank_subject_id():
    pkt = ReviewPacket(
        subject="chat",
        subject_id="",
        generated_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
        facts={"question": "oi"},
        observations=[],
        limitations=[],
    )
    assert pkt.subject == "chat"
    with pytest.raises(ValidationError):
        ReviewPacket(
            subject="backtest",
            subject_id="  ",
            generated_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
            facts={},
            observations=[],
            limitations=[],
        )

