"""Bulk import with a preview.

Sheets load in dependency order. ``external_key`` is the row's own name in the file, and it is
remembered, so importing a corrected file on day 2 updates the same records instead of adding new
ones. A file with any error saves nothing.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.application.command_router import Application, Outcome, command, query
from app.application.context import Ctx, Done
from app.application.engineering import SpecCreate
from app.application.errors import AppError, conflict, forbidden, invalid
from app.application.masterdata import (
    EquipmentCreate,
    MaterialCreate,
    ProjectCreate,
    SiteCreate,
    TaskCreate,
    VendorCreate,
    WorkerCreate,
)
from app.application.ports import Row
from app.application.principal import Principal
from app.application.schemas import CommandEnvelope, Money, Qty, Strict, Unit
from app.application.stock import StockWriter, stock_qty
from app.domain.common import DomainError, plain
from app.domain.inventory import EventType

OWNER = frozenset({"OWNER"})
MAX_BYTES = 10 * 1024 * 1024

# Used when the file has no "skill_synonyms" sheet. Rows in that sheet are added on top.
DEFAULT_SKILL_SYNONYMS = json.loads("""{
  "mason": ["mistri", "mistry", "raj mistri", "rajmistri", "gavandi", "bricklayer",
            "राजमिस्त्री", "मिस्त्री", "गवंडी"],
  "helper": ["labour", "labor", "mazdoor", "majdur", "majoor", "beldar", "coolie", "unskilled",
             "मज़दूर", "मजदूर", "मजूर", "हेल्पर"],
  "bar_bender": ["fitter", "steel fitter", "rebar fitter", "sariya mistri", "bar bender",
                 "barbender", "फिटर", "बार बेंडर"],
  "carpenter": ["shuttering carpenter", "shuttering", "formwork", "badhai", "sutar",
                "बढ़ई", "सुतार"],
  "plumber": ["nal mistri", "प्लंबर"],
  "electrician": ["bijli mistri", "wireman", "इलेक्ट्रीशियन", "इलेक्ट्रिशियन"],
  "painter": ["rang mistri", "पेंटर", "रंगारी"],
  "tile_setter": ["tile mistri", "tiler", "tiles fitter", "फरशी मिस्त्री"],
  "operator": ["machine operator", "mixer operator", "jcb operator", "ऑपरेटर"],
  "welder": ["welding", "वेल्डर"]
}""")


class OpeningStock(Strict):
    site_id: UUID
    material_id: UUID
    qty: Qty
    unit: Unit


class FundingRow(Strict):
    project_id: UUID
    amount: Money
    expected_on: date


@dataclass(frozen=True, slots=True)
class Sheet:
    entity: str
    model: type[Strict]
    refs: dict[str, str] = field(default_factory=dict)  # column -> sheet it points to
    defaults: tuple[str, ...] = ()  # filled in when blank, and flagged as assumed


# In load order: a sheet only refers to sheets above it (tasks may also refer to other tasks).
SHEETS: dict[str, Sheet] = {
    "projects": Sheet("projects", ProjectCreate),
    "sites": Sheet("sites", SiteCreate, {"project_key": "projects"}),
    "materials": Sheet("materials", MaterialCreate, defaults=("gst_pct",)),
    "vendors": Sheet("vendors", VendorCreate, defaults=("credit_days",)),
    "workers": Sheet("workers", WorkerCreate, {"site_key": "sites"}),
    "equipment": Sheet("site_equipment", EquipmentCreate, {"site_key": "sites"}),
    "tasks": Sheet("tasks", TaskCreate, {"site_key": "sites"}, ("delay_cost_per_day",)),
    "specs": Sheet("specs", SpecCreate),
    "funding": Sheet("funding_tranches", FundingRow, {"project_key": "projects"}),
    "opening_stock": Sheet("stock_ledger", OpeningStock, {
        "site_key": "sites", "material_key": "materials"}),
}
NUMBER_OR_PHONE = re.compile(r"[+-]?[0-9][0-9.]*")


def template_columns() -> dict[str, list[str]]:
    out = {}
    for name, sheet in SHEETS.items():
        replaced = {ref.replace("_key", "_id"): ref for ref in sheet.refs}
        out[name] = ["external_key"] + [
            replaced.get(f, f) for f in sheet.model.model_fields if f not in ("spec_id", "scope_id")
        ]
    out["skill_synonyms"] = ["skill", "synonym"]
    return out


@dataclass(slots=True)
class Plan:
    creates: list[tuple[str, UUID, Row]] = field(default_factory=list)
    updates: list[tuple[str, UUID, Row]] = field(default_factory=list)
    opening: list[Row] = field(default_factory=list)
    keys: dict[str, dict[str, UUID]] = field(default_factory=dict)
    new_keys: list[tuple[str, str, UUID]] = field(default_factory=list)
    errors: list[Row] = field(default_factory=list)
    questions: list[Row] = field(default_factory=list)
    assumed: list[Row] = field(default_factory=list)
    skipped: int = 0

    def report(self) -> Row:
        counts: dict[str, Row] = {}
        for kind, items in (("create", self.creates), ("update", self.updates)):
            for sheet, _, _ in items:
                counts.setdefault(sheet, {"create": 0, "update": 0})[kind] += 1
        if self.opening:
            counts["opening_stock"] = {"create": len(self.opening), "update": 0}
        return {"ok": not self.errors, "counts": counts, "errors": self.errors[:500],
                "error_count": len(self.errors), "questions": self.questions,
                "assumed_defaults": self.assumed, "unchanged": self.skipped}


def _split(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def _skills(sheets: dict[str, list[Row]]) -> Callable[[str], str]:
    lookup = {s.casefold(): skill for skill, names in DEFAULT_SKILL_SYNONYMS.items()
              for s in (skill, skill.replace("_", " "), *names)}
    for row in sheets.get("skill_synonyms", []):
        skill = str(row.get("skill") or "").strip().casefold().replace(" ", "_")
        if re.fullmatch(r"[a-z][a-z_]{1,39}", skill) and row.get("synonym"):
            lookup[str(row["synonym"]).strip().casefold()] = skill
            lookup.setdefault(skill, skill)

    def resolve(name: str) -> str:
        found = lookup.get(" ".join(name.casefold().split()))
        if found is None:
            raise ValueError(f'unknown skill "{name}"; add it to the skill_synonyms sheet')
        return found

    return resolve


async def build_plan(ctx: Ctx, sheets: dict[str, list[Row]]) -> Plan:
    plan = Plan(keys={name: {} for name in SHEETS})
    for saved in await ctx.tx.find("import_keys"):
        plan.keys.setdefault(saved["entity"], {})[saved["external_key"]] = saved["record_id"]
    for name in sheets:
        if name not in SHEETS and name != "skill_synonyms":
            plan.errors.append(_error(name, 0, "sheet", "unknown sheet"))
    resolve_skill = _skills(sheets)
    # Ids are given to every row first, so rows can refer to each other in any order.
    known = {name: set(keys) for name, keys in plan.keys.items()}
    for name in SHEETS:
        seen: set[str] = set()
        for number, row in enumerate(sheets.get(name, []), start=2):
            key = str(row.get("external_key") or "").strip()
            if not key and name != "opening_stock":
                plan.errors.append(_error(name, number, "external_key", "is needed"))
            elif key and key in seen:
                plan.errors.append(_error(name, number, "external_key", f'"{key}" is repeated'))
            elif key and key not in plan.keys[name]:
                plan.keys[name][key] = uuid4()
                if name != "opening_stock":
                    plan.new_keys.append((name, key, plan.keys[name][key]))
            seen.add(key)

    for name, sheet in SHEETS.items():
        for number, row in enumerate(sheets.get(name, []), start=2):
            try:
                await _plan_row(ctx, plan, name, sheet, row, number, known[name], resolve_skill)
            except ValidationError as exc:
                plan.errors += [_error(name, number, ".".join(str(p) for p in e["loc"]) or "row",
                                       e["msg"]) for e in exc.errors()]
            except (ValueError, DomainError) as exc:
                plan.errors.append(_error(name, number, "row", str(exc)))
            except AppError as exc:
                plan.errors.append(_error(name, number, "row", exc.message))
    _check_cycles(plan)
    return plan


def _error(sheet: str, row: int, column: str, issue: str) -> Row:
    return {"sheet": sheet, "row": row, "field": column, "issue": issue}


async def _plan_row(
    ctx: Ctx, plan: Plan, name: str, sheet: Sheet, raw: Row, number: int, known: set[str],
    resolve_skill: Callable[[str], str],
) -> None:
    row: Row = {}
    for column, value in raw.items():
        text = str(value).strip() if value is not None else ""
        if text and text[0] in "=+-@\t\r" and not NUMBER_OR_PHONE.fullmatch(text):
            raise ValueError(f"{column}: formulas and text starting with {text[0]} are refused")
        if text and column != "external_key":
            row[column] = text
    key = str(raw.get("external_key") or "").strip()

    def lookup(target: str, value: str) -> UUID:
        if value not in plan.keys[target]:
            raise ValueError(f'"{value}" is not in the {target} sheet')
        return plan.keys[target][value]

    for column, target in sheet.refs.items():
        if column in row:
            row[column.replace("_key", "_id")] = lookup(target, row.pop(column))
    if "skills" in row:
        row["skills"] = sorted({resolve_skill(s) for s in _split(row["skills"])})
    if "gang" in row:
        row["gang"] = {resolve_skill(k): int(v) for k, v in _pairs(row["gang"])}
    if name == "tasks":
        if "materials" in row:
            row["materials"] = {lookup("materials", k): v for k, v in _pairs(row["materials"])}
        if "equipment" in row:
            row["equipment"] = [e.lower().replace(" ", "_") for e in _split(row["equipment"])]
        if "depends_on" in row:
            row["depends_on"] = [lookup("tasks", k) for k in _split(row["depends_on"])]
    if name == "equipment" and "type" in row:
        row["type"] = row["type"].lower().replace(" ", "_")

    if name in ("specs", "funding") and key in known:
        plan.skipped += 1  # versions and money are changed in the app, not by a re-import
        return
    if name == "opening_stock":
        await _plan_opening(ctx, plan, sheet, row, number)
        return
    if not key:
        return
    record_id = plan.keys[name][key]
    if key in known:
        current = await ctx.tx.get(sheet.entity, record_id)
        if current is None:
            raise ValueError("the earlier record no longer exists")
        merged = {k: current[k] for k in sheet.model.model_fields} | row
        values = _values(sheet.model.model_validate(_strings(merged)))
        changed = {k: v for k, v in values.items() if k in row and not _same(v, current[k])}
        if changed:
            if "assumed_defaults" in current:
                changed["assumed_defaults"] = [a for a in current["assumed_defaults"]
                                               if a not in row]
            plan.updates.append((name, record_id, changed))
        else:
            plan.skipped += 1
        return
    values = _values(sheet.model.model_validate(row))
    if sheet.defaults:
        assumed = [d for d in sheet.defaults if d not in row]
        values["assumed_defaults"] = assumed
        plan.assumed += [{"sheet": name, "row": number, "field": d, "value": plain(values[d])}
                         for d in assumed]
    if name == "materials" and values["category"] == "CEMENT" and values["pack_size"] is None:
        plan.questions.append({"sheet": name, "row": number, "field": "pack_size",
                               "question": f"How many kg are in one bag of {values['name']}?"})
    plan.creates.append((name, record_id, values))


def _same(new: Any, old: Any) -> bool:
    """Compare by value, so 2.5 in a file is not a change from a stored 2.50."""
    if isinstance(new, Decimal) and old is not None:
        return new == Decimal(str(old))
    if isinstance(new, dict) and isinstance(old, dict):
        theirs = {str(k): v for k, v in old.items()}
        return {str(k) for k in new} == set(theirs) and all(
            _same(v, theirs[str(k)]) for k, v in new.items())
    return bool(plain(new) == plain(old))


def _pairs(value: str) -> list[tuple[str, str]]:
    out = []
    for part in _split(value):
        key, colon, amount = part.rpartition(":")
        if not colon or not key.strip() or not amount.strip():
            raise ValueError(f'"{part}" should look like name:quantity')
        out.append((key.strip(), amount.strip()))
    return out


def _values(model: Strict) -> Row:
    return {k: getattr(model, k) for k in type(model).model_fields}


def _strings(row: Row) -> Row:
    return {k: v for k, v in row.items() if v is not None}


async def _plan_opening(ctx: Ctx, plan: Plan, sheet: Sheet, row: Row, number: int) -> None:
    """Opening stock is set once per site and material. Later changes need a physical count."""
    p = sheet.model.model_validate(row)
    assert isinstance(p, OpeningStock)
    material = next((v for n, i, v in plan.creates if n == "materials" and i == p.material_id),
                    None) or await ctx.tx.get("materials", p.material_id)
    assert material is not None
    changed = next((v for n, i, v in plan.updates if n == "materials" and i == p.material_id), {})
    material = {**material, **changed}
    qty = stock_qty(p.qty, p.unit, material)
    if any((o["site_id"], o["material_id"]) == (p.site_id, p.material_id) for o in plan.opening):
        raise ValueError("this site and material already have an opening row in the file")
    before = await ctx.tx.find("stock_ledger", {
        "event_type": "OPENING", "site_id": p.site_id, "material_id": p.material_id})
    if before:
        if before[0]["qty"] != qty:
            raise ValueError("opening stock is already set; use a stock count to correct it")
        plan.skipped += 1
        return
    plan.opening.append({"site_id": p.site_id, "material_id": p.material_id, "qty": qty})


def _check_cycles(plan: Plan) -> None:
    links = {i: v["depends_on"] for n, i, v in [*plan.creates, *plan.updates]
             if n == "tasks" and "depends_on" in v}
    done: set[UUID] = set()

    def visit(node: UUID, path: set[UUID]) -> bool:
        if node in path:
            return True
        if node in done:
            return False
        looped = any(visit(n, path | {node}) for n in links.get(node, []))
        done.add(node)
        return looped

    if any(visit(node, set()) for node in links):
        plan.errors.append(_error("tasks", 0, "depends_on", "some tasks wait for each other"))


# ---- commands

class PreviewSave(Strict):
    filename: str
    sheets: dict[str, list[dict[str, Any]]]


class ImportRef(Strict):
    import_id: UUID


@command("import.preview", PreviewSave, OWNER)
async def preview(ctx: Ctx, p: PreviewSave) -> Done:
    report = (await build_plan(ctx, p.sheets)).report()
    job = await ctx.tx.insert("import_jobs", filename=p.filename, sheets=p.sheets, report=report,
                              created_by=ctx.principal.user_id)
    await ctx.record("import_job", job["id"], {"status": "PREVIEWED", "ok": report["ok"]})
    return Done(_view(job), 201)


@command("import.commit", ImportRef, OWNER)
async def commit(ctx: Ctx, p: ImportRef) -> Done:
    """Plan again from the saved file, since data may have changed after the preview."""
    job = await ctx.ref("import_jobs", p.import_id, lock=True)
    if job["status"] != "PREVIEWED":
        raise conflict("ALREADY_IMPORTED", "This file was already imported.")
    await ctx.tx.get("orgs", ctx.principal.org_id, lock=True)  # one import at a time
    plan = await build_plan(ctx, job["sheets"])
    if plan.errors:
        raise AppError(422, "IMPORT_HAS_ERRORS", "Fix the file and upload it again.",
                       "error.import.has_errors", [
                           {"field": f"{e['sheet']} row {e['row']} {e['field']}",
                            "issue": e["issue"]} for e in plan.errors[:50]])
    settings = await ctx.settings()
    for name, record_id, values in plan.creates:
        entity = SHEETS[name].entity
        if name == "specs":
            values = {
                **values, "scope_id": ctx.principal.org_id, "version": 1,
                "wastage_min_pct": values["wastage_min_pct"] or settings["wastage_min_pct"],
                "wastage_max_pct": values["wastage_max_pct"] or settings["wastage_max_pct"],
                "created_by": ctx.principal.user_id}
        row = await ctx.tx.insert(entity, id=record_id, **values)
        await ctx.record(name.rstrip("s"), record_id, row, site_id=row.get("site_id"))
    for name, record_id, values in plan.updates:
        entity = SHEETS[name].entity
        before = await ctx.tx.get(entity, record_id, lock=True)
        row = await ctx.tx.update(entity, record_id, **values)
        await ctx.record(name.rstrip("s"), record_id, row, before=before,
                         site_id=row.get("site_id"))
    for entity, key, record_id in plan.new_keys:
        await ctx.tx.insert("import_keys", entity=entity, external_key=key, record_id=record_id)
    writer = await StockWriter.lock(ctx, [(o["site_id"], o["material_id"]) for o in plan.opening])
    for o in plan.opening:
        # The owner is declaring what is there, so opening stock starts as verified.
        event_id = await writer.post(EventType.OPENING, o["qty"], o["site_id"], o["material_id"],
                                     verified=True, ref_type="import_job", ref_id=p.import_id)
        await ctx.record("stock_event", event_id, o, site_id=o["site_id"])
    after = await ctx.tx.update("import_jobs", p.import_id, status="COMMITTED",
                                report=plan.report())
    await ctx.record("import_job", p.import_id, {"status": "COMMITTED"})
    return Done(_view(after))


def _view(job: Row) -> Row:
    return {k: v for k, v in job.items() if k != "sheets"}


@query(OWNER)
async def import_job(ctx: Ctx, import_id: UUID) -> Row:
    return _view(await ctx.ref("import_jobs", import_id))


async def upload(app: Application, principal: Principal, filename: str, content: bytes,
                 key: str) -> Outcome:
    if principal.role not in OWNER:
        raise forbidden()
    if len(content) > MAX_BYTES:
        raise invalid("file", "must be 10 MB or smaller")
    try:
        sheets = app.services.workbooks.parse(filename, content)
    except ValueError as exc:
        raise invalid("file", str(exc)) from None
    return await app.execute(CommandEnvelope(
        command="import.preview", org_id=principal.org_id, actor_id=principal.user_id,
        trigger_src="import", idempotency_key=key, occurred_at=app.clock(),
        payload={"filename": filename[:200], "sheets": sheets}), principal)
