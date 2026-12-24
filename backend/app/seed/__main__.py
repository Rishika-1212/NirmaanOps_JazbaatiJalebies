"""python -m app.seed --demo [--path FOLDER_OR_FILE]"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.core.config import get_settings
from app.infrastructure.db.tenant import Database
from app.seed.loader import SeedError, SeedLoader, read_sheets

DEMO_DATA = Path(__file__).parent / "data" / "demo"


async def run(path: Path) -> dict[str, int]:
    settings = get_settings()
    if settings.is_production:
        raise SeedError("seeding is blocked when APP_ENV=production")
    sheets = read_sheets(path)
    timezone = ZoneInfo(sheets.get("organizations", [{}])[0].get("timezone", "Asia/Kolkata"))
    database = Database(settings)
    try:
        async with database.engine.begin() as connection:
            loader = SeedLoader(connection, settings.contracts_dir, datetime.now(timezone).date())
            return await loader.load(sheets)
    finally:
        await database.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.seed", description=__doc__)
    parser.add_argument("--demo", action="store_true", required=True, help="confirm loading sandbox data")
    parser.add_argument(
        "--path", type=Path, default=DEMO_DATA, help="CSV folder, .json or .xlsx (default: demo data)"
    )
    arguments = parser.parse_args()
    try:
        counts = asyncio.run(run(arguments.path))
    except SeedError as error:
        print(f"Seed failed, nothing was saved: {error}", file=sys.stderr)
        return 1
    for table, count in counts.items():
        print(f"{table:32}{count:>5}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
