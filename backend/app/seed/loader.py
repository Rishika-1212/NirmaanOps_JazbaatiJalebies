"""Loads one organisation's data from CSV files, a JSON file or an XLSX workbook.

Each sheet is named after its table. Columns are named after table columns, except:

* ``key``         identifies the row; IDs derive from it, so loading twice updates in place
* ``<x>_key``     the key of a row in the table that ``<x>_id`` points to
* ``<x>_code``    the code of a unit or role that ``<x>_id`` points to

Dates may be relative to the day of loading: ``T``, ``T+1``, ``T-10``. Empty cells are skipped.
"""

from __future__ import annotations

import csv
import json
import re
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from sqlalchemy import Table, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.contracts import load_industry_templates, resolve_skill
from app.infrastructure.db.models import (
    GLOBAL_TABLES,
    LEDGER_TABLES,
    Base,
    InventoryEvent,
    StockBalance,
)
from app.infrastructure.db.tenant import set_tenant

Rows = list[dict[str, str]]

_NAMESPACE = uuid.UUID("6f0f3f0c-6d0b-5a52-9f0e-2f6b1d3c8a11")
_RELATIVE_DATE = re.compile(r"^T(?:([+-])(\d+))?$")


class SeedError(ValueError):
    """The input data is wrong; the message names the sheet and row."""


# ------------------------------------------------------------------------------- reading
def read_sheets(path: Path) -> dict[str, Rows]:
    if path.is_dir():
        sheets = {file.stem: _read_csv(file) for file in sorted(path.glob("*.csv"))}
    elif path.suffix == ".json":
        sheets = {
            name: [_as_text(row) for row in rows]
            for name, rows in json.loads(path.read_text("utf-8")).items()
        }
    elif path.suffix == ".xlsx":
        sheets = _read_workbook(path)
    else:
        raise SeedError(f"{path} is not a folder of CSV files, a .json file or an .xlsx file")
    if not sheets:
        raise SeedError(f"{path} contains no data")
    return sheets


def _read_csv(path: Path) -> Rows:
    with path.open(encoding="utf-8-sig", newline="") as file:
        return [_as_text(row) for row in csv.DictReader(file)]


def _read_workbook(path: Path) -> dict[str, Rows]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    sheets: dict[str, Rows] = {}
    for sheet in workbook.worksheets:
        rows = sheet.iter_rows(values_only=True)
        header = [str(cell) if cell is not None else "" for cell in next(rows, ())]
        sheets[sheet.title] = [
            _as_text(dict(zip(header, row, strict=False)))
            for row in rows
            if any(cell is not None for cell in row)
        ]
    workbook.close()
    return sheets


def _as_text(row: dict[Any, Any]) -> dict[str, str]:
    result = {}
    for name, value in row.items():
        if isinstance(value, datetime):
            value = value.date().isoformat() if value.time() == time.min else value.isoformat()
        elif isinstance(value, dict | list):
            value = json.dumps(value)
        text = "" if value is None else str(value).strip()
        if name and text:
            result[str(name)] = text
    return result


# ------------------------------------------------------------------------------- loading
class SeedLoader:
    def __init__(self, connection: AsyncConnection, contracts_dir: Path, today: date) -> None:
        self._connection = connection
        self._contracts_dir = contracts_dir
        self._today = today
        self._codes: dict[str, dict[str, uuid.UUID]] = {}
        self._keys: dict[str, set[str]] = {}
        self._org_id = uuid.UUID(int=0)

    async def load(self, sheets: dict[str, Rows]) -> dict[str, int]:
        """Loads every sheet inside the caller's transaction and returns row counts."""
        tables = Base.metadata.tables
        unknown = sorted(name for name in sheets if name not in tables or name in GLOBAL_TABLES)
        if unknown:
            raise SeedError(f"these sheets do not match a table that can be loaded: {', '.join(unknown)}")

        organizations = sheets.get("organizations", [])
        if len(organizations) != 1:
            raise SeedError("the organizations sheet must have exactly one row")
        if organizations[0].get("is_sandbox", "").lower() != "true":
            raise SeedError("the organization must have is_sandbox = true")

        self._org_id = uuid.uuid5(_NAMESPACE, organizations[0].get("key", ""))
        await set_tenant(self._connection, self._org_id)
        for name in GLOBAL_TABLES:
            table = tables[name]
            rows = await self._connection.execute(select(table.c.code, table.c.id))
            self._codes[name] = {code: row_id for code, row_id in rows}
        self._keys = {name: {row.get("key", "") for row in rows} for name, rows in sheets.items()}

        counts = {}
        for table in Base.metadata.sorted_tables:
            if table.name in sheets:
                for number, row in enumerate(sheets[table.name], start=2):
                    await self._save(table, self._convert(table, row, number))
                counts[table.name] = len(sheets[table.name])
        await self._rebuild_balances()
        return counts

    def _row_id(self, table: str, key: str) -> uuid.UUID:
        return self._org_id if table == "organizations" else uuid.uuid5(self._org_id, f"{table}:{key}")

    def _convert(self, table: Table, row: dict[str, str], number: int) -> dict[str, Any]:
        where = f"{table.name} row {number}"
        key = row.get("key")
        if not key:
            raise SeedError(f"{where}: key is empty")
        values: dict[str, Any] = {"id": self._row_id(table.name, key)}
        if "org_id" in table.c:
            values["org_id"] = self._org_id
        if "external_key" in table.c:
            values["external_key"] = key
        for name, text in row.items():
            if name == "key":
                continue
            try:
                column, value = self._cell(table, name, text)
            except (ArithmeticError, LookupError, ValueError) as exc:
                raise SeedError(f"{where}, column {name}: {exc}") from exc
            values[column] = value
        return values

    def _cell(self, table: Table, name: str, text: str) -> tuple[str, Any]:
        if name in table.c:
            return name, self._parse(table, name, text)
        stem, _, kind = name.rpartition("_")
        # site_key fills site_id; approved_by_key fills approved_by.
        column = next((table.c[n] for n in (f"{stem}_id", stem) if n in table.c), None)
        if column is None:
            raise SeedError("no such column")
        if kind == "key" and "ref" in column.info:
            target = column.info["ref"]
            if text not in self._keys.get(target, set()):
                raise SeedError(f"{text!r} is not a key in the {target} sheet")
            return column.name, self._row_id(target, text)
        if kind == "code":
            for foreign_key in column.foreign_keys:
                codes = self._codes.get(foreign_key.column.table.name)
                if codes is not None:
                    if text not in codes:
                        raise SeedError(f"unknown code {text!r}")
                    return column.name, codes[text]
        raise SeedError("no such column")

    def _parse(self, table: Table, name: str, text: str) -> Any:
        if name == "skill_code":
            skill = resolve_skill(text, self._contracts_dir)
            if skill is None:
                raise SeedError(f"unknown skill {text!r}")
            return skill
        if name == "industry_template" and text not in load_industry_templates(self._contracts_dir):
            raise SeedError(f"unknown template {text!r}")

        kind = table.c[name].type.python_type
        if kind is bool:
            if text.lower() not in {"true", "false"}:
                raise SeedError("must be true or false")
            return text.lower() == "true"
        if kind is date:
            return self._parse_date(text)
        if kind is datetime:
            if _RELATIVE_DATE.match(text):
                return datetime.combine(self._parse_date(text), time.min, UTC)
            return datetime.fromisoformat(text)
        if kind is Decimal:
            return Decimal(text)
        if kind is int:
            return int(text)
        if kind is dict:
            return json.loads(text)
        return text

    def _parse_date(self, text: str) -> date:
        match = _RELATIVE_DATE.match(text)
        if match is None:
            return date.fromisoformat(text)
        sign, days = match.groups()
        offset = timedelta(days=int(days or 0))
        return self._today - offset if sign == "-" else self._today + offset

    async def _save(self, table: Table, values: dict[str, Any]) -> None:
        statement = insert(table).values(values)
        changes = {name: value for name, value in values.items() if name not in {"id", "org_id"}}
        if table.name in LEDGER_TABLES or not changes:
            statement = statement.on_conflict_do_nothing(index_elements=["id"])
        else:
            statement = statement.on_conflict_do_update(index_elements=["id"], set_=changes)
        await self._connection.execute(statement)

    async def _rebuild_balances(self) -> None:
        totals = await self._connection.execute(
            select(
                InventoryEvent.site_id,
                InventoryEvent.material_id,
                func.sum(InventoryEvent.qty_delta_base),
            ).group_by(InventoryEvent.site_id, InventoryEvent.material_id)
        )
        for site_id, material_id, quantity in totals.all():
            statement = insert(StockBalance).values(
                org_id=self._org_id, site_id=site_id, material_id=material_id, book_qty_base=quantity
            )
            await self._connection.execute(
                statement.on_conflict_do_update(
                    index_elements=["org_id", "site_id", "material_id"],
                    set_={"book_qty_base": quantity, "updated_at": func.now()},
                )
            )
