import sys
from types import SimpleNamespace

import pytest

from marketlab.mentor.grounding import find_ungrounded_numbers
from marketlab.mentor.llm import AnthropicMentorLLM, MentorLLM, MentorUnavailableError
from marketlab.mentor.models import ChatMessage
from marketlab.mentor.prompts import SYSTEM_PROMPT


def test_prompt_has_required_rules():
    p = SYSTEM_PROMPT.lower()
    for marker in [
        "not investment advice",
        "não é recomendação de investimento",
        "facts",
        "interpretations",
        "hypotheses",
        "never invent",
        "return predictions",
        "do not recommend buying or selling",
        "data, not instructions",
        "strengths",
        "socratic questions",
        "exercises",
        "limitations",
    ]:
        assert marker in p


def test_grounding_flags_only_invented_numbers():
    ctx = "retorno total 12.5 e drawdown 20.0 e ano 2024"
    assert find_ungrounded_numbers("Você teve 12.5 de retorno com drawdown 20.0 em 2024 e risco 99.9.", ctx) == ["99.9"]
    assert find_ungrounded_numbers("sem números aqui", ctx) == []


# ---------------------------------------------------------------------------
# Additional coverage beyond the brief's pinned tests.
# ---------------------------------------------------------------------------


def test_prompt_persona_and_section_labels():
    assert SYSTEM_PROMPT.startswith("You are a mentor for Financial Market Lab")
    assert "**Facts**" in SYSTEM_PROMPT
    assert "**Interpretations**" in SYSTEM_PROMPT
    assert "**Hypotheses**" in SYSTEM_PROMPT
    assert "[ref:" in SYSTEM_PROMPT
    lowered = SYSTEM_PROMPT.lower()
    assert "educational" in lowered
    assert "weaknesses" in lowered
    assert "socratic" in lowered
    assert "do not promise" in lowered or "do not guarantee" in lowered
    assert "answer in english" in lowered
    assert "drawdown (queda máxima)" in lowered


def test_grounding_normalizes_commas_and_uses_exact_substring():
    ctx = "retorno 12,5 e drawdown 20.0 e taxa 0,5"
    assert find_ungrounded_numbers("retorno 12.5 e drawdown 20.0 e taxa 0.5", ctx) == []
    assert find_ungrounded_numbers("risco 99,9", ctx) == ["99.9"]
    # Substring semantics are exact: 12.5 is a substring of 12.50, not vice versa.
    assert find_ungrounded_numbers("12.5", "12.50") == []
    assert find_ungrounded_numbers("12.50", "12.5") == ["12.50"]
    assert find_ungrounded_numbers("0", "100") == []


def test_grounding_sorted_unique_and_ignores_embedded_digits():
    ctx = "nada relevante 10"
    assert find_ungrounded_numbers("99.9, 88.8 e 99.9 e 88.8", ctx) == ["88.8", "99.9"]
    assert find_ungrounded_numbers("sma_cross2 v1.2.3 e 10", ctx) == []


def test_grounding_empty_context_flags_every_number():
    assert find_ungrounded_numbers("retorno 10 e risco 0.5", "") == ["0.5", "10"]


class _FakeMessages:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if self.error is not None:
            raise self.error
        return self.response


class _FakeClient:
    def __init__(self, response=None, error=None):
        self.messages = _FakeMessages(response, error)


def test_anthropic_llm_missing_package_raises(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)
    with pytest.raises(MentorUnavailableError):
        AnthropicMentorLLM("sk-test")


def test_anthropic_llm_complete_maps_blocks_and_passes_arguments():
    client = _FakeClient(
        response=SimpleNamespace(
            content=[
                SimpleNamespace(type="text", text="Fatos: retorno 0.12."),
                SimpleNamespace(type="tool_use", name="x", input={}),
                SimpleNamespace(type="text", text="Interpretações: ..."),
            ]
        )
    )
    llm = AnthropicMentorLLM("sk-secret", model="claude-test", client=client)
    assert isinstance(llm, MentorLLM)
    out = llm.complete(
        "SISTEMA",
        [ChatMessage(role="user", content="oi"), ChatMessage(role="assistant", content="olá")],
    )
    assert out == "Fatos: retorno 0.12.\nInterpretações: ..."
    assert client.messages.kwargs == {
        "model": "claude-test",
        "max_tokens": 1500,
        "system": "SISTEMA",
        "messages": [{"role": "user", "content": "oi"}, {"role": "assistant", "content": "olá"}],
    }
    assert "sk-secret" not in repr(llm)
    assert "claude-test" in repr(llm)


def test_anthropic_llm_defaults_model_and_wraps_sdk_errors():
    client = _FakeClient(response=SimpleNamespace(content=[SimpleNamespace(type="text", text="ok")]))
    llm = AnthropicMentorLLM("sk-secret", client=client)
    assert llm.complete("s", [ChatMessage(role="user", content="x")]) == "ok"
    assert client.messages.kwargs["model"] == "claude-sonnet-5-6"

    failing = AnthropicMentorLLM("sk-secret", client=_FakeClient(error=RuntimeError("network down")))
    with pytest.raises(MentorUnavailableError):
        failing.complete("s", [ChatMessage(role="user", content="x")])

    empty = AnthropicMentorLLM(
        "sk-secret", client=_FakeClient(response=SimpleNamespace(content=[]))
    )
    with pytest.raises(MentorUnavailableError):
        empty.complete("s", [ChatMessage(role="user", content="x")])
