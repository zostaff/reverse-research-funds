"""Case loader: YAML-driven definitions of individual investigations.

A "case" is a single investigation (one fund + one regulator + one hypothesis). All
case-specific data — document paths, hypothesis text, technique parameters — lives
in `cases/<slug>/case.yaml`. The library code stays fund-agnostic; new cases are
added by dropping a directory, not by editing Python.

Directory layout:

    cases/
    ├── _template/
    │   └── case.yaml              # template with empty fields
    ├── jane_street_sebi_2025/
    │   ├── case.yaml              # the worked example
    │   └── notes.md               # optional analyst notes
    └── <your_new_case>/
        └── case.yaml
"""

from __future__ import annotations

import datetime as _dt
import shutil
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from reverse_quant.client import AnthropicClient
from reverse_quant.corpus import CachedCorpus


def project_root() -> Path:
    """Anchor at the project root (the directory containing `cases/`, `src/`, etc.)."""
    return Path(__file__).resolve().parents[2]


def cases_dir() -> Path:
    return project_root() / "cases"


class CaseDocument(BaseModel):
    role: str = Field(description="primary | secondary | old_version | new_version | source_a/b/c")
    path: Path
    url: str | None = None
    description: str = ""

    def absolute_path(self) -> Path:
        if self.path.is_absolute():
            return self.path
        return project_root() / self.path

    @property
    def exists(self) -> bool:
        return self.absolute_path().exists()


class Case(BaseModel):
    slug: str
    title: str
    subject: str
    regulator: str | None = None
    date: _dt.date | None = None
    documents: list[CaseDocument] = Field(default_factory=list)
    hypothesis: str = ""
    techniques: list[str] = Field(default_factory=list)
    adversarial_args: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""

    # ----- helpers used by notebook / CLI / MCP --------------------------

    def primary_documents(self) -> list[CaseDocument]:
        return [d for d in self.documents if d.role == "primary"]

    def missing_documents(self) -> list[CaseDocument]:
        return [d for d in self.documents if not d.exists]

    def all_paths(self) -> list[Path]:
        return [d.absolute_path() for d in self.documents]

    def build_corpus(self, client: AnthropicClient) -> CachedCorpus:
        """Construct a CachedCorpus from this case's documents.

        Raises FileNotFoundError listing every missing document so the caller can
        download them before paying for the cache write.
        """
        missing = self.missing_documents()
        if missing:
            urls = "\n".join(
                f"  - {d.path}  (url: {d.url or 'unknown'})" for d in missing
            )
            raise FileNotFoundError(
                f"Case {self.slug!r} references documents that are not on disk:\n{urls}\n"
                "Download them first, or edit cases/<slug>/case.yaml."
            )
        if not self.documents:
            raise ValueError(f"Case {self.slug!r} declares no documents")
        return CachedCorpus(
            pdf_paths=[d.absolute_path() for d in self.documents],
            client=client,
            document_labels=[d.description or d.absolute_path().name for d in self.documents],
        )


# ---------- module-level loaders ------------------------------------------


def case_path(slug: str) -> Path:
    return cases_dir() / slug / "case.yaml"


def load_case(slug: str) -> Case:
    path = case_path(slug)
    if not path.exists():
        raise FileNotFoundError(
            f"No case at {path}. Run `reverse-quant list-cases` to see available cases."
        )
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw.setdefault("slug", slug)
    return Case.model_validate(raw)


def list_cases() -> list[str]:
    root = cases_dir()
    if not root.exists():
        return []
    out: list[str] = []
    for child in sorted(root.iterdir()):
        if child.is_dir() and (child / "case.yaml").exists() and not child.name.startswith("_"):
            out.append(child.name)
    return out


def create_case(slug: str, *, template: str = "_template") -> Path:
    """Scaffold a new case directory by copying the template."""
    if not slug.replace("_", "").replace("-", "").isalnum():
        raise ValueError(f"slug must be alphanumeric/underscore/hyphen, got {slug!r}")
    target = cases_dir() / slug
    if target.exists():
        raise FileExistsError(f"Case {slug!r} already exists at {target}")
    src = cases_dir() / template
    if not src.exists():
        raise FileNotFoundError(f"Template not found at {src}")
    shutil.copytree(src, target)
    # write the slug into the new case.yaml
    yaml_path = target / "case.yaml"
    text = yaml_path.read_text(encoding="utf-8")
    text = text.replace("slug: REPLACE_ME", f"slug: {slug}")
    yaml_path.write_text(text, encoding="utf-8")
    return target
