"""Loads the shared JSON files in contracts/config (skills and industry templates)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any


def _normalise(term: str) -> str:
    return " ".join(term.casefold().replace("_", " ").split())


@lru_cache
def load_skill_synonyms(contracts_dir: Path) -> dict[str, str]:
    """Maps every normalised synonym, and every code itself, to its skill code."""
    raw = json.loads((contracts_dir / "config" / "skill_synonyms.json").read_text("utf-8"))
    lookup: dict[str, str] = {}
    for code, skill in raw["skills"].items():
        for term in (code, *skill["synonyms"]):
            owner = lookup.setdefault(_normalise(term), code)
            if owner != code:
                raise ValueError(f"synonym {term!r} belongs to both {owner} and {code}")
    return lookup


def resolve_skill(term: str, contracts_dir: Path) -> str | None:
    """Returns the skill code for a spoken or typed term, or None when it is unknown."""
    return load_skill_synonyms(contracts_dir).get(_normalise(term))


@lru_cache
def load_industry_templates(contracts_dir: Path) -> dict[str, Any]:
    raw = json.loads((contracts_dir / "config" / "industry_templates.json").read_text("utf-8"))
    templates: dict[str, Any] = raw["templates"]
    return templates
