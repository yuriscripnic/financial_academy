"""Loader and validator for the repository's educational markdown articles.

Each article is a Markdown file stored under one of the category directories
below the library root:

* ``financial-products``
* ``technical-analysis``
* ``trading-strategies``

The file must begin with YAML front matter delimited by lines containing
``---``. The front matter is a mapping with two required non-empty string
fields: ``title`` and ``category``. ``category`` must match the directory that
contains the file. The article slug is the filename stem; slugs must be unique
across all categories.

After the front matter, the body is split into sections by level-2 Markdown
headings (lines matching ``^##\\s+(.+)$``). The section key is the heading text
without ``## `` and the value is the stripped content up to the next H2. The
parser is line-based and does not interpret fenced code blocks: article code
samples must not contain lines that start with ``## ``. Duplicate H2 headings
are a validation error. The required sections are ``Explanation``, ``Example``,
``Common mistakes`` and ``Exercises`` and each must have non-empty content;
additional H2 sections such as ``Sources`` are allowed and kept in
``sections``. Text before the first H2 (other than front matter) is kept in
``body`` but is not part of any section. Articles are written in English with
important Brazilian market terms in Brazilian Portuguese in parentheses.

Missing category subdirectories are ignored. A missing root directory is a
``ContentValidationError``. Every validation failure includes the offending
file path. ``articles()`` sorts deterministically by ``(category, slug)``.
``get(slug)`` raises ``KeyError`` when no article has that slug.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

CATEGORIES: tuple[str, ...] = (
    "financial-products",
    "technical-analysis",
    "trading-strategies",
)
REQUIRED_SECTIONS: tuple[str, ...] = (
    "Explanation",
    "Example",
    "Common mistakes",
    "Exercises",
)

_FRONT_MATTER_DELIMITER = "---"
_H2_PATTERN = re.compile(r"^##[ \t]+(.+?)[ \t]*$", re.MULTILINE)


class ContentValidationError(ValueError):
    """Raised when an educational markdown file is malformed or incomplete."""


class EducationArticle(BaseModel):
    """A validated educational article loaded from a markdown file."""

    model_config = ConfigDict(frozen=True)

    slug: str
    title: str
    category: str
    path: Path
    body: str
    sections: dict[str, str]


def _split_front_matter(path: Path, text: str) -> tuple[dict[str, Any], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != _FRONT_MATTER_DELIMITER:
        raise ContentValidationError(
            f"{path}: missing YAML front matter delimited by '---' on the first line"
        )
    closing: int | None = None
    for index in range(1, len(lines)):
        if lines[index].strip() == _FRONT_MATTER_DELIMITER:
            closing = index
            break
    if closing is None:
        raise ContentValidationError(f"{path}: unterminated YAML front matter")

    front_matter_text = "\n".join(lines[1:closing])
    body = "\n".join(lines[closing + 1 :]).strip()
    try:
        parsed = yaml.safe_load(front_matter_text)
    except yaml.YAMLError as exc:
        raise ContentValidationError(f"{path}: invalid YAML front matter: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ContentValidationError(f"{path}: YAML front matter must be a mapping")
    return parsed, body


def _validate_metadata(path: Path, directory_category: str, front_matter: dict[str, Any]) -> tuple[str, str]:
    title = front_matter.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ContentValidationError(f"{path}: front matter 'title' must be a non-empty string")
    category = front_matter.get("category")
    if not isinstance(category, str) or not category.strip():
        raise ContentValidationError(f"{path}: front matter 'category' must be a non-empty string")
    normalized_category = category.strip()
    if normalized_category != directory_category:
        raise ContentValidationError(
            f"{path}: front matter category {normalized_category!r} does not match "
            f"directory {directory_category!r}"
        )
    return title.strip(), normalized_category


def _parse_sections(path: Path, body: str) -> dict[str, str]:
    headings = list(_H2_PATTERN.finditer(body))
    sections: dict[str, str] = {}
    for position, match in enumerate(headings):
        heading = match.group(1).strip()
        start = match.end()
        end = headings[position + 1].start() if position + 1 < len(headings) else len(body)
        content = body[start:end].strip()
        if heading in sections:
            raise ContentValidationError(f"{path}: duplicate H2 section {heading!r}")
        sections[heading] = content

    missing = [name for name in REQUIRED_SECTIONS if name not in sections]
    if missing:
        raise ContentValidationError(
            f"{path}: missing required H2 section(s): {', '.join(missing)}"
        )
    empty = [name for name in REQUIRED_SECTIONS if not sections[name]]
    if empty:
        raise ContentValidationError(f"{path}: required H2 section(s) have no content: {', '.join(empty)}")
    return sections


def _load_article(path: Path, category: str) -> EducationArticle:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ContentValidationError(f"{path}: file is not valid UTF-8") from exc
    except OSError as exc:
        raise ContentValidationError(f"{path}: cannot read file: {exc}") from exc

    front_matter, body = _split_front_matter(path, text)
    title, validated_category = _validate_metadata(path, category, front_matter)
    sections = _parse_sections(path, body)
    return EducationArticle(
        slug=path.stem,
        title=title,
        category=validated_category,
        path=path,
        body=body,
        sections=sections,
    )


class EducationLibrary:
    """Read-only view over the educational markdown articles under ``root``."""

    def __init__(self, root: Path) -> None:
        self._root = Path(root)

    @property
    def root(self) -> Path:
        """The directory scanned for category subdirectories."""
        return self._root

    def articles(self) -> list[EducationArticle]:
        """Load, validate and return every article sorted by (category, slug)."""
        if not self._root.is_dir():
            raise ContentValidationError(
                f"{self._root}: education root directory does not exist or is not a directory"
            )

        loaded: list[EducationArticle] = []
        seen: dict[str, Path] = {}
        for category in CATEGORIES:
            directory = self._root / category
            if not directory.is_dir():
                continue
            for path in sorted(directory.glob("*.md")):
                if not path.is_file():
                    continue
                article = _load_article(path, category)
                previous = seen.get(article.slug)
                if previous is not None:
                    raise ContentValidationError(
                        f"{path}: duplicate article slug {article.slug!r} "
                        f"(already defined in {previous})"
                    )
                seen[article.slug] = path
                loaded.append(article)

        loaded.sort(key=lambda article: (article.category, article.slug))
        return loaded

    def get(self, slug: str) -> EducationArticle:
        """Return the article with ``slug`` or raise ``KeyError`` if absent."""
        for article in self.articles():
            if article.slug == slug:
                return article
        raise KeyError(f"unknown education article slug: {slug!r}")
