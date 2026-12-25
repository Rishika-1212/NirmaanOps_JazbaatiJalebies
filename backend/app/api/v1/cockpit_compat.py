"""Cockpit compatibility routes backed by real application queries and commands."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.deps import NO_STORE, App, CurrentPrincipal, Paging, read, write
from app.application import cockpit_compat
from app.application.schemas import Strict

router = APIRouter(tags=["cockpit"])

_NUMERIC_KEYS = frozenset({
    "value", "lat", "lng", "shortfall_inr",
    "projected_inr", "inflow_inr", "outflow_inr", "amount_inr",
    "quantity", "factor", "min", "max", "step", "saved_value", "default_value",
    "book", "verified", "in_transit", "daily_rate", "progress_percent",
})


class _AssumptionPreviewBody(Strict):
    values: dict[str, Any] = {}


def _to_json_numbers(node: Any) -> Any:
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for k, v in node.items():
            if k in _NUMERIC_KEYS and isinstance(v, str):
                try:
                    out[k] = float(v)
                except ValueError:
                    out[k] = v
            else:
                out[k] = _to_json_numbers(v)
        return out
    if isinstance(node, list):
        return [_to_json_numbers(x) for x in node]
    return node


@router.get("/replay")
async def replay_state(request: Request, _principal: CurrentPrincipal) -> dict[str, object]:
    mode = str(getattr(request.app.state.settings, "ai_mode", "")).lower()
    active = mode == "replay"
    return {
        "active": active,
        "label": "Replay mode (no live AI key)" if active else None,
    }


@router.get("/overview")
async def overview(app: App, principal: CurrentPrincipal) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.overview)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/cash/runway")
async def cash_runway(app: App, principal: CurrentPrincipal, days: int = 14) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.cash_runway_view, days=days)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/obligations")
async def obligations(app: App, principal: CurrentPrincipal, window: str = "all") -> JSONResponse:
    data = await app.query(principal, cockpit_compat.obligations_view, window=window)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/ledger")
async def ledger(app: App, principal: CurrentPrincipal, page: Paging, site_id: UUID | None = None) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.ledger_view, page=page, site_id=site_id)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/units")
async def units(app: App, principal: CurrentPrincipal) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.units_list)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/assumptions")
async def assumptions(app: App, principal: CurrentPrincipal) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.assumptions_view)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.post("/assumptions/preview")
async def assumptions_preview(_body: _AssumptionPreviewBody, _principal: CurrentPrincipal) -> JSONResponse:
    return JSONResponse({"effects": []}, headers=NO_STORE)


@router.get("/workforce")
async def workforce(app: App, principal: CurrentPrincipal) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.workforce_view)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/stock")
async def stock(app: App, principal: CurrentPrincipal, site_id: UUID | None = None) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.stock_list_view, site_id=site_id)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/sites/{site_id}")
async def site_detail(site_id: UUID, app: App, principal: CurrentPrincipal) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.site_detail_view, site_id=site_id)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/cases")
async def cases(app: App, principal: CurrentPrincipal, page: Paging, state: str = "active") -> JSONResponse:
    data = await app.query(principal, cockpit_compat.cases_view, page=page, state=state)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/procurement")
async def procurement(app: App, principal: CurrentPrincipal) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.procurement_view)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/tally/preflight")
async def tally_preflight(app: App, principal: CurrentPrincipal) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.tally_preflight_view)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/tally/ledger-map")
async def tally_ledger_map(app: App, principal: CurrentPrincipal) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.tally_ledger_map_view)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/voice/feed")
async def voice_feed(app: App, principal: CurrentPrincipal, window: str = "all") -> JSONResponse:
    data = await app.query(principal, cockpit_compat.voice_feed_view, window=window)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/audit")
async def audit(app: App, principal: CurrentPrincipal, page: Paging) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.audit_view, page=page)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.get("/ripple/catalogue")
async def ripple_catalogue(_principal: CurrentPrincipal) -> JSONResponse:
    return JSONResponse({"presets": [], "primitives": []}, headers=NO_STORE)


@router.get("/ripple/commits")
async def ripple_commits(_principal: CurrentPrincipal) -> JSONResponse:
    return JSONResponse([], headers=NO_STORE)


read(router, "/notifications", cockpit_compat.notifications)
write(router, "POST", "/notifications/read-all", "notifications.read_all")
