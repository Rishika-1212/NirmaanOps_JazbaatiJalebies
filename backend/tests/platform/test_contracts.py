from __future__ import annotations

import pytest

from app.core.config import Settings
from app.core.contracts import load_industry_templates, load_skill_synonyms, resolve_skill


@pytest.mark.parametrize(
    ("term", "code"),
    [
        ("mistry", "MASON"),
        ("Raj  Mistri", "MASON"),
        ("गवंडी", "MASON"),
        ("bb", "BAR_BENDER"),
        ("sutar", "SHUTTERING_CARPENTER"),
        ("beldar", "HELPER"),
        ("vib_op", "VIBRATOR_OP"),
        ("wireman", "ELECTRICIAN"),
        ("JCB", "EQUIPMENT_OPERATOR"),
        ("BAR_BENDER", "BAR_BENDER"),
        ("astronaut", None),
    ],
)
def test_skill_terms_resolve(settings: Settings, term: str, code: str | None) -> None:
    assert resolve_skill(term, settings.contracts_dir) == code


def test_templates_only_use_known_skills(settings: Settings) -> None:
    skills = set(load_skill_synonyms(settings.contracts_dir).values())
    templates = load_industry_templates(settings.contracts_dir)
    assert set(templates) == {"civil_rcc", "road_earthwork", "mep_interiors"}
    for template in templates.values():
        assert set(template["default_skills"]) <= skills
