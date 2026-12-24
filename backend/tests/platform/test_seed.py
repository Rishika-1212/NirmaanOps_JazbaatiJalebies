from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.config import Settings
from app.seed import __main__ as seed_cli
from app.seed.loader import SeedError, SeedLoader, read_sheets
from tests.platform.conftest import DEMO_DATA, WORK_DATE, scalar


@pytest.fixture
def loader(connection: AsyncConnection, settings: Settings) -> SeedLoader:
    return SeedLoader(connection, settings.contracts_dir, WORK_DATE)


@pytest.mark.scenario
async def test_demo_story(connection: AsyncConnection, loader: SeedLoader) -> None:
    """Site B: 15 bags in stock, about 30 needed for tomorrow's column, 40 on order."""
    sheets = read_sheets(DEMO_DATA)
    counts = await loader.load(sheets)
    assert counts["workers"] == 100
    assert counts["sites"] == 3

    stock = await scalar(
        connection,
        "SELECT v.stock_qty_base FROM v_site_material_stock v JOIN sites s ON s.id = v.site_id "
        "JOIN materials m ON m.id = v.material_id WHERE s.code = 'B' AND m.code = 'CEMENT'",
    )
    needed = await scalar(
        connection,
        "SELECT r.remaining_qty * c.qty_per_unit FROM tasks_boq t "
        "JOIN v_task_remaining_qty r ON r.task_id = t.id "
        "JOIN spec_material_coefficients c ON c.spec_version_id = t.spec_version_id "
        "JOIN materials m ON m.id = c.material_id "
        "WHERE t.code = 'B-COL-01' AND m.code = 'CEMENT' AND t.planned_start = CAST(:day AS date) + 1",
        day=WORK_DATE,
    )
    ordered = await scalar(connection, "SELECT sum(ordered_qty) FROM purchase_order_lines")
    assert (stock, round(needed), ordered) == (Decimal(15), 30, Decimal(40))

    # Balances agree with the ledger, and loading again changes nothing.
    assert await loader.load(sheets) == counts
    assert await scalar(connection, "SELECT count(*) FROM workers") == 100
    differences = await scalar(
        connection,
        "SELECT count(*) FROM stock_balances b JOIN v_site_material_stock v "
        "USING (site_id, material_id) WHERE b.book_qty_base <> v.stock_qty_base",
    )
    assert differences == 0


async def test_reload_updates_changed_rows(connection: AsyncConnection, loader: SeedLoader) -> None:
    sheets = read_sheets(DEMO_DATA)
    await loader.load(sheets)
    sheets["workers"][0]["daily_wage"] = "999"
    await loader.load(sheets)
    wage = await scalar(connection, "SELECT daily_wage FROM workers WHERE external_key = 'w001'")
    assert wage == Decimal(999)


def test_json_and_xlsx_read_the_same_as_csv(tmp_path: Path) -> None:
    sheets = read_sheets(DEMO_DATA)
    (tmp_path / "demo.json").write_text(json.dumps(sheets), "utf-8")
    workbook = Workbook()
    workbook.remove(workbook.active)
    for name, rows in sheets.items():
        sheet = workbook.create_sheet(name)
        header = list(dict.fromkeys(column for row in rows for column in row))
        sheet.append(header)
        for row in rows:
            sheet.append([row.get(column) for column in header])
    workbook.save(tmp_path / "demo.xlsx")
    assert read_sheets(tmp_path / "demo.json") == sheets
    assert read_sheets(tmp_path / "demo.xlsx") == sheets


@pytest.mark.parametrize(
    ("sheet", "column", "value", "message"),
    [
        ("workers", "skill_code", "astronaut", "workers row 2, column skill_code: unknown skill"),
        ("sites", "project_key", "nowhere", "sites row 2, column project_key"),
        ("tasks_boq", "planned_qty", "lots", "tasks_boq row 2, column planned_qty"),
        ("sites", "colour", "red", "no such column"),
        ("organizations", "is_sandbox", "false", "is_sandbox"),
    ],
)
async def test_bad_data_names_the_row(
    loader: SeedLoader, sheet: str, column: str, value: str, message: str
) -> None:
    sheets = read_sheets(DEMO_DATA)
    sheets[sheet][0][column] = value
    with pytest.raises(SeedError, match=message):
        await loader.load(sheets)


@pytest.mark.safety
async def test_seeding_is_blocked_in_production(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    production = settings.model_copy(update={"app_env": "production"})
    monkeypatch.setattr(seed_cli, "get_settings", lambda: production)
    with pytest.raises(SeedError, match="blocked"):
        await seed_cli.run(DEMO_DATA)
