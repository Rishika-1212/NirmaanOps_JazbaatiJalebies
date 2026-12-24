"""Cockpit compatibility routes backed by real application queries and commands."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.deps import NO_STORE, App, CurrentPrincipal, read, write
from app.application import cockpit_compat

router = APIRouter(tags=["cockpit"])

_NUMERIC_KEYS = frozenset({
    "value", "lat", "lng", "shortfall_inr",
    "projected_inr", "inflow_inr", "outflow_inr", "amount_inr",
})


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
async def obligations(
    app: App, principal: CurrentPrincipal, window: str = "all"
) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.obligations_view, window=window)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


read(router, "/notifications", cockpit_compat.notifications)
write(router, "POST", "/notifications/read-all", "notifications.read_all")
