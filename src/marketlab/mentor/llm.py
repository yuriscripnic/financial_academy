"""LLM port for the mentor and the optional Anthropic adapter.

The domain depends only on the :class:`MentorLLM` protocol, so tests and the
deterministic fallback never touch the network. The Anthropic adapter imports
the ``anthropic`` package lazily (it is an optional extra) and reads no
environment variables: callers pass the key from application settings.
"""

from __future__ import annotations

import importlib
from typing import Any, Protocol, runtime_checkable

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
