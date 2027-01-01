"""Deterministic grounding guardrail for LLM-generated mentor text.

The guardrail is intentionally simple and exact: any numeric token in the LLM
reply must appear verbatim (after normalizing decimal commas to dots) as a
substring of the normalized context supplied to the model. It detects invented
or altered numbers; it does not validate semantics.
"""

from __future__ import annotations

import re

_NUMBER_RE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")


def find_ungrounded_numbers(text: str, context: str) -> list[str]:
    """Return sorted unique numeric tokens in ``text`` absent from ``context``.

    Both strings are normalized by replacing ``,`` with ``.``. A token is
    considered grounded when its normalized form occurs as a substring of the
    normalized context, so ``12.5`` is grounded by a context containing
    ``12.50`` (exact substring semantics; no numeric tolerance is applied).
    """
    normalized_context = context.replace(",", ".")
    normalized_text = text.replace(",", ".")
    tokens = _NUMBER_RE.findall(normalized_text)
    ungrounded = {token for token in tokens if token not in normalized_context}
    return sorted(ungrounded)
