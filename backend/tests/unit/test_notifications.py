from decimal import Decimal
from uuid import UUID

from app.application.notifications import (
    build_payday_notification_job,
    build_payment_intent_stub,
    format_payday_alert,
    format_role_alert,
)


def test_format_payday_alert_includes_amount_and_ref():
    msg = format_payday_alert(
        worker_name="Ramesh",
        amount=Decimal("1250.50"),
        obligation_id="11111111-1111-1111-1111-111111111111",
        payment_ref="UTR-998877",
    )
    assert "Ramesh" in msg
    assert "1,250.50" in msg
    assert "UTR-998877" in msg


def test_format_role_alert_includes_site():
    msg = format_role_alert(
        role="ENGINEER",
        event_type="EVIDENCE_REVIEW",
        summary="Slab photo flagged for re-upload",
        site_name="Kalyan-Site-2",
    )
    assert "[NirmaanOps ENGINEER]" in msg
    assert "Kalyan-Site-2" in msg


def test_build_payday_notification_job_switches_channel():
    oid = "22222222-2222-2222-2222-222222222222"
    uid = UUID("33333333-3333-3333-3333-333333333333")
    org = UUID("44444444-4444-4444-4444-444444444444")

    sim_job = build_payday_notification_job(
        org_id=org,
        recipient_user_id=uid,
        worker_name="Suresh",
        amount=Decimal("500"),
        obligation_id=oid,
        provider="upi_intent",
        wa_simulator_enabled=True,
    )
    assert sim_job["channel"] == "whatsapp_simulator"
    assert sim_job["payment_intent"]["provider"] == "upi_intent"

    prod_job = build_payday_notification_job(
        org_id=org,
        recipient_user_id=uid,
        worker_name="Suresh",
        amount=Decimal("500"),
        obligation_id=oid,
        wa_simulator_enabled=False,
    )
    assert prod_job["channel"] == "whatsapp_cloud"


def test_payment_intent_stub_formats_decimal():
    stub = build_payment_intent_stub(
        provider="razorpay",
        obligation_id=UUID("55555555-5555-5555-5555-555555555555"),
        amount=Decimal("900"),
    )
    assert stub["amount"] == "900.00"
    assert stub["status"] == "PENDING_SETTLEMENT"