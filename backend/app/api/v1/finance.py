"""Bills, reviews, cash, payment ranking and Tally exports."""

from uuid import UUID

from fastapi import APIRouter, Response, UploadFile

from app.api.deps import App, CurrentPrincipal, IdempotencyKey, envelope_for, read, respond, write
from app.application import buying, exports, money, review
from app.application.errors import forbidden, invalid
from app.application.principal import MONEY

router = APIRouter(tags=["finance"])

read(router, "/bills", buying.bills)
write(router, "POST", "/bills", "bill.create", 201)
read(router, "/bills/{bill_id}", buying.bill_detail)
write(router, "POST", "/bills/{bill_id}/approve", "bill.approve")
write(router, "POST", "/bills/{bill_id}/reject", "bill.reject")

read(router, "/risk-cases", review.cases)
read(router, "/risk-cases/{case_id}", review.case_detail)
write(router, "POST", "/risk-cases/{case_id}/decide", "risk_case.decide")
read(router, "/risk-signals", review.signals)
write(router, "POST", "/risk-signals/{signal_id}/dismiss", "risk_signal.dismiss")

read(router, "/funding-tranches", money.funding)
write(router, "POST", "/funding-tranches", "funding.create", 201)
write(router, "POST", "/funding-tranches/{funding_id}/status", "funding.set_status")
read(router, "/cash-runway", money.cash_runway)
read(router, "/payment-obligations/ranking", money.obligation_ranking)
read(router, "/payment-obligations", money.obligations)
write(router, "POST", "/payment-obligations", "obligation.create", 201)
write(router, "POST", "/payment-obligations/{obligation_id}/payments", "obligation.pay")

read(router, "/tally/exports", exports.tally_exports)
write(router, "POST", "/tally/exports", "tally.export", 201)
read(router, "/tally/exports/{export_id}", exports.tally_export)


@router.get("/tally/exports/{export_id}/file")
async def tally_file(export_id: UUID, app: App,
                     principal: CurrentPrincipal) -> Response:
    """The XML to import in Tally under Import Data > Vouchers."""
    content = await exports.download(app, principal, export_id)
    return Response(content, media_type="application/xml", headers={
        "Content-Disposition": f'attachment; filename="tally-{export_id}.xml"',
        "Cache-Control": "no-store"})


@router.post("/tally/exports/{export_id}/response")
async def tally_response(export_id: UUID, file: UploadFile, app: App,
                         principal: CurrentPrincipal, key: IdempotencyKey) -> Response:
    """Upload what Tally answered, to record which vouchers went in."""
    if principal.role not in MONEY:
        raise forbidden()
    content = await file.read(2 * 1024 * 1024 + 1)
    if len(content) > 2 * 1024 * 1024:
        raise invalid("file", "must be 2 MB or smaller")
    try:
        result = app.services.tally.parse_response(content)
    except ValueError as exc:
        raise invalid("file", str(exc)) from None
    return respond(await app.execute(envelope_for(
        app, principal, key, "tally.record_result",
        {"export_id": str(export_id), "result": result}), principal))
