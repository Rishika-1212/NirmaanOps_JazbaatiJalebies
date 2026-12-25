"""Role-based WhatsApp alerts, payday dispatch helpers, and payment-gateway stubs."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from uuid import UUID

RoleNotifyTarget = Literal["OWNER", "ENGINEER", "WORKER", "FINANCE", "ALL"]


@dataclass(frozen=True)
class NotificationPayload:
    org_id: UUID
    recipient_user_id: UUID
    role: str
    event_type: str
    message: str
    channel: Literal["whatsapp_cloud", "whatsapp_simulator"] = "whatsapp_simulator"


def format_payday_alert(
    *,
    worker_name: str,
    amount: Decimal,
    currency: str = "INR",
    obligation_id: str,
    payment_ref: str | None = None,
) -> str:
    ref_line = f"\nRef: {payment_ref}" if payment_ref else ""
    return (
        f"[NirmaanOps Payday] Hi {worker_name}, {currency} {amount:,.2f} has been "
        f"disbursed for obligation #{obligation_id}.{ref_line}"
    )


def format_role_alert(
    *,
    role: str,
    event_type: str,
    summary: str,
    site_name: str | None = None,
) -> str:
    site_part = f" | Site: {site_name}" if site_name else ""
    return f"[NirmaanOps {role}]{site_part} [{event_type}] {summary}"


def build_payment_intent_stub(
    *,
    provider: Literal["razorpay", "upi_intent", "manual_demo"],
    obligation_id: UUID,
    amount: Decimal,
    currency: str = "INR",
) -> dict[str, str]:
    """Scaffold for Day-1 payout / collection intents; swap for live webhook signing in prod."""
    return {
        "provider": provider,
        "obligation_id": str(obligation_id),
        "amount": f"{amount:.2f}",
        "currency": currency,
        "status": "PENDING_SETTLEMENT",
        "mode": "sandbox_stub",
    }

def build_payday_notification_job(
    *,
    org_id: UUID,
    recipient_user_id: UUID,
    worker_name: str,
    amount: Decimal,
    obligation_id: str,
    provider: Literal["razorpay", "upi_intent", "manual_demo"] = "manual_demo",
    payment_ref: str | None = None,
    currency: str = "INR",
    wa_simulator_enabled: bool = True,
) -> dict[str, object]:
    """Builds a deterministic payload for whatsapp.queue + payment audit metadata."""
    intent = build_payment_intent_stub(
        provider=provider,
        obligation_id=UUID(obligation_id),
        amount=amount,
        currency=currency,
    )
    body = format_payday_alert(
        worker_name=worker_name,
        amount=amount,
        currency=currency,
        obligation_id=obligation_id,
        payment_ref=payment_ref,
    )
    channel = "whatsapp_simulator" if wa_simulator_enabled else "whatsapp_cloud"
    return {
        "org_id": str(org_id),
        "user_id": str(recipient_user_id),
        "channel": channel,
        "body": body,
        "payment_intent": intent,
    }
