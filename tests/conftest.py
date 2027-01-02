"""Shared test configuration.

The test suite must be deterministic regardless of developer shell variables.
Keys without the ``MARKETLAB_`` prefix (such as ``OPENCODE_API_KEY``) would
otherwise activate optional mentor LLMs during page tests.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_external_llm_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("OPENCODE_API_KEY", "MARKETLAB_OPENCODE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
