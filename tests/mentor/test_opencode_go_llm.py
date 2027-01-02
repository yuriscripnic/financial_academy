"""Offline tests for the OpenCode Go (OpenAI-compatible) mentor adapter."""

from __future__ import annotations

import json

import httpx
import pytest

from marketlab.mentor.llm import (
    MentorLLM,
    MentorUnavailableError,
    OpenCodeGoMentorLLM,
)
from marketlab.mentor.models import ChatMessage


def _client(handler: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_complete_posts_openai_compatible_payload_with_session_header() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "Fatos: resposta.",
                            "reasoning_content": "rascunho interno",
                        }
                    }
                ]
            },
        )

    llm = OpenCodeGoMentorLLM(
        api_key="oc-secret-key", model="deepseek-v4.1-flash", client=_client(handler)
    )
    out = llm.complete(
        "Você é um mentor...",
        [ChatMessage(role="user", content="Pergunta")],
    )
    assert out == "Fatos: resposta."
    assert captured["url"] == "https://opencode.ai/inference/go/openai/v1/chat/completions"
    headers = captured["headers"]
    assert isinstance(headers, dict)
    assert headers["authorization"] == "Bearer oc-secret-key"
    assert headers["x-opencode-session"] == "financial-academy-mentor"
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["model"] == "deepseek-v4.1-flash"
    assert body["max_tokens"] == 1500
    assert body["messages"] == [
        {"role": "system", "content": "Você é um mentor..."},
        {"role": "user", "content": "Pergunta"},
    ]
    assert isinstance(llm, MentorLLM)
    assert "oc-secret-key" not in repr(llm)


def test_custom_base_url_model_and_session() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    llm = OpenCodeGoMentorLLM(
        api_key="k",
        model="claude-haiku-5-5",
        base_url="https://example.test/v1/",
        session_id="session-xyz",
        client=_client(handler),
    )
    assert llm.complete("sys", [ChatMessage(role="user", content="hi")]) == "ok"
    assert captured["url"] == "https://example.test/v1/chat/completions"
    headers = captured["headers"]
    assert isinstance(headers, dict) and headers["x-opencode-session"] == "session-xyz"
    body = captured["body"]
    assert isinstance(body, dict) and body["model"] == "claude-haiku-5-5"


def test_http_error_raises_unavailable_without_leaking_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "invalid key"}})

    llm = OpenCodeGoMentorLLM(api_key="oc-secret-key", client=_client(handler))
    with pytest.raises(MentorUnavailableError) as exc_info:
        llm.complete("sys", [ChatMessage(role="user", content="hi")])
    message = str(exc_info.value)
    assert "401" in message
    assert "oc-secret-key" not in message


def test_network_error_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    llm = OpenCodeGoMentorLLM(api_key="oc-secret-key", client=_client(handler))
    with pytest.raises(MentorUnavailableError):
        llm.complete("sys", [ChatMessage(role="user", content="hi")])


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"choices": []},
        {"choices": [{"message": {}}]},
        {"choices": [{"message": {"content": "   "}}]},
    ],
)
def test_malformed_or_empty_response_raises_unavailable(payload: dict[str, object]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    llm = OpenCodeGoMentorLLM(api_key="k", client=_client(handler))
    with pytest.raises(MentorUnavailableError):
        llm.complete("sys", [ChatMessage(role="user", content="hi")])


def test_invalid_json_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not json", headers={"content-type": "application/json"})

    llm = OpenCodeGoMentorLLM(api_key="k", client=_client(handler))
    with pytest.raises(MentorUnavailableError):
        llm.complete("sys", [ChatMessage(role="user", content="hi")])


def test_blank_key_rejected() -> None:
    with pytest.raises(MentorUnavailableError):
        OpenCodeGoMentorLLM(api_key="   ")
