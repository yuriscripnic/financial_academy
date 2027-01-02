"""Smoke and interaction tests for the Mentor and Learn Streamlit pages."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import ElementList

from marketlab import config
from marketlab.backtest.costs import CostModel
from marketlab.backtest.models import BacktestResult
from marketlab.backtest.report import (
    BacktestReport,
    BenchmarkComparison,
    PerformanceMetrics,
)
from marketlab.case_study.service import CaseStudyRequest, CaseStudyResult
from marketlab.domain.execution import EquityPoint
from marketlab.domain.instruments import AssetClass, Instrument, Venue
from marketlab.domain.market_data import (
    AdjustmentPolicy,
    DataProvenance,
    DelayStatus,
    Quote,
)
from marketlab.domain.money import Money
from marketlab.mentor import llm as mentor_llm
from marketlab.mentor.diagnostics import review_backtest
from marketlab.mentor.llm import (
    AnthropicMentorLLM,
    MentorUnavailableError,
    OpenCodeGoMentorLLM,
)
from marketlab.mentor.models import MentorReply
from marketlab.paper import PaperSnapshot
from marketlab.providers.yahoo import YFinanceClient
from marketlab.storage.db import init_db, make_engine, make_session_factory
from marketlab.storage.repositories import MentorRepository

PAGES = Path(__file__).resolve().parents[2] / "src/marketlab/app/pages"
_MENTOR_PAGE = PAGES / "5_Mentor.py"
_LEARN_PAGE = PAGES / "6_Learn.py"

# Streamlit 1.69's ElementList lacks ``+``; the pinned brief test concatenates
# element lists, so provide list-like addition for test ergonomics.
if not hasattr(ElementList, "__add__"):

    def _element_list_add(
        self: ElementList[object], other: ElementList[object]
    ) -> ElementList[object]:
        return ElementList([*self, *other])

    ElementList.__add__ = _element_list_add  # type: ignore[attr-defined]


@pytest.fixture(autouse=True)
def _isolate_caches(monkeypatch: pytest.MonkeyPatch):
    """Keep each test isolated from cached settings, services and env keys."""
    st.cache_resource.clear()
    config.get_settings.cache_clear()
    monkeypatch.delenv("MARKETLAB_ANTHROPIC_API_KEY", raising=False)
    yield
    st.cache_resource.clear()
    config.get_settings.cache_clear()


def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise(*args: object, **kwargs: object) -> None:
        raise AssertionError("unexpected network call during render")

    monkeypatch.setattr(httpx.Client, "send", _raise)
    monkeypatch.setattr(YFinanceClient, "history", _raise)
    monkeypatch.setattr(YFinanceClient, "fast_info_last_price", _raise)
    monkeypatch.setattr(YFinanceClient, "search", _raise)
    monkeypatch.setattr(AnthropicMentorLLM, "complete", _raise)
    monkeypatch.setattr(OpenCodeGoMentorLLM, "complete", _raise)


def _configure_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    url = f"sqlite:///{tmp_path / 'mentor.db'}"
    monkeypatch.setenv("MARKETLAB_DATABASE_URL", url)
    config.get_settings.cache_clear()
    st.cache_resource.clear()
    return url


def _mentor_repository(url: str) -> MentorRepository:
    engine = make_engine(url)
    init_db(engine)
    return MentorRepository(make_session_factory(engine))


def _report() -> BacktestReport:
    ts = datetime(2024, 1, 2, 13, tzinfo=UTC)
    instrument = Instrument(
        id="B3:PETR4",
        symbol="PETR4",
        name="Petrobras PN",
        asset_class=AssetClass.STOCK,
        quote_currency="BRL",
        venue=Venue(code="B3", name="B3", timezone="UTC", calendar_name="24/7"),
    )
    provenance = DataProvenance(
        provider_id="fake",
        fetched_at=ts,
        requested_start=ts,
        requested_end=ts,
        actual_start=ts,
        actual_end=ts,
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )
    result = BacktestResult(
        instrument=instrument,
        strategy_name="sma_cross",
        params={"fast_period": 2},
        bars_count=2,
        initial_cash=Money(Decimal("1000"), "BRL"),
        orders=[],
        fills=[],
        trades=[],
        equity_curve=[
            EquityPoint(
                timestamp=ts,
                cash=Money(Decimal("1000"), "BRL"),
                position_quantity=Decimal("0"),
                close=Decimal("10"),
                equity=Money(Decimal("1000"), "BRL"),
            )
        ],
        provenance=[provenance],
        cost_model=CostModel(
            model_id="m1", source="src", effective_date=date(2024, 1, 1)
        ),
        cost_is_default=True,
    )
    metrics = PerformanceMetrics(
        total_return=0.10,
        cagr=None,
        volatility=None,
        sharpe=None,
        sortino=None,
        max_drawdown=0.25,
        trades=5,
        win_rate=0.7,
        profit_factor=0.8,
        total_costs=Money(Decimal("0"), "BRL"),
        realized_pnl=Money(Decimal("0"), "BRL"),
        exposure=0.5,
        turnover=0.1,
    )
    return BacktestReport(
        result=result,
        metrics=metrics,
        buy_and_hold=BenchmarkComparison(
            name="Buy and hold",
            total_return=0.05,
            final_value=Money(Decimal("1000"), "BRL"),
        ),
        benchmark=None,
        methodology_notes=[],
    )


def _case_study() -> CaseStudyResult:
    now = datetime(2024, 1, 2, 13, tzinfo=UTC)
    provenance = DataProvenance(
        provider_id="yahoo",
        fetched_at=now,
        requested_start=now,
        requested_end=now,
        actual_start=now,
        actual_end=now,
        timezone="America/Sao_Paulo",
        delay_status=DelayStatus.END_OF_DAY,
        adjustment=AdjustmentPolicy.RAW,
    )
    request = CaseStudyRequest(
        instrument_id="B3:PETR4",
        amount=Money(Decimal("1000"), "BRL"),
        start=date(2024, 1, 2),
        end=date(2024, 1, 3),
        benchmark_series_id=None,
        reporting_currency="BRL",
    )
    instrument = Instrument(
        id="B3:PETR4",
        symbol="PETR4",
        name="Petrobras PN",
        asset_class=AssetClass.STOCK,
        venue=Venue(
            code="B3", name="B3", timezone="America/Sao_Paulo", calendar_name="B3"
        ),
        quote_currency="BRL",
        providers=("yahoo",),
    )
    return CaseStudyResult(
        request=request,
        instrument=instrument,
        entry_date=date(2024, 1, 2),
        entry_price=Decimal("10"),
        exit_date=date(2024, 1, 3),
        exit_price=Decimal("10.5"),
        units=Decimal("99.5"),
        dividends=[],
        splits=[],
        cash_dividends=Money(Decimal("0"), "BRL"),
        costs=Money(Decimal("0"), "BRL"),
        final_value_native=Money(Decimal("1044.75"), "BRL"),
        final_value_reporting=Money(Decimal("1044.75"), "BRL"),
        fx_conversions=[],
        total_return=0.04475,
        annualized_return=None,
        max_drawdown=0.0,
        benchmark=None,
        methodology_notes=["nota metodológica de teste"],
        provenance=[provenance],
    )


def _paper_snapshot() -> PaperSnapshot:
    ts = datetime(2024, 1, 2, 13, tzinfo=UTC)
    quote = Quote(
        instrument_id="B3:PETR4",
        price=Decimal("12.5"),
        timestamp=ts,
        provider_id="yahoo",
        delay_status=DelayStatus.END_OF_DAY,
    )
    return PaperSnapshot(
        account_id="acc-1",
        base_currency="BRL",
        initial_cash=Money(Decimal("1000"), "BRL"),
        cash=Money(Decimal("1000"), "BRL"),
        positions=[],
        orders=[],
        trades=[],
        equity=Money(Decimal("1000"), "BRL"),
        realized_pnl=Money(Decimal("0"), "BRL"),
        unrealized_pnl=Money(Decimal("0"), "BRL"),
        quote=quote,
    )


class _FakeAnthropicLLM:
    instances: list[_FakeAnthropicLLM] = []

    def __init__(self, api_key: str = "", model: str = "") -> None:
        self.api_key = api_key
        self.model = model
        self.calls: list[tuple[str, object]] = []
        _FakeAnthropicLLM.instances.append(self)

    def complete(self, system: str, messages: object) -> str:
        self.calls.append((system, messages))
        raise AssertionError("LLM complete must not be called during page render")


class _FailingAnthropicLLM:
    def __init__(self, api_key: str = "", model: str = "") -> None:
        self.api_key = api_key
        self.model = model

    def complete(self, system: str, messages: object) -> str:
        raise MentorUnavailableError("falha simulada do provedor")


class _UngroundedAnthropicLLM:
    def __init__(self, api_key: str = "", model: str = "") -> None:
        self.api_key = api_key
        self.model = model
        self.calls: list[tuple[str, object]] = []

    def complete(self, system: str, messages: object) -> str:
        self.calls.append((system, messages))
        return "Fatos: o retorno foi de 99.9%. Interpretações: cuidado com o risco."


class _FakeOpenCodeLLM:
    instances: list[_FakeOpenCodeLLM] = []

    def __init__(
        self,
        api_key: str = "",
        model: str = "deepseek-v4.1-flash",
        *,
        base_url: str | None = None,
        session_id: str | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.session_id = session_id
        self.calls: list[tuple[str, object]] = []
        _FakeOpenCodeLLM.instances.append(self)

    def complete(self, system: str, messages: object) -> str:
        self.calls.append((system, messages))
        raise AssertionError("LLM complete must not be called during page render")


# Brief test (verbatim)
def test_learn_page_renders_articles():
    at = AppTest.from_file(str(PAGES / "6_Learn.py"), default_timeout=15).run()
    assert not at.exception
    assert at.title or at.markdown


# Brief test (verbatim)
def test_mentor_page_renders_without_llm_key(tmp_path, monkeypatch):
    from marketlab import config
    monkeypatch.setenv("MARKETLAB_DATABASE_URL", f"sqlite:///{tmp_path / 'm.db'}")
    monkeypatch.delenv("MARKETLAB_ANTHROPIC_API_KEY", raising=False)
    config.get_settings.cache_clear()
    at = AppTest.from_file(str(PAGES / "5_Mentor.py"), default_timeout=15).run()
    assert not at.exception
    assert any("disabled" in m.value.lower() or "determin" in m.value.lower() for m in at.markdown + at.info + at.warning)
    config.get_settings.cache_clear()


def test_learn_page_lists_articles_filters_and_renders_selected(monkeypatch):
    _no_network(monkeypatch)
    at = AppTest.from_file(str(_LEARN_PAGE), default_timeout=15).run()
    assert not at.exception
    assert "Learn (Aprender)" in [title.value for title in at.title]
    category = next(w for w in at.selectbox if w.key == "learn_category")
    assert category.options[0] == "All (Todos)"
    assert category.value == "All"
    for expected in (
        "Financial products (Produtos financeiros)",
        "Technical analysis (Análise técnica)",
        "Trading strategies (Estratégias de negociação)",
    ):
        assert expected in category.options
    article_select = next(w for w in at.selectbox if w.key == "learn_article")
    assert article_select.options[0] == "Select an article"
    joined_options = " | ".join(article_select.options)
    assert "Simple Moving Average — SMA (Média Móvel Simples)" in joined_options
    assert "Common Backtest Mistakes (Erros Comuns em Backtests)" in joined_options
    # no article selected yet: list categories and all article titles
    frame = at.dataframe[0].value
    assert list(frame.columns) == ["Title", "Category", "Slug"]
    listed_titles = set(frame["Title"])
    assert (
        "Moving Average Crossover with ATR Stop (Cruzamento de Médias com Stop ATR)"
        in listed_titles
    )
    assert "Common Backtest Mistakes (Erros Comuns em Backtests)" in listed_titles
    markdown_text = " ".join(markdown.value for markdown in at.markdown)
    assert "Select an article" in markdown_text or any(
        "Select an article" in caption.value for caption in at.caption
    )
    metric_labels = [metric.label for metric in at.metric]
    assert "Financial products (Produtos financeiros)" in metric_labels
    assert "Technical analysis (Análise técnica)" in metric_labels
    assert "Trading strategies (Estratégias de negociação)" in metric_labels

    # filter by category narrows the article list (value stays machine-readable)
    at = category.set_value("technical-analysis").run()
    assert not at.exception
    article_select = next(w for w in at.selectbox if w.key == "learn_article")
    joined = " | ".join(article_select.options)
    assert "Simple Moving Average — SMA (Média Móvel Simples)" in joined
    assert "Relative Strength Index — RSI (Índice de Força Relativa)" in joined
    assert "Common Backtest Mistakes" not in joined

    # select an article renders title, metadata, all sections, LaTeX and chart
    sma_option = next(
        o for o in article_select.options if "Simple Moving Average" in o
    )
    at = article_select.set_value(sma_option).run()
    assert not at.exception
    markdown_text = " ".join(markdown.value for markdown in at.markdown)
    for section in ("Explanation", "Example", "Common mistakes", "Exercises", "Sources"):
        assert section in markdown_text
    latex_values = [latex.value for latex in at.latex]
    assert latex_values
    assert any("SMA" in value for value in latex_values)
    assert len(at.get("plotly_chart")) == 1
    assert any(
        caption.value
        == "Illustrative example data (dados ilustrativos) — not real market data."
        for caption in at.caption
    )
    assert any("technical-analysis" in caption.value for caption in at.caption)
    assert any(
        "not investment advice (não é recomendação de investimento)"
        in caption.value
        for caption in at.caption
    )


def test_mentor_page_with_key_and_missing_anthropic_shows_disabled_banner(
    tmp_path, monkeypatch
):
    _no_network(monkeypatch)
    _configure_db(tmp_path, monkeypatch)
    monkeypatch.setenv("MARKETLAB_ANTHROPIC_API_KEY", "sk-test-secret")
    monkeypatch.setitem(sys.modules, "anthropic", None)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15).run()
    assert not at.exception
    banners = [m.value for m in [*at.markdown, *at.info, *at.warning]]
    assert any(
        "disabled" in banner.lower() and "anthropic" in banner.lower()
        for banner in banners
    )
    assert any("determin" in banner.lower() for banner in banners)
    rendered = " ".join(
        banners
        + [e.value for e in [*at.error, *at.success, *at.caption]]
    )
    assert "sk-test-secret" not in rendered


def test_mentor_page_active_llm_banner_without_calling_llm_on_render(
    tmp_path, monkeypatch
):
    _no_network(monkeypatch)
    _configure_db(tmp_path, monkeypatch)
    monkeypatch.setenv("MARKETLAB_ANTHROPIC_API_KEY", "sk-test-secret")
    _FakeAnthropicLLM.instances.clear()
    monkeypatch.setattr(mentor_llm, "AnthropicMentorLLM", _FakeAnthropicLLM)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15).run()
    assert not at.exception
    banners = [
        m.value for m in [*at.markdown, *at.info, *at.warning, *at.success]
    ]
    assert any(
        "LLM active" in banner
        and "Anthropic" in banner
        and "claude-sonnet-5-6" in banner
        for banner in banners
    )
    assert _FakeAnthropicLLM.instances
    instance = _FakeAnthropicLLM.instances[0]
    assert instance.api_key == "sk-test-secret"
    assert instance.model == "claude-sonnet-5-6"
    assert instance.calls == []
    assert all("sk-test-secret" not in banner for banner in banners)


def test_mentor_page_prefers_opencode_go_with_default_model(
    tmp_path, monkeypatch
):
    _no_network(monkeypatch)
    _configure_db(tmp_path, monkeypatch)
    monkeypatch.setenv("OPENCODE_API_KEY", "oc-test-secret")
    monkeypatch.setenv("MARKETLAB_ANTHROPIC_API_KEY", "sk-should-not-be-used")
    _FakeOpenCodeLLM.instances.clear()
    monkeypatch.setattr(mentor_llm, "OpenCodeGoMentorLLM", _FakeOpenCodeLLM)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15).run()
    assert not at.exception
    banners = [
        m.value for m in [*at.markdown, *at.info, *at.warning, *at.success]
    ]
    assert any(
        "LLM active" in banner
        and "OpenCode Go" in banner
        and "deepseek-v4.1-flash" in banner
        for banner in banners
    )
    assert _FakeOpenCodeLLM.instances
    instance = _FakeOpenCodeLLM.instances[0]
    assert instance.api_key == "oc-test-secret"
    assert instance.model == "deepseek-v4.1-flash"
    assert instance.calls == []
    rendered = " ".join(
        banners + [e.value for e in [*at.error, *at.success, *at.caption]]
    )
    assert "oc-test-secret" not in rendered
    assert "sk-should-not-be-used" not in rendered


def test_mentor_page_without_subject_shows_guidance_and_no_review_button(
    tmp_path, monkeypatch
):
    _no_network(monkeypatch)
    _configure_db(tmp_path, monkeypatch)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15).run()
    assert not at.exception
    texts = [info.value for info in at.info] + [m.value for m in at.markdown]
    assert any(
        "Run a backtest, case study or paper trading action" in text
        for text in texts
    )
    assert not any(button.label == "Generate review" for button in at.button)


def test_mentor_page_prefilled_backtest_shows_packet_without_llm_call(
    tmp_path, monkeypatch
):
    _no_network(monkeypatch)
    _configure_db(tmp_path, monkeypatch)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15)
    at.session_state["last_backtest_report"] = _report()
    at.run()
    assert not at.exception
    text = " ".join(markdown.value for markdown in at.markdown)
    assert "Backtest — sma_cross" in text
    observation_frames = [
        frame.value for frame in at.dataframe if "Code" in frame.value.columns
    ]
    assert len(observation_frames) == 1
    frame = observation_frames[0]
    assert list(frame.columns) == ["Kind", "Code", "Title", "Detail", "Evidence"]
    assert set(frame["Kind"]) <= {
        "Strength (Força)",
        "Risk (Risco)",
        "Question (Pergunta)",
        "Exercise (Exercício)",
    }
    assert "small_sample" in set(frame["Code"])
    assert "high_drawdown" in set(frame["Code"])
    assert "Past performance does not guarantee future results." in text
    assert any(button.label == "Generate review" for button in at.button)


def test_mentor_page_multiple_packets_offer_radio_selection(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    _configure_db(tmp_path, monkeypatch)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15)
    at.session_state["last_review_packet"] = review_backtest(_report())
    at.session_state["last_backtest_report"] = _report()
    at.session_state["last_case_study"] = _case_study()
    at.session_state["last_paper_snapshot"] = _paper_snapshot()
    at.run()
    assert not at.exception
    radio = next(widget for widget in at.radio if widget.key == "mentor_packet_choice")
    joined = " | ".join(radio.options)
    assert "Saved packet — backtest (B3:PETR4:sma_cross)" in joined
    assert "Backtest — sma_cross" in joined
    assert "Case study — B3:PETR4" in joined
    assert "Paper trading — acc-1" in joined
    assert len(radio.options) == 4

    paper_label = next(o for o in radio.options if o.startswith("Paper trading"))
    at = radio.set_value(paper_label).run()
    assert not at.exception
    text = " ".join(markdown.value for markdown in at.markdown)
    assert "Paper trading — acc-1" in text
    observation_frames = [
        frame.value for frame in at.dataframe if "Code" in frame.value.columns
    ]
    assert len(observation_frames) == 1
    assert "small_sample" in set(observation_frames[0]["Code"])


def test_mentor_page_deterministic_review_button_persists_reply(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    url = _configure_db(tmp_path, monkeypatch)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15)
    at.session_state["last_backtest_report"] = _report()
    at.run()
    button = next(b for b in at.button if b.label == "Generate review")
    at = button.click().run()
    assert not at.exception
    reply = at.session_state["last_mentor_reply"]
    assert isinstance(reply, MentorReply)
    assert reply.used_llm is False
    text = " ".join(m.value for m in at.markdown)
    assert "Deterministic review" in text
    assert "Deterministic review:" in text
    assert "not investment advice (não é recomendação de investimento)" in text
    assert not at.error
    # review persisted with provenance flags
    reviews = _mentor_repository(url).list_reviews()
    assert reviews and reviews[0].id == reply.review_id
    assert reviews[0].used_llm is False
    # stored reply persists across reruns
    at = at.run()
    assert not at.exception
    assert at.session_state["last_mentor_reply"] == reply
    assert any("Deterministic review" in m.value for m in at.markdown)


def test_mentor_page_review_llm_failure_shows_error(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    _configure_db(tmp_path, monkeypatch)
    monkeypatch.setenv("MARKETLAB_ANTHROPIC_API_KEY", "sk-test-secret")
    monkeypatch.setattr(mentor_llm, "AnthropicMentorLLM", _FailingAnthropicLLM)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15)
    at.session_state["last_backtest_report"] = _report()
    at.session_state["last_mentor_reply"] = MentorReply(
        text="resposta antiga", used_llm=False, review_id="old"
    )
    at.run()
    assert not at.exception
    assert any("resposta antiga" in m.value for m in at.markdown)
    button = next(b for b in at.button if b.label == "Generate review")
    at = button.click().run()
    assert not at.exception
    assert len(at.error) >= 1
    assert any("Could not generate the review" in error.value for error in at.error)
    assert "last_mentor_reply" not in at.session_state
    assert not any("resposta antiga" in m.value for m in at.markdown)


def test_mentor_page_llm_review_renders_badge_and_grounding_warnings(
    tmp_path, monkeypatch
):
    _no_network(monkeypatch)
    url = _configure_db(tmp_path, monkeypatch)
    monkeypatch.setenv("MARKETLAB_ANTHROPIC_API_KEY", "sk-test-secret")
    monkeypatch.setattr(mentor_llm, "AnthropicMentorLLM", _UngroundedAnthropicLLM)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15)
    at.session_state["last_backtest_report"] = _report()
    at.run()
    assert not at.exception
    button = next(b for b in at.button if b.label == "Generate review")
    at = button.click().run()
    assert not at.exception
    reply = at.session_state["last_mentor_reply"]
    assert isinstance(reply, MentorReply)
    assert reply.used_llm is True
    assert reply.warnings
    assert any("99.9" in warning for warning in reply.warnings)
    text = " ".join(m.value for m in at.markdown)
    assert "LLM response" in text
    assert "Deterministic review" not in text
    assert any(
        "Numbers not found in context" in warning.value
        for warning in at.warning
    )
    assert any(
        "not investment advice (não é recomendação de investimento)" in m.value
        for m in at.markdown
    )
    assert not at.error
    reviews = _mentor_repository(url).list_reviews()
    assert reviews and reviews[0].id == reply.review_id
    assert reviews[0].used_llm is True
    assert any("99.9" in warning for warning in reviews[0].warnings)


def test_mentor_page_saves_profile_and_shows_current(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    url = _configure_db(tmp_path, monkeypatch)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15).run()
    assert not at.exception
    experience = next(
        w for w in at.selectbox if w.key == "mentor_profile_experience"
    )
    risk = next(w for w in at.selectbox if w.key == "mentor_profile_risk")
    goals = next(w for w in at.text_area if w.key == "mentor_profile_goals")
    topics = next(w for w in at.text_input if w.key == "mentor_profile_topics")
    experience.set_value(
        next(option for option in experience.options if "intermediate" in option.lower())
    )
    risk.set_value(
        next(option for option in risk.options if "high" in option.lower())
    )
    goals.set_value("Aprender risco\nMontar diário\n\n")
    topics.set_value("SMA, RSI , , ")
    save = next(b for b in at.button if b.label == "Save profile")
    at = save.click().run()
    assert not at.exception
    saved = _mentor_repository(url).get_profile()
    assert saved.experience_level == "intermediate"
    assert saved.self_declared_risk_tolerance == "high"
    assert saved.goals == ["Aprender risco", "Montar diário"]
    assert saved.topics_studied == ["SMA", "RSI"]
    assert any("Profile saved" in success.value for success in at.success)
    text = " ".join(m.value for m in at.markdown)
    assert "Aprender risco" in text


def test_mentor_page_adds_journal_entry_and_lists_recent(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    url = _configure_db(tmp_path, monkeypatch)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15).run()
    assert not at.exception
    note = next(w for w in at.text_area if w.key == "mentor_journal_note")
    subject_type = next(
        w for w in at.selectbox if w.key == "mentor_journal_subject_type"
    )
    subject_id = next(w for w in at.text_input if w.key == "mentor_journal_subject_id")
    note.set_value("Minha tese inicial")
    subject_type.set_value("backtest")
    subject_id.set_value("B3:PETR4:sma_cross")
    add = next(b for b in at.button if b.label == "Add to journal")
    at = add.click().run()
    assert not at.exception
    entries = _mentor_repository(url).list_journal()
    assert len(entries) == 1
    assert entries[0].note == "Minha tese inicial"
    assert entries[0].subject_type == "backtest"
    assert entries[0].subject_id == "B3:PETR4:sma_cross"
    assert any("journal entry added" in success.value.lower() for success in at.success)
    journal_frames = [f.value for f in at.dataframe if "Note" in f.value.columns]
    assert len(journal_frames) == 1
    assert "Minha tese inicial" in list(journal_frames[0]["Note"])


def test_mentor_page_journal_rejects_empty_note(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    url = _configure_db(tmp_path, monkeypatch)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15).run()
    add = next(b for b in at.button if b.label == "Add to journal")
    at = add.click().run()
    assert not at.exception
    assert len(at.error) >= 1
    assert any("journal" in error.value.lower() for error in at.error)
    assert _mentor_repository(url).list_journal() == []


def test_mentor_page_chat_deterministic_and_history(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    _configure_db(tmp_path, monkeypatch)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15)
    at.session_state["last_backtest_report"] = _report()
    at.run()
    assert not at.exception
    question = next(w for w in at.text_input if w.key == "mentor_chat_question")
    question.set_value("O que é drawdown?")
    ask = next(b for b in at.button if b.label == "Ask")
    at = ask.click().run()
    assert not at.exception
    reply = at.session_state["last_mentor_chat"]
    assert isinstance(reply, MentorReply)
    assert reply.used_llm is False
    text = " ".join(m.value for m in at.markdown)
    assert "Deterministic mentor reply" in text
    assert "not investment advice (não é recomendação de investimento)" in text
    history_frames = [f.value for f in at.dataframe if "Role" in f.value.columns]
    assert len(history_frames) == 1
    history = history_frames[0]
    assert history.iloc[0]["Role"] == "User"
    assert "O que é drawdown?" in " ".join(history["Message"])
    assert any(role == "Mentor" for role in history["Role"])


def test_mentor_page_chat_rejects_empty_question(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    url = _configure_db(tmp_path, monkeypatch)
    at = AppTest.from_file(str(_MENTOR_PAGE), default_timeout=15).run()
    ask = next(b for b in at.button if b.label == "Ask")
    at = ask.click().run()
    assert not at.exception
    assert len(at.error) >= 1
    assert any("question" in error.value.lower() for error in at.error)
    assert "last_mentor_chat" not in at.session_state
    # no chat messages persisted
    assert _mentor_repository(url).list_chat() == []
