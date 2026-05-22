"""Tests for the cases loader, CLI helpers, and template scaffolding."""

from __future__ import annotations

from pathlib import Path

import pytest

from reverse_quant.cases import (
    Case,
    CaseDocument,
    case_path,
    cases_dir,
    create_case,
    list_cases,
    load_case,
)


def test_cases_dir_exists():
    assert cases_dir().exists()
    assert (cases_dir() / "_template").exists()


def test_template_yaml_loads_as_case():
    # _template has placeholders so load_case won't return it (excluded by `_` prefix),
    # but it must at least be a valid YAML matching the schema with documents=[].
    import yaml

    raw = yaml.safe_load((cases_dir() / "_template" / "case.yaml").read_text("utf-8"))
    raw["slug"] = "template_test"
    case = Case.model_validate(raw)
    assert case.slug == "template_test"
    assert case.documents == []


def test_jane_street_case_loads():
    case = load_case("jane_street_sebi_2025")
    assert case.subject == "Jane Street Group"
    assert case.regulator == "SEBI"
    assert len(case.documents) == 1
    assert case.documents[0].role == "primary"
    assert "BANKNIFTY" in case.hypothesis
    assert "hostile_review" in case.techniques


def test_list_cases_excludes_template():
    slugs = list_cases()
    assert "_template" not in slugs
    assert "jane_street_sebi_2025" in slugs


def test_case_document_absolute_path_resolution():
    case = load_case("jane_street_sebi_2025")
    d = case.documents[0]
    assert d.absolute_path().is_absolute()
    # whether or not the PDF exists locally depends on environment, but the path
    # should at least resolve under the project root
    from reverse_quant.cases import project_root

    assert str(d.absolute_path()).startswith(str(project_root()))


def test_missing_documents_detection(tmp_path):
    case = Case(
        slug="missing_test",
        title="t",
        subject="s",
        documents=[
            CaseDocument(role="primary", path=tmp_path / "does_not_exist.pdf"),
        ],
        hypothesis="h",
    )
    missing = case.missing_documents()
    assert len(missing) == 1


def test_build_corpus_raises_when_documents_missing(tmp_path):
    from reverse_quant.client import AnthropicClient
    from tests.conftest import FakeSDK

    case = Case(
        slug="missing_test",
        title="t",
        subject="s",
        documents=[CaseDocument(role="primary", path=tmp_path / "missing.pdf")],
        hypothesis="h",
    )
    client = AnthropicClient(sdk=FakeSDK([]))
    with pytest.raises(FileNotFoundError):
        case.build_corpus(client)


def test_create_case_and_load(tmp_path, monkeypatch):
    # Redirect cases_dir to tmp_path by monkeypatching the function.
    fake_root = tmp_path / "cases"
    fake_root.mkdir()
    (fake_root / "_template").mkdir()
    (fake_root / "_template" / "case.yaml").write_text(
        "slug: REPLACE_ME\ntitle: 't'\nsubject: 's'\ndocuments: []\nhypothesis: ''\ntechniques: []\nadversarial_args: {}\nnotes: ''\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("reverse_quant.cases.cases_dir", lambda: fake_root)

    path = create_case("my_new_case")
    assert path.exists()
    yaml_text = (path / "case.yaml").read_text(encoding="utf-8")
    assert "slug: my_new_case" in yaml_text


def test_create_case_rejects_bad_slug():
    with pytest.raises(ValueError):
        create_case("invalid slug with spaces")


def test_create_case_rejects_existing(monkeypatch, tmp_path):
    fake_root = tmp_path / "cases"
    fake_root.mkdir()
    (fake_root / "_template").mkdir()
    (fake_root / "_template" / "case.yaml").write_text("slug: REPLACE_ME\n", "utf-8")
    (fake_root / "already_here").mkdir()
    monkeypatch.setattr("reverse_quant.cases.cases_dir", lambda: fake_root)
    with pytest.raises(FileExistsError):
        create_case("already_here")


def test_case_path_helper():
    p: Path = case_path("jane_street_sebi_2025")
    assert p.name == "case.yaml"
    assert p.parent.name == "jane_street_sebi_2025"
