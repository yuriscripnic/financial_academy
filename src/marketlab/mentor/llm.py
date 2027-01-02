"""LLM port for the mentor and its optional adapters.

The domain depends only on the :class:`MentorLLM` protocol, so tests and the
deterministic fallback never touch the network. Two adapters are provided:

* :class:`OpenCodeGoMentorLLM` — OpenCode Go / Zen (OpenAI-compatible chat
  completions over ``httpx``, using the user's OpenCode Go plan key). This is
  the default when ``OPENCODE_API_KEY`` (or ``MARKETLAB_OPENCODE_API_KEY``) is
  configured.
* :class:`AnthropicMentorLLM` — optional Anthropic SDK adapter (lazy import of
  the optional ``anthropic`` extra).

Adapters read no environment variables themselves: callers pass the key from
application settings.
"""

from __future__ import annotations

import importlib
from typing import Any, Protocol, runtime_checkable

import httpx
from pydantic import SecretStr

from marketlab.mentor.models import ChatMessage


class MentorUnavailableError(Exception):
    """Raised when the LLM mentor cannot be used (missing package or SDK failure)."""


@runtime_checkable
class MentorLLM(Protocol):
    """Port implemented by any mentor LLM backend."""

    def complete(self, system: str, messages: list[ChatMessage]) -> str:
        """Return the assistant reply for ``messages`` under ``system``."""
        ...


class _MessagesAPI(Protocol):
    def create(self, **kwargs: Any) -> Any: ...


class _ClientProtocol(Protocol):
    messages: _MessagesAPI


def _extract_text(response: Any) -> str:
    blocks = getattr(response, "content", None) or []
    parts: list[str] = []
    for block in blocks:
        if isinstance(block, dict):
            block_type = block.get("type")
            text = block.get("text")
        else:
            block_type = getattr(block, "type", None)
            text = getattr(block, "text", None)
        if block_type in (None, "text") and isinstance(text, str) and text.strip():
            parts.append(text)
    joined = "\n".join(parts)
    if not joined.strip():
        raise MentorUnavailableError("o mentor LLM não retornou bloco de texto.")
    return joined


class AnthropicMentorLLM:
    """Anthropic-backed implementation of :class:`MentorLLM`.

    ``api_key`` is only forwarded to the SDK client; it is never stored in
    plain text nor included in :func:`repr`. The client can be injected for
    tests via the keyword-only ``client`` argument, avoiding any network call.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "claude-sonnet-5-6",
        *,
        client: _ClientProtocol | None = None,
    ) -> None:
        self.model = model
        if client is not None:
            self._client: _ClientProtocol = client
            return
        try:
            anthropic_module = importlib.import_module("anthropic")
        except ImportError as exc:
            raise MentorUnavailableError(
                "pacote opcional 'anthropic' não está instalado; "
                "instale o extra 'llm' para habilitar o mentor com LLM."
            ) from exc
        try:
            self._client = anthropic_module.Anthropic(api_key=api_key)
        except Exception as exc:  # pragma: no cover - defensive SDK init guard
            raise MentorUnavailableError(
                f"falha ao inicializar o cliente Anthropic: {exc}"
            ) from exc

    def complete(self, system: str, messages: list[ChatMessage]) -> str:
        payload = [{"role": message.role, "content": message.content} for message in messages]
        try:
            response = self._client.messages.create(
                model=self.model,
                max_tokens=1500,
                system=system,
                messages=payload,
            )
        except Exception as exc:
            raise MentorUnavailableError(f"falha ao chamar o mentor LLM: {exc}") from exc
        return _extract_text(response)

    def __repr__(self) -> str:
        return f"AnthropicMentorLLM(model={self.model!r})"


class OpenCodeGoMentorLLM:
    """OpenCode Go (OpenAI-compatible chat completions) implementation of ``MentorLLM``.

    The default model is ``deepseek-v4.1-flash`` (US$0.15/1M input and
    US$0.60/1M output tokens at the time of writing): strong reasoning and
    instruction following, a 1M-token context window and reasoning support at
    a low price point — the best cost-benefit option on OpenCode Go for the
    mentor's bounded-context pedagogical reviews. Override with
    ``MARKETLAB_OPENCODE_MODEL``.

    The OpenCode Go gateway requires an ``x-opencode-session`` header for
    request routing. The API key is held in a :class:`SecretStr` and never
    appears in ``repr`` or error messages. The optional ``client`` argument
    allows offline tests with ``httpx.MockTransport``.
    """

    DEFAULT_BASE_URL = "https://opencode.ai/inference/go/openai/v1"
    DEFAULT_MODEL = "deepseek-v4.1-flash"
    DEFAULT_SESSION_ID = "financial-academy-mentor"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        *,
        base_url: str = DEFAULT_BASE_URL,
        session_id: str = DEFAULT_SESSION_ID,
        client: httpx.Client | None = None,
        timeout: float = 60.0,
    ) -> None:
        if not api_key or not api_key.strip():
            raise MentorUnavailableError("chave da API OpenCode Go ausente.")
        self.model = model
        self._base_url = base_url.rstrip("/")
        self._session_id = session_id
        self._client = client
        self._timeout = timeout
        self._api_key = SecretStr(api_key)

    def complete(self, system: str, messages: list[ChatMessage]) -> str:
        payload = {
            "model": self.model,
            "max_tokens": 1500,
            "messages": [
                {"role": "system", "content": system},
                *[{"role": m.role, "content": m.content} for m in messages],
            ],
        }
        headers = {
            "Authorization": f"Bearer {self._api_key.get_secret_value()}",
            "Content-Type": "application/json",
            "x-opencode-session": self._session_id,
        }
        url = f"{self._base_url}/chat/completions"
        try:
            if self._client is not None:
                response = self._client.post(url, headers=headers, json=payload, timeout=self._timeout)
            else:
                with httpx.Client(timeout=self._timeout) as client:
                    response = client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            raise MentorUnavailableError(
                f"falha ao chamar o mentor LLM (HTTP {exc.response.status_code})."
            ) from exc
        except Exception as exc:
            raise MentorUnavailableError(f"falha ao chamar o mentor LLM: {exc}") from exc
        return _extract_openai_content(data)

    def __repr__(self) -> str:
        return f"OpenCodeGoMentorLLM(model={self.model!r})"


def _extract_openai_content(data: Any) -> str:
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise MentorUnavailableError(
            "o mentor LLM não retornou texto em formato esperado."
        ) from exc
    if not isinstance(content, str) or not content.strip():
        raise MentorUnavailableError("o mentor LLM não retornou texto.")
    return content
