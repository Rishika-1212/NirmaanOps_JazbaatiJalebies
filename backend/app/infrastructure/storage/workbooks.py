"""Read .xlsx, .csv, .json and .zip imports into plain rows of text."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from pathlib import PurePosixPath
from typing import Any

from openpyxl import Workbook, load_workbook

MAX_UNPACKED = 50 * 1024 * 1024
MAX_FILES = 50
MAX_ROWS = 20_000
Sheets = dict[str, list[dict[str, Any]]]


def _name(value: str) -> str:
    return value.strip().lower().replace(" ", "_")


def _cell(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    return str(value)


def _rows(table: Sequence[Sequence[Any]]) -> list[dict[str, Any]]:
    if not table:
        return []
    header = [_name(str(h)) if h is not None else "" for h in table[0]]
    out = []
    for raw in table[1:]:
        row = {h: _cell(v) for h, v in zip(header, raw, strict=False) if h}
        if any(v not in (None, "") for v in row.values()):
            out.append(row)
    if len(out) > MAX_ROWS:
        raise ValueError(f"has more than {MAX_ROWS} rows in one sheet")
    return out


def _check_zip(content: bytes) -> None:
    """Refuse archives built to unpack into something huge. An .xlsx is also a zip."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        if sum(i.file_size for i in archive.infolist()) > MAX_UNPACKED:
            raise ValueError("is too large when unpacked")


class Workbooks:
    def parse(self, filename: str, content: bytes) -> Sheets:
        try:
            return self._parse(filename, content, nested=False)
        except (zipfile.BadZipFile, KeyError, UnicodeDecodeError, csv.Error,
                json.JSONDecodeError):
            raise ValueError("could not be read; check that it is not damaged") from None

    def _parse(self, filename: str, content: bytes, nested: bool) -> Sheets:
        path = PurePosixPath(filename.replace("\\", "/"))
        kind = path.suffix.lower()
        if kind == ".xlsx":
            _check_zip(content)
            # Formulas stay as text such as "=A1", so the importer can refuse them.
            book = load_workbook(io.BytesIO(content), read_only=True, data_only=False)
            try:
                return {_name(s.title): _rows([
                    r for r, _ in zip(s.iter_rows(values_only=True), range(MAX_ROWS + 2),
                                      strict=False)]) for s in book.worksheets}
            finally:
                book.close()
        if kind == ".csv":
            table = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
            return {_name(path.stem): _rows(table)}
        if kind == ".json":
            data = json.loads(content.decode("utf-8-sig"), parse_float=str, parse_int=str)
            if not isinstance(data, dict) or not all(
                isinstance(rows, list) and all(isinstance(r, dict) for r in rows)
                for rows in data.values()
            ):
                raise ValueError("should be an object of sheet names, each with a list of rows")
            return {_name(k): [{_name(c): _json_cell(v) for c, v in r.items()} for r in rows]
                    for k, rows in data.items()}
        if kind == ".zip" and not nested:
            _check_zip(content)
            merged: Sheets = {}
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                files = [i for i in archive.infolist() if not i.is_dir()
                         and not i.filename.startswith("__MACOSX/")]
                if len(files) > MAX_FILES:
                    raise ValueError(f"has more than {MAX_FILES} files")
                for info in files:
                    for name, rows in self._parse(info.filename, archive.read(info), True).items():
                        merged.setdefault(name, []).extend(rows)
            return merged
        raise ValueError("should be .xlsx, .csv, .json or .zip")

    def template(self, sheets: Mapping[str, Sequence[str]]) -> bytes:
        book = Workbook()
        book.remove(book.worksheets[0])
        for name, columns in sheets.items():
            book.create_sheet(name).append(list(columns))
        out = io.BytesIO()
        book.save(out)
        return out.getvalue()


def _json_cell(value: Any) -> str | None:
    """JSON files may use lists and objects where a spreadsheet uses "a, b" and "a:1, b:2"."""
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{k}:{v}" for k, v in value.items())
    return _cell(value)
