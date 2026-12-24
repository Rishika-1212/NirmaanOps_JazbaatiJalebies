"""AC10: the product points at things to check. It never accuses anyone."""

import ast
from pathlib import Path

import pytest

from app.domain.common import DomainError
from app.domain.risk import FORBIDDEN, guard_wording

APP = Path(__file__).parents[2] / "app"


@pytest.mark.parametrize("phrase", FORBIDDEN)
def test_guard_blocks_each_phrase(phrase):
    for text in (phrase, phrase.upper(), f"Note: {phrase.replace(' ', '  ')}."):
        with pytest.raises(DomainError):
            guard_wording(text)


def test_guard_allows_neutral_wording():
    text = "This bill looks similar to another one. Please review both."
    assert guard_wording(text) == text


def test_no_forbidden_phrase_in_any_app_string():
    for path in APP.rglob("*.py"):
        if path.name == "risk.py" and path.parent.name == "domain":
            continue  # the block list itself
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                try:
                    guard_wording(node.value)
                except DomainError:
                    pytest.fail(f"{path.name}:{node.lineno} contains a forbidden phrase")
