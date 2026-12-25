"""Users, preferences and organisation settings."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import Field

from app.application.command_router import command, query
from app.application.context import DEFAULT_ASSUMPTIONS, DEFAULT_PREFERENCES, Ctx, Done
from app.application.errors import conflict, invalid, not_found
from app.application.ports import Page
from app.application.principal import ALL, FIELD_ROLES, MONEY, ORG_WIDE_ROLES
from app.application.schemas import (
    DecimalStr,
    Email,
    Money,
    Name,
    PageParams,
    Patch,
    Percent,
    Phone,
    Role,
    StateCode,
    Strict,
)
from app.domain.common import plain

OWNER = frozenset({"OWNER"})
ENROLMENT_TTL = timedelta(hours=24)


class UserCreate(Strict):
    full_name: Name
    phone: Phone
    role: Role
    site_scope_ids: Annotated[list[UUID], Field(max_length=200)] = []
    email: Email | None = None


class UserRef(Strict):
    user_id: UUID


class PreferencesPatch(Patch):
    language: Literal["mr", "hi", "en", "hinglish"] = Field(default=None)  # type: ignore
    voice_replies: bool = Field(default=None)  # type: ignore
    high_contrast: bool = Field(default=None)  # type: ignore
    priority_mode: Literal["deadline", "cash", "cost"] = Field(default=None)  # type: ignore
    theme: Literal["light", "dark"] = Field(default=None)  # type: ignore
    accent: Literal["coral", "emerald", "amber", "slate"] = Field(default=None)  # type: ignore
    locale: Literal["en", "mr", "hi"] = Field(default=None)  # type: ignore
    auto_speak: bool = Field(default=None)  # type: ignore
    hands_free: bool = Field(default=None)  # type: ignore
    vad_threshold: Decimal = Field(default=None, ge=Decimal("0"), le=Decimal("1"))  # type: ignore
    voice_speed: Decimal = Field(default=None, ge=Decimal("0.7"), le=Decimal("1.4"))  # type: ignore


class AssumptionsPatch(Patch):
    ot_multiplier: Annotated[DecimalStr, Field(ge=1, le=2, decimal_places=2)] = Field(
        default=None)  # type: ignore
    payroll_cycle: Literal["WEEKLY", "FORTNIGHTLY", "MONTHLY"] = Field(
        default=None)  # type: ignore
    payroll_day: int = Field(default=None, ge=1, le=31, strict=True)  # type: ignore
    petty_cash_threshold: Money = Field(default=None)  # type: ignore
    split_bill_threshold: Money = Field(default=None)  # type: ignore
    opening_cash: Money = Field(default=None)  # type: ignore
    road_factor: Annotated[DecimalStr, Field(ge=1, le=5, decimal_places=2)] = Field(
        default=None)  # type: ignore
    max_travel_km: Annotated[DecimalStr, Field(gt=0, le=500, decimal_places=1)] = Field(
        default=None)  # type: ignore
    wastage_min_pct: Percent = Field(default=None)  # type: ignore
    wastage_max_pct: Percent = Field(default=None)  # type: ignore
    partial_pay_pct: Percent = Field(default=None)  # type: ignore


class TallyMap(Strict):
    company_name: Name
    company_state_code: StateCode
    purchase_ledger: Name
    input_cgst_ledger: Name
    input_sgst_ledger: Name
    input_igst_ledger: Name
    round_off_ledger: Name
    vendor_ledgers: Annotated[dict[UUID, Name], Field(max_length=5000)] = {}
    material_ledgers: Annotated[dict[UUID, Name], Field(max_length=5000)] = {}


async def _new_enrolment(ctx: Ctx, user_id: UUID) -> dict[str, Any]:
    """Issue a code and cancel any earlier one."""
    for old in await ctx.tx.find("enrolments", {"user_id": user_id, "used_at": None}):
        await ctx.tx.update("enrolments", old["id"], used_at=ctx.now)
    enrolment_id, expires_at = uuid4(), ctx.now + ENROLMENT_TTL
    code = ctx.services.codes.enrolment(ctx.principal.org_id, enrolment_id)
    await ctx.tx.insert(
        "enrolments", id=enrolment_id, user_id=user_id, expires_at=expires_at,
        code_hash=ctx.services.codes.digest(code),
    )
    return {"id": enrolment_id, "expires_at": expires_at}


def _show_code(ctx: Ctx, body: Any) -> Any:
    enrolment = body["enrolment"]
    code = ctx.services.codes.enrolment(ctx.principal.org_id, UUID(enrolment["id"]))
    return {**body, "enrolment": {**enrolment, "qr_payload": code}}


def _user_view(
    user: dict[str, Any], *, site_map: dict[UUID, str] | None = None, **extra: Any
) -> dict[str, Any]:
    keys = ("id", "full_name", "role", "site_scope_ids", "status")
    phone = str(user.get("phone") or "")
    phone_last4 = phone[-4:] if len(phone) >= 4 else None
    enrolled = bool(user.get("secret_hash")) or user.get("status") == "ACTIVE"
    enrolled_at = (user.get("updated_at") or user.get("created_at")) if enrolled else None
    out: dict[str, Any] = {
        **{k: user[k] for k in keys},
        "phone_last4": phone_last4,
        "phone_enrolled": enrolled,
        "enrolled_at": enrolled_at,
        **extra,
    }
    if site_map is not None:
        scope = user.get("site_scope_ids") or []
        out["site_names"] = [site_map[sid] for sid in scope if sid in site_map]
    return out


@command("user.create", UserCreate, OWNER, finish=_show_code)
async def create_user(ctx: Ctx, p: UserCreate) -> Done:
    scope = sorted(set(p.site_scope_ids))
    if p.role in ORG_WIDE_ROLES and scope:
        raise invalid("site_scope_ids", f"{p.role} sees every site; leave this empty")
    if p.role not in ORG_WIDE_ROLES and not scope:
        raise invalid("site_scope_ids", f"{p.role} needs at least one site")
    if p.role in FIELD_ROLES and p.email is not None:
        raise invalid("email", "is only used for cockpit roles")
    for site_id in scope:
        await ctx.ref("sites", site_id)
    values = {"full_name": p.full_name, "email": p.email, "role": p.role, "site_scope_ids": scope,
              "updated_at": ctx.now}
    existing = await ctx.tx.find("users", {"phone": p.phone}, lock=True)
    if existing and existing[0]["status"] != "INVITED":
        raise conflict("USER_EXISTS", "This phone number is already in use.")
    if existing:
        user = await ctx.tx.update("users", existing[0]["id"], **values)
    else:
        user = await ctx.tx.insert("users", phone=p.phone, status="INVITED", **values)
    enrolment = await _new_enrolment(ctx, user["id"])
    await ctx.record("user", user["id"], _user_view(user),
                     before=_user_view(existing[0]) if existing else None)
    return Done(_user_view(user, enrolment=enrolment), 200 if existing else 201)


@command("user.reset_access", UserRef, OWNER, finish=_show_code)
async def reset_access(ctx: Ctx, p: UserRef) -> Done:
    """For a forgotten PIN or lost phone: log the person out everywhere and issue a new code."""
    user = await ctx.tx.get("users", p.user_id, lock=True)
    if user is None:
        raise not_found("User")
    if user["id"] == ctx.principal.user_id:
        raise conflict("CANNOT_RESET_SELF", "Another owner must reset your access.")
    for session in await ctx.tx.find("auth_sessions", {"user_id": user["id"], "revoked_at": None}):
        await ctx.tx.update("auth_sessions", session["id"], revoked_at=ctx.now,
                            revoke_reason="ACCESS_RESET")
    after = await ctx.tx.update("users", user["id"], status="INVITED", secret_hash=None,
                                failed_attempts=0, locked_until=None, updated_at=ctx.now)
    enrolment = await _new_enrolment(ctx, user["id"])
    await ctx.record("user", user["id"], _user_view(after), before=_user_view(user))
    return Done(_user_view(after, enrolment=enrolment))


@command("preferences.update", PreferencesPatch, ALL)
async def update_preferences(ctx: Ctx, p: PreferencesPatch) -> Done:
    assert ctx.principal.user_id is not None
    user = await ctx.tx.get("users", ctx.principal.user_id, lock=True)
    assert user is not None
    changes = p.changes()
    for _k in ("vad_threshold", "voice_speed"):
        if _k in changes and changes[_k] is not None:
            changes[_k] = format(Decimal(str(changes[_k])), "f")
    if "locale" in changes and "language" not in changes:
        changes["language"] = changes["locale"]
    elif "language" in changes and "locale" not in changes:
        changes["locale"] = "hi" if changes["language"] == "hinglish" else changes["language"]
    if "auto_speak" in changes and "voice_replies" not in changes:
        changes["voice_replies"] = changes["auto_speak"]
    elif "voice_replies" in changes and "auto_speak" not in changes:
        changes["auto_speak"] = changes["voice_replies"]
    before = {**DEFAULT_PREFERENCES, **user["preferences"]}
    after = {**before, **changes}
    await ctx.tx.update("users", user["id"], preferences=after)
    clean_before = {k: v for k, v in before.items() if k != "read_notice_ids"}
    clean_after = {k: v for k, v in after.items() if k != "read_notice_ids"}
    await ctx.record("user_preferences", user["id"], clean_after, before=clean_before)
    return Done(clean_after)


@command("settings.assumptions.update", AssumptionsPatch, OWNER)
async def update_assumptions(ctx: Ctx, p: AssumptionsPatch) -> Done:
    await ctx.tx.get("orgs", ctx.principal.org_id, lock=True)
    before = await ctx.settings()
    after = {**before, **plain(p.changes())}
    last_day = 31 if after["payroll_cycle"] == "MONTHLY" else 7
    if after["payroll_day"] > last_day:
        raise invalid("payroll_day",
                      f"must be 1 to {last_day} when payroll_cycle is {after['payroll_cycle']}")
    if Decimal(after["wastage_min_pct"]) > Decimal(after["wastage_max_pct"]):
        raise invalid("wastage_min_pct", "must not be greater than wastage_max_pct")
    await ctx.tx.update(
        "orgs", ctx.principal.org_id, payroll_cycle=after["payroll_cycle"],
        payroll_day=after["payroll_day"], assumptions={k: after[k] for k in DEFAULT_ASSUMPTIONS},
    )
    await ctx.record("org_assumptions", ctx.principal.org_id, after, before=before)
    return Done(after)


@command("settings.tally_map.replace", TallyMap, MONEY)
async def replace_tally_map(ctx: Ctx, p: TallyMap) -> Done:
    for entity, ids in (("vendors", p.vendor_ledgers), ("materials", p.material_ledgers)):
        if ids and await ctx.tx.count(entity, {"id__in": list(ids)}) != len(ids):
            raise not_found(entity.rstrip("s").capitalize())
    org = await ctx.tx.get("orgs", ctx.principal.org_id, lock=True)
    after = p.model_dump(mode="json")
    await ctx.tx.update("orgs", ctx.principal.org_id, tally_map=after)
    await ctx.record("org_tally_map", ctx.principal.org_id, after,
                     before=org["tally_map"] if org else None)
    return Done(after)


@query(ALL)
async def preferences(ctx: Ctx) -> dict[str, Any]:
    assert ctx.principal.user_id is not None
    user = await ctx.tx.get("users", ctx.principal.user_id)
    merged = {**DEFAULT_PREFERENCES, **(user["preferences"] if user else {})}
    out = {k: v for k, v in merged.items() if k != "read_notice_ids"}
    for _k in ("vad_threshold", "voice_speed"):
        if _k in out and out[_k] is not None:
            out[_k] = format(Decimal(str(out[_k])), "f")
    return out


@query(OWNER | {"PROJECT_MANAGER"})
async def list_users(ctx: Ctx, page: PageParams) -> Page:
    found = await ctx.page("users", {}, page)
    sites = await ctx.tx.find("sites", {})
    site_map = {s["id"]: str(s["name"]) for s in sites}
    return Page([_user_view(u, site_map=site_map) for u in found.items], found.next_cursor)


@query(OWNER | {"PROJECT_MANAGER", "ACCOUNTANT"})
async def assumptions(ctx: Ctx) -> dict[str, Any]:
    return await ctx.settings()
