from pathlib import Path

import pytest
from pydantic import ValidationError

from marketlab.education.content import (
    ContentValidationError,
    EducationArticle,
    EducationLibrary,
)

DOCS = Path(__file__).resolve().parents[2] / "docs"
REQUIRED = {"Explicação", "Exemplo", "Erros comuns", "Exercícios"}


def test_sample_articles_have_required_sections():
    lib = EducationLibrary(DOCS)
    arts = lib.articles()
    assert len(arts) >= 6
    assert all(REQUIRED <= set(a.sections) for a in arts)
    assert lib.get("sma").title and lib.get("sma").category == "technical-analysis"


def test_missing_section_or_frontmatter_raises(tmp_path: Path):
    bad = tmp_path / "financial-products" / "bad.md"
    bad.parent.mkdir(parents=True)
    bad.write_text("---\ntitle: X\ncategory: produtos\n---\n## Explicação\napenas isto\n", encoding="utf-8")
    with pytest.raises(ContentValidationError):
        EducationLibrary(tmp_path).articles()


VALID_BODY = (
    "## Explicação\n\nTexto de explicação.\n\n"
    "## Exemplo\n\nTexto de exemplo.\n\n"
    "## Erros comuns\n\nTexto de erros.\n\n"
    "## Exercícios\n\nTexto de exercícios.\n"
)


def _write(
    root: Path,
    category: str,
    slug: str,
    *,
    title: str = "Título",
    fm_category: str | None = None,
    body: str = VALID_BODY,
    frontmatter: str | None = None,
) -> Path:
    path = root / category / f"{slug}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    if frontmatter is None:
        category_value = category if fm_category is None else fm_category
        frontmatter = f"---\ntitle: {title}\ncategory: {category_value}\n---\n"
    path.write_text(frontmatter + body, encoding="utf-8")
    return path


def test_sample_articles_cover_expected_slugs_categories_and_disclaimer():
    lib = EducationLibrary(DOCS)
    by_slug = {a.slug: a for a in lib.articles()}
    expected = {
        "acoes-e-etfs": "financial-products",
        "criptomoedas": "financial-products",
        "renda-fixa-e-titulos-publicos": "financial-products",
        "sma": "technical-analysis",
        "rsi": "technical-analysis",
        "cruzamento-de-medias": "trading-strategies",
        "erros-comuns-em-backtests": "trading-strategies",
    }
    for slug, category in expected.items():
        assert by_slug[slug].category == category
    for article in by_slug.values():
        assert article.title.strip()
        for name in REQUIRED:
            assert article.sections[name].strip()
        assert article.sections["Fontes"].strip()
        last_line = article.body.rstrip().splitlines()[-1]
        assert "não constitui recomendação de investimento" in last_line
        assert article.path.is_file()
        assert "category:" not in article.body


def test_parses_front_matter_body_and_sections(tmp_path: Path):
    body = (
        "## Explicação\n\n  Linha um.\n\nLinha dois.  \n\n"
        "## Exemplo\n\n### Subseção\n\nDetalhe.\n\n"
        "## Erros comuns\n\nErro.\n\n"
        "## Exercícios\n\n1. Pergunta. Resposta: 42.\n\n"
        "## Fontes\n\nFonte oficial.\n"
    )
    path = _write(tmp_path, "technical-analysis", "exemplo", title="Meu Artigo", body=body)
    lib = EducationLibrary(tmp_path)
    articles = lib.articles()
    assert len(articles) == 1
    article = articles[0]
    assert isinstance(article, EducationArticle)
    assert article.slug == "exemplo"
    assert article.title == "Meu Artigo"
    assert article.category == "technical-analysis"
    assert article.path == path
    assert article.body.startswith("## Explicação")
    assert "title:" not in article.body
    assert article.sections == {
        "Explicação": "Linha um.\n\nLinha dois.",
        "Exemplo": "### Subseção\n\nDetalhe.",
        "Erros comuns": "Erro.",
        "Exercícios": "1. Pergunta. Resposta: 42.",
        "Fontes": "Fonte oficial.",
    }
    assert lib.get("exemplo") == article


def test_articles_sorted_by_category_then_slug_and_get_missing_raises(tmp_path: Path):
    _write(tmp_path, "trading-strategies", "zebra")
    _write(tmp_path, "trading-strategies", "alfa")
    _write(tmp_path, "financial-products", "beta")
    _write(tmp_path, "technical-analysis", "gama")
    lib = EducationLibrary(tmp_path)
    assert [(a.category, a.slug) for a in lib.articles()] == [
        ("financial-products", "beta"),
        ("technical-analysis", "gama"),
        ("trading-strategies", "alfa"),
        ("trading-strategies", "zebra"),
    ]
    with pytest.raises(KeyError):
        lib.get("inexistente")


def test_missing_root_raises_and_missing_subdirectories_are_skipped(tmp_path: Path):
    with pytest.raises(ContentValidationError):
        EducationLibrary(tmp_path / "nao-existe").articles()
    (tmp_path / "financial-products").mkdir()
    assert EducationLibrary(tmp_path).articles() == []
    _write(tmp_path, "technical-analysis", "unico")
    assert [a.slug for a in EducationLibrary(tmp_path).articles()] == ["unico"]


def test_front_matter_errors_raise_with_path_context(tmp_path: Path):
    cases = {
        "sem-titulo": "---\ncategory: technical-analysis\n---\n",
        "titulo-vazio": "---\ntitle: '   '\ncategory: technical-analysis\n---\n",
        "sem-categoria": "---\ntitle: X\n---\n",
        "yaml-invalido": "---\ntitle: [\n---\n",
        "sem-delimitador-final": "---\ntitle: X\ncategory: technical-analysis\n",
        "nao-mapa": "---\n- item\n---\n",
    }
    for slug, frontmatter in cases.items():
        root = tmp_path / slug
        path = _write(root, "technical-analysis", slug, body=VALID_BODY, frontmatter=frontmatter)
        with pytest.raises(ContentValidationError) as excinfo:
            EducationLibrary(root).articles()
        assert str(path) in str(excinfo.value)

    no_front_matter_root = tmp_path / "sem-front-matter"
    path = _write(no_front_matter_root, "technical-analysis", "x", body=VALID_BODY, frontmatter="")
    with pytest.raises(ContentValidationError) as excinfo:
        EducationLibrary(no_front_matter_root).articles()
    assert str(path) in str(excinfo.value)

    leading_blank_root = tmp_path / "linha-inicial"
    path = _write(
        leading_blank_root,
        "technical-analysis",
        "x",
        body=VALID_BODY,
        frontmatter="\n---\ntitle: X\ncategory: technical-analysis\n---\n",
    )
    with pytest.raises(ContentValidationError) as excinfo:
        EducationLibrary(leading_blank_root).articles()
    assert str(path) in str(excinfo.value)


def test_category_mismatch_raises(tmp_path: Path):
    path = _write(tmp_path, "technical-analysis", "sma", fm_category="financial-products")
    with pytest.raises(ContentValidationError) as excinfo:
        EducationLibrary(tmp_path).articles()
    assert str(path) in str(excinfo.value)


def test_missing_or_empty_required_section_raises(tmp_path: Path):
    missing_root = tmp_path / "faltando"
    path = _write(
        missing_root,
        "technical-analysis",
        "x",
        body="## Explicação\n\nA\n\n## Exemplo\n\nB\n\n## Erros comuns\n\nC\n",
    )
    with pytest.raises(ContentValidationError) as excinfo:
        EducationLibrary(missing_root).articles()
    assert str(path) in str(excinfo.value)
    assert "Exercícios" in str(excinfo.value)

    empty_root = tmp_path / "vazio"
    _write(
        empty_root,
        "technical-analysis",
        "x",
        body="## Explicação\n\nA\n\n## Exemplo\n\nB\n\n## Erros comuns\n\nC\n\n## Exercícios\n\n   \n",
    )
    with pytest.raises(ContentValidationError):
        EducationLibrary(empty_root).articles()


def test_duplicate_h2_raises(tmp_path: Path):
    path = _write(
        tmp_path,
        "technical-analysis",
        "dup",
        body=VALID_BODY + "\n## Exemplo\n\nDe novo.\n",
    )
    with pytest.raises(ContentValidationError) as excinfo:
        EducationLibrary(tmp_path).articles()
    assert str(path) in str(excinfo.value)


def test_duplicate_slug_across_categories_raises(tmp_path: Path):
    _write(tmp_path, "technical-analysis", "igual")
    path = _write(tmp_path, "trading-strategies", "igual")
    with pytest.raises(ContentValidationError) as excinfo:
        EducationLibrary(tmp_path).articles()
    assert str(path) in str(excinfo.value)


def test_article_is_frozen(tmp_path: Path):
    _write(tmp_path, "technical-analysis", "x")
    article = EducationLibrary(tmp_path).get("x")
    with pytest.raises(ValidationError):
        article.title = "outro"  # type: ignore[misc]
