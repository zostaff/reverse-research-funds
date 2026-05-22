"""Registry of tracked entities (funds / firms) loaded from YAML."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class TrackedEntity(BaseModel):
    id: str = Field(description="Stable internal identifier (slug)")
    name: str
    legal_name: str | None = None
    cik: str | None = Field(default=None, description="SEC CIK, 10-digit padded")
    ciks: list[str] = Field(
        default_factory=list,
        description="Additional CIKs for the same entity (subsidiaries, affiliates)",
    )
    email_domains: list[str] = Field(default_factory=list)
    notes: str = ""

    def all_ciks(self) -> list[str]:
        out: list[str] = []
        if self.cik:
            out.append(self.cik.lstrip("0").zfill(10))
        out.extend(c.lstrip("0").zfill(10) for c in self.ciks)
        # dedupe, preserve order
        seen: set[str] = set()
        unique: list[str] = []
        for c in out:
            if c in seen:
                continue
            seen.add(c)
            unique.append(c)
        return unique


def seed_path() -> Path:
    return Path(__file__).resolve().parent / "seed_entities.yaml"


def load_registry(path: Path | None = None) -> list[TrackedEntity]:
    p = path or seed_path()
    if not p.exists():
        return []
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or []
    if not isinstance(raw, list):
        raise ValueError(f"{p} must be a YAML list of entities, got {type(raw).__name__}")
    return [TrackedEntity.model_validate(item) for item in raw]
