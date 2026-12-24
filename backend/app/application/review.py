"""Signals and cases. Wording passes the guard, so a check never reads as an accusation."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from app.application.command_router import command, query
from app.application.context import Ctx, Done
from app.application.errors import conflict, not_found
from app.application.ports import Page, Row
from app.application.principal import ENGINEERS, FINANCE
from app.application.schemas import PageParams, Strict, Text
from app.domain.risk import Signal, guard_wording, priority

REVIEWERS = ENGINEERS | FINANCE


class CaseDecision(Strict):
    case_id: UUID
    outcome: Literal["RESOLVED", "DISMISSED"]
    note: Text


class SignalRef(Strict):
    signal_id: UUID
    note: Text


async def raise_signal(
    ctx: Ctx, *, type: str, severity: str, key: str, dedupe_key: str, message: str,
    facts: dict[str, Any], site_id: UUID | None, financial: bool = False,
) -> Row | None:
    """Add a signal once and regroup its case. Safe to call again for the same finding."""
    guard_wording(message)
    if not await ctx.tx.try_lock(f"signal:{ctx.principal.org_id}:{key}"):
        raise conflict("REQUEST_IN_PROGRESS", "This record is being checked. Please try again.")
    if await ctx.tx.count("risk_signals", {"dedupe_key": dedupe_key}):
        return None
    signal = await ctx.tx.insert(
        "risk_signals", type=type, severity=severity, correlation_key=key, dedupe_key=dedupe_key,
        message=message, facts=facts, site_id=site_id, financial=financial,
    )
    await correlate(ctx, key)
    await ctx.record("risk_signal", signal["id"], signal, site_id=site_id, event="risk.signal")
    return signal


async def correlate(ctx: Ctx, key: str) -> None:
    """Put every open signal with this key into one case and recompute its priority."""
    signals = await ctx.tx.find("risk_signals", {"correlation_key": key, "status": "OPEN"})
    cases = await ctx.tx.find("risk_cases", {"correlation_key": key, "status": "OPEN"}, lock=True)
    if not signals:
        for case in cases:
            await ctx.tx.update("risk_cases", case["id"], status="RESOLVED", decided_at=ctx.now)
        return
    level = priority([Signal(s["type"], s["severity"], key) for s in signals])
    kinds = sorted({s["type"] for s in signals})
    summary = guard_wording(f"{len(signals)} to review: {', '.join(kinds)}")
    if cases:
        case = await ctx.tx.update("risk_cases", cases[0]["id"], priority=level, summary=summary)
    else:
        case = await ctx.tx.insert(
            "risk_cases", correlation_key=key, priority=level, summary=summary,
            site_id=signals[0]["site_id"],
        )
    for signal in signals:
        if signal["case_id"] != case["id"]:
            await ctx.tx.update("risk_signals", signal["id"], case_id=case["id"])


@command("risk_case.decide", CaseDecision, REVIEWERS)
async def decide_case(ctx: Ctx, p: CaseDecision) -> Done:
    guard_wording(p.note)
    before = await ctx.ref("risk_cases", p.case_id, lock=True)
    if before["status"] != "OPEN":
        raise conflict("ALREADY_DECIDED", "This case was already decided.")
    for signal in await ctx.tx.find("risk_signals", {"case_id": p.case_id, "status": "OPEN"}):
        await ctx.tx.update("risk_signals", signal["id"], status=p.outcome)
    after = await ctx.tx.update(
        "risk_cases", p.case_id, status=p.outcome, decided_by=ctx.principal.user_id,
        decided_at=ctx.now, decision_note=p.note,
    )
    await ctx.record("risk_case", p.case_id, after, before=before, site_id=before["site_id"])
    return Done(after)


@command("risk_signal.dismiss", SignalRef, REVIEWERS)
async def dismiss_signal(ctx: Ctx, p: SignalRef) -> Done:
    guard_wording(p.note)
    before = await ctx.ref("risk_signals", p.signal_id, lock=True)
    if before["status"] != "OPEN":
        raise conflict("ALREADY_DECIDED", "This signal was already decided.")
    after = await ctx.tx.update("risk_signals", p.signal_id, status="DISMISSED")
    await correlate(ctx, before["correlation_key"])
    await ctx.record("risk_signal", p.signal_id, {**after, "note": p.note}, before=before,
                     site_id=before["site_id"])
    return Done(after)


@query(REVIEWERS)
async def cases(ctx: Ctx, page: PageParams, site_id: UUID | None = None,
                status: str | None = "OPEN", priority: str | None = None) -> Page:
    return await ctx.page(
        "risk_cases", {**ctx.scope(site_id), "status": status, "priority": priority}, page
    )


@query(REVIEWERS)
async def case_detail(ctx: Ctx, case_id: UUID) -> Row:
    case = await ctx.ref("risk_cases", case_id)
    if case["site_id"] is None and not ctx.principal.org_wide:
        raise not_found("Case")
    return {**case, "signals": await ctx.tx.find("risk_signals", {"case_id": case_id})}


@query(REVIEWERS)
async def signals(ctx: Ctx, page: PageParams, site_id: UUID | None = None,
                  status: str | None = "OPEN", type: str | None = None) -> Page:
    return await ctx.page("risk_signals",
                          {**ctx.scope(site_id), "status": status, "type": type}, page)
