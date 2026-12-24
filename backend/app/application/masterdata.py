"""Projects, sites, materials, vendors, workers, equipment and tasks."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.application.command_router import command, query
from app.application.context import Ctx, Done
from app.application.errors import invalid
from app.application.ports import Page, Row
from app.application.principal import ALL, ENGINEERS, FINANCE, MANAGERS
from app.application.schemas import (
    Gstin,
    Lat,
    Lng,
    Money,
    Name,
    PageParams,
    Percent,
    Phone,
    Qty,
    QtyOrZero,
    StateCode,
    Strict,
    Unit,
    patch_of,
)

StockUnit = Literal["kg", "m3", "m2", "m", "nos"]
Skill = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z_]{1,39}$")]


class ProjectCreate(Strict):
    name: Name
    client_name: Name | None = None
    status: Literal["ACTIVE", "CLOSED"] = "ACTIVE"


class SiteCreate(Strict):
    project_id: UUID
    name: Name
    lat: Lat | None = None
    lng: Lng | None = None
    zone: Name | None = None
    status: Literal["ACTIVE", "PAUSED", "CLOSED"] = "ACTIVE"


class MaterialCreate(Strict):
    name: Name
    unit: StockUnit
    category: Literal["CEMENT", "STEEL", "SAND", "AGGREGATE", "BRICK", "OTHER"] = "OTHER"
    # Stock units in one bag, bundle or box. Left empty until known; never guessed.
    pack_size: Qty | None = None
    pack_unit: Unit | None = None
    hsn: Annotated[str, StringConstraints(pattern=r"^[0-9]{4,8}$")] | None = None
    gst_pct: Percent = Field(default="18", validate_default=True)  # type: ignore


class VendorCreate(Strict):
    name: Name
    gstin: Gstin | None = None
    state_code: StateCode | None = None
    phone: Phone | None = None
    credit_days: Annotated[int, Field(ge=0, le=365)] = 30
    credit_stop: bool = False


class WorkerCreate(Strict):
    name: Name
    site_id: UUID | None = None
    skills: Annotated[list[Skill], Field(min_length=1, max_length=10)]
    daily_rate: Money
    zone: Name | None = None
    lat: Lat | None = None
    lng: Lng | None = None
    status: Literal["ACTIVE", "INACTIVE"] = "ACTIVE"


class EquipmentCreate(Strict):
    site_id: UUID
    type: Skill
    available: Annotated[int, Field(ge=0, le=1000)] = 1


class TaskCreate(Strict):
    site_id: UUID
    name: Name
    work_type: Name = "OTHER"
    planned_start: date
    duration_days: Qty
    gang: dict[Skill, Annotated[int, Field(ge=0, le=500)]] = {}
    materials: dict[UUID, Qty] = {}
    equipment: list[Skill] = []
    depends_on: list[UUID] = []
    deadline: date | None = None
    delay_cost_per_day: Money = Field(default="0", validate_default=True)  # type: ignore
    area_sqft: Qty | None = None
    thickness_mm: Qty | None = None
    beam_allowance_pct: Percent | None = None
    spec_id: UUID | None = None
    baseline_hours_per_unit: QtyOrZero | None = None
    status: Literal["PLANNED", "ACTIVE", "ON_HOLD", "DONE", "CANCELLED"] = "PLANNED"


class ContractRateCreate(Strict):
    vendor_id: UUID
    material_id: UUID
    contracted_rate: Money
    valid_from: date
    valid_to: date | None = None


# entity -> (singular name, create model, who may write)
MASTER: dict[str, tuple[str, type[Strict], frozenset[str]]] = {
    "projects": ("project", ProjectCreate, MANAGERS),
    "sites": ("site", SiteCreate, MANAGERS),
    "materials": ("material", MaterialCreate, MANAGERS | {"ACCOUNTANT"}),
    "vendors": ("vendor", VendorCreate, FINANCE),
    "workers": ("worker", WorkerCreate, MANAGERS),
    "site_equipment": ("equipment", EquipmentCreate, ENGINEERS),
    "tasks": ("task", TaskCreate, ENGINEERS),
    "contract_rates": ("contract_rate", ContractRateCreate, FINANCE),
}
REFERENCES = {"project_id": "projects", "site_id": "sites", "spec_id": "specs",
              "vendor_id": "vendors", "material_id": "materials"}


async def check_references(ctx: Ctx, entity: str, values: dict[str, Any],
                           own_id: UUID | None = None) -> None:
    for field, target in REFERENCES.items():
        if values.get(field) is not None:
            await ctx.ref(target, values[field])
    if entity == "vendors" and values.get("gstin") and values.get("state_code") and (
        values["gstin"][:2] != values["state_code"]
    ):
        raise invalid("state_code", "does not match the first two digits of the GSTIN")
    if entity != "tasks":
        return
    for material_id in values.get("materials") or {}:
        await ctx.ref("materials", UUID(str(material_id)))
    for task_id in values.get("depends_on") or []:
        await ctx.ref("tasks", task_id)
    if own_id is not None and values.get("depends_on"):
        await _check_no_cycle(ctx, own_id, values["depends_on"])


async def _check_no_cycle(ctx: Ctx, task_id: UUID, depends_on: list[UUID]) -> None:
    links = {t["id"]: t["depends_on"] for t in await ctx.tx.find("tasks")}
    todo, seen = list(depends_on), set()
    while todo:
        current = todo.pop()
        if current == task_id:
            raise invalid("depends_on", "would make the task wait for itself")
        if current not in seen:
            seen.add(current)
            todo += links.get(current, [])


def _register(entity: str, name: str, model: type[Strict], roles: frozenset[str]) -> None:
    patch = patch_of(model)
    update_model = type(f"{model.__name__}Update", (Strict,), {
        "__annotations__": {"id": UUID, "changes": patch}, "__module__": __name__,
    })

    @command(f"{name}.create", model, roles)
    async def create(ctx: Ctx, p: Any) -> Done:
        values = {k: getattr(p, k) for k in type(p).model_fields}
        await check_references(ctx, entity, values)
        if entity == "vendors" and values["gstin"] and not values["state_code"]:
            values["state_code"] = values["gstin"][:2]
        row = await ctx.tx.insert(entity, **values)
        await ctx.record(name, row["id"], row, site_id=_site_of(entity, row))
        return Done(row, 201)

    @command(f"{name}.update", update_model, roles)
    async def update(ctx: Ctx, p: Any) -> Done:
        before = await ctx.ref(entity, p.id, lock=True)
        changes = p.changes.changes()
        await check_references(ctx, entity, changes, p.id)
        row = await ctx.tx.update(entity, p.id, **changes)
        await ctx.record(name, p.id, row, before=before, site_id=_site_of(entity, row))
        return Done(row)

    UPDATE_MODELS[entity] = patch


UPDATE_MODELS: dict[str, type[Any]] = {}


def _site_of(entity: str, row: Row) -> UUID | None:
    return row["id"] if entity == "sites" else row.get("site_id")


for _entity, (_name, _model, _roles) in MASTER.items():
    _register(_entity, _name, _model, _roles)


@query(ALL)
async def list_master(
    ctx: Ctx, entity: str, page: PageParams, site_id: UUID | None = None,
    status: str | None = None,
) -> Page:
    where: dict[str, Any] = {"status": status}
    if entity == "sites":
        where |= ctx.scope(site_id, "id")
    elif entity == "projects" and not ctx.principal.org_wide:
        sites = await ctx.tx.find("sites", ctx.scope(column="id"))
        where["id__in"] = list({s["project_id"] for s in sites})
    elif entity in ("workers", "site_equipment", "tasks"):
        where |= ctx.scope(site_id)
    return await ctx.page(entity, where, page)


@query(ALL)
async def get_master(ctx: Ctx, entity: str, id: UUID) -> Row:
    return await ctx.ref(entity, id)
