"""Checks the migrated database itself, so a new table cannot quietly skip a protection."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.infrastructure.db.models import GLOBAL_TABLES, LEDGER_TABLES, Base

pytestmark = pytest.mark.safety

TABLES = set(Base.metadata.tables)


async def names(connection: AsyncConnection, query: str) -> set[str]:
    return set((await connection.execute(text(query))).scalars())


async def test_table_counts(connection: AsyncConnection) -> None:
    existing = await names(
        connection,
        "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'",
    )
    assert existing - {"alembic_version"} == TABLES
    assert len(TABLES) == 57
    assert len(LEDGER_TABLES - {"site_expenses"}) == 17


async def test_every_tenant_table_forces_row_level_security(connection: AsyncConnection) -> None:
    protected = await names(
        connection, "SELECT relname FROM pg_class WHERE relrowsecurity AND relforcerowsecurity"
    )
    assert protected == TABLES - GLOBAL_TABLES
    isolated = await names(
        connection, "SELECT tablename FROM pg_policies WHERE policyname = 'tenant_isolation'"
    )
    assert isolated == TABLES - GLOBAL_TABLES


async def test_runtime_roles_hold_no_special_powers(connection: AsyncConnection) -> None:
    powerful = await names(
        connection,
        "SELECT rolname FROM pg_roles WHERE rolname IN "
        "('app_user', 'migration_owner', 'outbox_relay', 'auth_definer') AND (rolsuper OR rolbypassrls)",
    )
    assert powerful == set()
    owners = await names(connection, "SELECT tableowner FROM pg_tables WHERE schemaname = 'public'")
    assert owners == {"migration_owner"}


async def test_application_grants(connection: AsyncConnection) -> None:
    async def tables_with(role: str, privilege: str) -> set[str]:
        return await names(
            connection,
            "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' "
            f"AND has_any_column_privilege('{role}', oid, '{privilege}')",
        )

    assert not (await tables_with("app_user", "UPDATE")) & (LEDGER_TABLES | GLOBAL_TABLES)
    assert not (await tables_with("app_user", "INSERT")) & GLOBAL_TABLES
    for privilege in ("SELECT", "UPDATE"):
        assert await tables_with("outbox_relay", privilege) == {"outbox_events"}
    assert await tables_with("outbox_relay", "INSERT") == set()


async def test_every_choice_column_has_a_check(connection: AsyncConnection) -> None:
    expected = {
        f"ck_{table.name}_{column.name}_valid"
        for table in Base.metadata.tables.values()
        for column in table.columns
        if "choices" in column.info
    }
    existing = await names(connection, "SELECT conname FROM pg_constraint WHERE contype = 'c'")
    assert expected and expected <= existing


async def test_no_postgres_enums(connection: AsyncConnection) -> None:
    assert await names(connection, "SELECT typname FROM pg_type WHERE typtype = 'e'") == set()


def test_remaining_quantity_is_not_stored() -> None:
    assert "remaining_qty" not in Base.metadata.tables["tasks_boq"].c


def test_runtime_code_never_imports_seed() -> None:
    root = Path(__file__).parents[1] / "app"
    for path in root.rglob("*.py"):
        if "seed" in path.relative_to(root).parts:
            continue
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            imported = [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            if isinstance(node, ast.Import):
                imported = [alias.name for alias in node.names]
            assert not any(name.startswith("app.seed") for name in imported), path
