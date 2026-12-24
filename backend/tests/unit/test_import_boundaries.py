"""Layer rules: routers -> application -> domain. Domain uses the standard library only."""

import ast
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
APP = ROOT / "app"
IO_MODULES = {"socket", "sqlite3", "urllib", "http", "subprocess", "asyncio", "os", "pathlib",
              "random", "secrets", "logging", "shutil", "tempfile", "ssl"}


def imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path}: use absolute imports"
            names.add(node.module or "")
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def files(layer: str):
    found = sorted((APP / layer).rglob("*.py"))
    assert found
    return [pytest.param(p, id=str(p.relative_to(APP))) for p in found]


def app_layers(path: Path) -> set[str]:
    return {".".join(n.split(".")[:2]) for n in imports(path) if n.startswith("app.")}


@pytest.mark.parametrize("path", files("domain"))
def test_domain_is_pure(path):
    for name in imports(path):
        top = name.split(".")[0]
        if top == "app":
            assert name == "app.domain" or name.startswith("app.domain."), name
        else:
            assert top in sys.stdlib_module_names and top not in IO_MODULES, name


@pytest.mark.parametrize("path", files("application"))
def test_application_does_not_reach_outwards(path):
    assert app_layers(path) <= {"app.domain", "app.application"}
    outside = {"fastapi", "starlette", "sqlalchemy", "redis", "celery", "boto3", "httpx", "lxml"}
    assert not {n.split(".")[0] for n in imports(path)} & outside


@pytest.mark.parametrize("path", files("api"))
def test_routers_use_application_only(path):
    assert app_layers(path) <= {"app.api", "app.application"}
    assert not {n.split(".")[0] for n in imports(path)} & {"sqlalchemy", "redis", "celery"}


@pytest.mark.parametrize("path", files("infrastructure"))
def test_infrastructure_does_not_import_api_or_workers(path):
    assert not app_layers(path) & {"app.api", "app.workers", "app.main"}


def test_domain_has_no_float_money():
    """Floats appear in the domain only for geography."""
    for path in (APP / "domain").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            is_float = isinstance(node, ast.Constant) and isinstance(node.value, float)
            calls_float = (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                           and node.func.id == "float")
            if (is_float or calls_float) and path.name != "interlock.py":
                pytest.fail(f"{path.name}:{node.lineno} uses a float")
