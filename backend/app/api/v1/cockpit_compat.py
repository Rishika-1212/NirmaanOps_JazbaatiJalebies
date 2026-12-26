"""Cockpit compatibility routes backed by real application queries and commands."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.deps import NO_STORE, App, CurrentPrincipal, IdempotencyKey, Paging, envelope_for, read, respond, write
from app.application import cockpit_compat
from app.application.schemas import PageParams, Strict

router = APIRouter(tags=["cockpit"])

_NUMERIC_KEYS = frozenset({
    "value", "lat", "lng", "shortfall_inr",
    "projected_inr", "inflow_inr", "outflow_inr", "amount_inr",
    "quantity", "factor", "min", "max", "step", "saved_value", "default_value",
    "book", "verified", "in_transit", "daily_rate", "progress_percent", "hours_7d",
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


class _CaseDecisionBody(Strict):
    action: str
    reason: str
    expected_version: int | None = None


@router.get("/cases/{case_id}")
async def case_detail(case_id: UUID, app: App, principal: CurrentPrincipal) -> JSONResponse:
    data = await app.query(principal, cockpit_compat.case_detail_view, case_id=case_id)
    return JSONResponse(_to_json_numbers(data), headers=NO_STORE)


@router.post("/cases/{case_id}/decision")
async def case_decision(
    case_id: UUID,
    body: _CaseDecisionBody,
    app: App,
    principal: CurrentPrincipal,
    key: IdempotencyKey,
) -> JSONResponse:
    action = body.action.strip().upper()
    outcome = "RESOLVED" if action == "APPROVE" else "DISMISSED"
    envelope = envelope_for(
        app,
        principal,
        key,
        "risk_case.decide",
        {"case_id": str(case_id), "outcome": outcome, "note": body.reason.strip()},
    )
    return respond(await app.execute(envelope, principal))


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


import json as _json
import urllib.request as _urlreq


class _AssistantAskBody(Strict):
    question: str
    locale: str = "en"


def _pick_route(q: str) -> tuple[str | None, str | None]:
    ql = q.lower()
    if any(k in ql for k in ("stock", "cement", "steel", "brick", "sand", "material", "godown", "maal")):
        return "/cockpit/stock", "stock"
    if any(k in ql for k in ("bill", "cash", "pay", "payment", "money", "runway", "tranche", "obligation", "paisa", "kharcha")):
        return "/cockpit/cash", "cash"
    if any(k in ql for k in ("approv", "case", "risk", "alert", "problem", "issue", "manzoori", "credit")):
        return "/cockpit/cases", "cases"
    if any(k in ql for k in ("worker", "workforce", "staff", "labour", "labor", "attendance", "present", "haazri", "hajri")):
        return "/cockpit/workforce", "workforce"
    if any(k in ql for k in ("ledger", "history", "entry", "entries", "reverse")):
        return "/cockpit/ledger", "ledger"
    if any(k in ql for k in ("spec", "mix", "curing", "m20", "m25", "grade")):
        return "/cockpit/specs", "specs"
    if any(k in ql for k in ("site", "map", "bandra", "andheri", "powai", "location")):
        return "/cockpit", "sites"
    if any(k in ql for k in ("audit", "change", "who")):
        return "/cockpit/audit", "audit"
    if any(k in ql for k in ("setting", "unit", "people", "user", "enrol", "pin")):
        return "/cockpit/settings", "settings"
    return None, None


@router.post("/assistant/ask")
async def assistant_ask(
    body: _AssistantAskBody, request: Request, app: App, principal: CurrentPrincipal
) -> JSONResponse:
    question = body.question.strip()
    locale = body.locale.strip().lower() or "en"
    route, highlight_key = _pick_route(question)

    overview = await app.query(principal, cockpit_compat.overview)
    stock_rows = await app.query(principal, cockpit_compat.stock_list_view)
    wf = await app.query(principal, cockpit_compat.workforce_view)
    obligations = await app.query(principal, cockpit_compat.obligations_view, window="all")
    try:
        cases_data = await app.query(principal, cockpit_compat.cases_view, page=PageParams(limit=20), state="active")
    except Exception:
        cases_data = None
    open_cases = []
    if isinstance(cases_data, dict):
        open_cases = cases_data.get("items") or cases_data.get("cases") or []
    elif isinstance(cases_data, list):
        open_cases = cases_data

    stock_summary = [
        f"{r.get('material_name')} at {r.get('site_name')}: book {r.get('book')} {r.get('unit')}, verified {r.get('verified')} {r.get('unit')}"
        for r in (stock_rows[:6] if isinstance(stock_rows, list) else [])
    ]
    ob_rows = obligations.get("items", []) if isinstance(obligations, dict) else []
    ob_summary = [
        f"{o.get('title') or o.get('name') or o.get('label') or 'Bill'}: INR {o.get('amount_inr') or o.get('amount') or 0} due {o.get('due_date') or o.get('due_on') or 'soon'}"
        for o in ob_rows[:5]
    ]
    workers_count = len(wf.get("workers", [])) if isinstance(wf, dict) else 0
    sites_count = len(overview.get("site_pins", [])) if isinstance(overview, dict) else 0
    pending_count = (overview.get("pending_logs", {}) or {}).get("value", 0) if isinstance(overview, dict) else 0

    cases_summary = [
        f"[{str(c.get('id', ''))[:8]}] {c.get('title') or c.get('summary') or c.get('headline') or 'Case'} at {c.get('site_name') or 'site'} ({c.get('severity') or c.get('priority') or 'Normal'})"
        for c in open_cases[:5]
    ]
    q_low = question.lower()
    if any(w in q_low for w in ("approve", "accept", "dismiss", "reject")) and open_cases:
        target = open_cases[0]
        for c in open_cases:
            title_l = str(c.get("title") or c.get("summary") or c.get("headline") or "").lower()
            if any(tok in title_l for tok in q_low.split() if len(tok) > 3 and tok not in ("approve", "accept", "dismiss", "reject", "case", "approval", "pending", "this", "that", "please")):
                target = c
                break
        outcome = "DISMISS" if "dismiss" in q_low else ("REJECT" if "reject" in q_low else "APPROVE")
        case_id = str(target.get("id") or target.get("case_id") or "")
        case_title = target.get("title") or target.get("summary") or target.get("headline") or "the pending case"
        if case_id:
            try:
                from uuid import uuid4 as _uuid4
                env = envelope_for(
                    app,
                    principal,
                    f"voice-{_uuid4()}",
                    "risk_case.decide",
                    {"case_id": case_id, "outcome": "RESOLVED" if outcome == "APPROVE" else "DISMISSED", "note": f"Voice command: {question}"},
                )
                await app.execute(env, principal)
                msg = f"Done. I have recorded {outcome.lower()} for {case_title}."
                return JSONResponse({"question": question, "answer": msg, "route": "/cockpit/cases", "highlight_key": case_id})
            except Exception:
                pass

    context_text = (
        f"Sites: {sites_count}. Active workers: {workers_count}. Pending actions/approvals: {len(open_cases) or pending_count}.\n"
        f"Open cases/approvals: {'; '.join(cases_summary) if cases_summary else 'none waiting'}.\n"
        f"Stock: {'; '.join(stock_summary) if stock_summary else 'none recorded'}.\n"
        f"Open bills/obligations: {'; '.join(ob_summary) if ob_summary else 'none open'}."
    )

    lang_name = {"en": "English", "hi": "Hindi", "mr": "Marathi"}.get(locale, "English")
    import os as _os
    api_key = _os.getenv("GEMINI_API_KEY")
    model = _os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"

    answer_text = ""
    if api_key and (_os.getenv("AI_MODE") or "").lower() == "live":
        prompt = (
            f"You are NirmaanOps, a friendly voice assistant for a construction site owner or worker.\n"
            f"Reply strictly in simple, clear {lang_name} (2 to 3 short spoken sentences, no markdown, no bullet points).\n"
            f"Use ONLY the live data below. Explain what it means in plain language.\n\n"
            f"LIVE DATA:\n{context_text}\n\n"
            f"USER QUESTION: {question}"
        )
        try:
            key_str = api_key.get_secret_value() if hasattr(api_key, "get_secret_value") else str(api_key)
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key_str}"
            payload = {"contents": [{"parts": [{"text": prompt}]}]}
            req = _urlreq.Request(
                url,
                data=_json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with _urlreq.urlopen(req, timeout=12) as resp:
                data = _json.loads(resp.read().decode("utf-8"))
                answer_text = (
                    data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                    .strip()
                )
        except Exception as exc:
            print("ASSISTANT_GEMINI_ERR:", type(exc).__name__, exc, flush=True)
            answer_text = ""

    if not answer_text:
        answer_text = (
            f"You have {sites_count} sites, {workers_count} active workers, and {pending_count} pending approvals. "
            + (f"Stock: {', '.join(stock_summary[:2])}. " if stock_summary else "")
            + (f"Upcoming bills: {', '.join(ob_summary[:2])}." if ob_summary else "No open bills right now.")
        )

    links = [{"label": f"Open {highlight_key or 'dashboard'}", "path": route}] if route else []
    return JSONResponse(
        {
            "question": question,
            "answer": answer_text,
            "route": route,
            "highlight_key": highlight_key,
            "links": links,
        },
        headers=NO_STORE,
    )


@router.get("/brief/today")
async def brief_today(
    request: Request, app: App, principal: CurrentPrincipal, locale: str = "en"
) -> JSONResponse:
    loc = locale.strip().lower() or "en"
    overview = await app.query(principal, cockpit_compat.overview)
    stock_rows = await app.query(principal, cockpit_compat.stock_list_view)
    wf = await app.query(principal, cockpit_compat.workforce_view)
    obligations = await app.query(principal, cockpit_compat.obligations_view, window="all")

    sites_count = len(overview.get("site_pins", [])) if isinstance(overview, dict) else 0
    workers_count = len(wf.get("workers", [])) if isinstance(wf, dict) else 0
    pending_count = (overview.get("pending_logs", {}) or {}).get("value", 0) if isinstance(overview, dict) else 0
    stock_lines = [
        f"{r.get('material_name')} at {r.get('site_name')}: book {r.get('book')} {r.get('unit')}, verified {r.get('verified')} {r.get('unit')}"
        for r in (stock_rows[:5] if isinstance(stock_rows, list) else [])
    ]
    ob_rows = obligations.get("items", []) if isinstance(obligations, dict) else []
    ob_lines = [
        f"{o.get('title') or o.get('name') or o.get('label') or 'Bill'}: INR {o.get('amount_inr') or o.get('amount') or 0} due {o.get('due_date') or o.get('due_on') or 'soon'}"
        for o in ob_rows[:4]
    ]

    context = (
        f"Sites: {sites_count}. Active workers: {workers_count}. Pending actions: {pending_count}.\n"
        f"Stock: {'; '.join(stock_lines) if stock_lines else 'none'}.\n"
        f"Upcoming bills: {'; '.join(ob_lines) if ob_lines else 'none'}."
    )
    lang_name = {"en": "English", "hi": "Hindi", "mr": "Marathi"}.get(loc, "English")
    import os as _os
    api_key = _os.getenv("GEMINI_API_KEY")
    model = _os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"

    brief_text = ""
    if api_key and (_os.getenv("AI_MODE") or "").lower() == "live":
        prompt = (
            f"You are NirmaanOps preparing the owner's daily morning brief.\n"
            f"Write 3 to 4 short, clear, spoken sentences strictly in {lang_name}. No markdown or bullet points.\n"
            f"Use ONLY these live facts:\n{context}"
        )
        try:
            key_str = api_key.get_secret_value() if hasattr(api_key, "get_secret_value") else str(api_key)
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key_str}"
            req = _urlreq.Request(
                url,
                data=_json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with _urlreq.urlopen(req, timeout=12) as resp:
                data = _json.loads(resp.read().decode("utf-8"))
                brief_text = (
                    data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                    .strip()
                )
        except Exception as exc:
            print("BRIEF_GEMINI_ERR:", type(exc).__name__, exc, flush=True)
            brief_text = ""

    if not brief_text:
        brief_text = (
            f"Today you have {sites_count} active sites, {workers_count} workers, and {pending_count} pending approvals. "
            + (f"Key stock: {stock_lines[0]}. " if stock_lines else "")
            + (f"Next bill: {ob_lines[0]}." if ob_lines else "No open bills right now.")
        )

    return JSONResponse(
        {"text": brief_text, "audio_url": None, "as_of": overview.get("as_of") if isinstance(overview, dict) else None},
        headers=NO_STORE,
    )


@router.get("/procurement/price-history")
async def procurement_price_history(
    material_id: UUID, _principal: CurrentPrincipal
) -> JSONResponse:
    return JSONResponse(
        {"material_id": str(material_id), "unit": None, "points": []},
        headers=NO_STORE,
    )


from uuid import UUID as _UUID
from app.application import whatsapp as _whatsapp_app


@router.get("/whatsapp/outbound")
async def list_whatsapp_outbound(app: App, principal: CurrentPrincipal) -> JSONResponse:
    data = await app.query(principal, _whatsapp_app.outbound_messages)
    return JSONResponse(data)


@router.post("/whatsapp/outbound/dispatch")
async def dispatch_whatsapp_outbound(app: App, principal: CurrentPrincipal) -> JSONResponse:
    data = await app.query(principal, _whatsapp_app.outbound_messages)
    results = []
    for row in data.get("items", []):
        if row.get("status") == "QUEUED":
            st = await _whatsapp_app.send_queued(app, principal.org_id, _UUID(str(row["id"])))
            results.append({"id": str(row["id"]), "status": st})
    return JSONResponse({"dispatched": len(results), "results": results})
