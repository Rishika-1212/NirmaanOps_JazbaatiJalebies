"""Dashboard, brief, feed, guide, help bot, audit trail and live invariants."""

from typing import Annotated

from fastapi import APIRouter
from pydantic import StringConstraints

from app.api.deps import App, CurrentPrincipal, read
from app.application import cockpit_compat, insights, invariants
from app.application.schemas import Strict

router = APIRouter(tags=["overview"])

read(router, "/dashboard/summary", insights.dashboard)
read(router, "/briefs/today", insights.brief_today)
read(router, "/feed/threads", insights.feed)
read(router, "/guide/checklist", insights.checklist)
read(router, "/audit-events", insights.audit_events)
read(router, "/health/invariants", invariants.check_invariants)
# Frontend contract alias used by cockpit header pill
read(router, "/invariants", cockpit_compat.invariants_report)


class HelpRequest(Strict):
    question: Annotated[str, StringConstraints(min_length=1, max_length=1000)]
    locale: Annotated[str, StringConstraints(min_length=2, max_length=16)] = "en"


@router.post("/help/ask")
async def help_ask(body: HelpRequest, app: App, principal: CurrentPrincipal) -> dict[str, object]:
    """Read-only navigation & how-to helper grounded strictly in routes_catalog.json."""
    ai = app.services.ai
    helper = getattr(ai, "help", None)
    if callable(helper):
        raw = helper(body.question, language=body.locale, role=principal.role)
        return {
            **raw,
            "question": body.question,
            "answer": raw.get("text", ""),
            "links": [
                {"label": p["label"], "href": p["path"]}
                for p in raw.get("pills", [])
                if isinstance(p, dict) and "label" in p and "path" in p
            ],
        }
    fallback = "Use the sidebar navigation to open the requested screen."
    return {"text": fallback, "pills": [], "grounded_in": [], "question": body.question, "answer": fallback, "links": []}
