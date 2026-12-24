"""Who is asking, what they may do, and which fields they may see."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from app.domain.common import plain

FIELD_ROLES = frozenset({"SUPERVISOR", "STOREKEEPER"})
COCKPIT_ROLES = frozenset({"OWNER", "PROJECT_MANAGER", "ENGINEER", "ACCOUNTANT"})
SYSTEM = "SYSTEM"  # background jobs; never assigned to a person
ORG_WIDE_ROLES = frozenset({"OWNER", "ACCOUNTANT", SYSTEM})
FINANCIAL_ROLES = COCKPIT_ROLES | {SYSTEM}

ALL = FIELD_ROLES | COCKPIT_ROLES | {SYSTEM}
MANAGERS = frozenset({"OWNER", "PROJECT_MANAGER", SYSTEM})
ENGINEERS = MANAGERS | {"ENGINEER"}
FINANCE = frozenset({"OWNER", "PROJECT_MANAGER", "ACCOUNTANT", SYSTEM})
MONEY = frozenset({"OWNER", "ACCOUNTANT", SYSTEM})
STORE = ENGINEERS | FIELD_ROLES
SITE = ENGINEERS | {"SUPERVISOR"}

# Removed from every response to a supervisor or storekeeper, at any depth.
FINANCIAL_FIELDS = frozenset({
    "rate", "daily_rate", "contracted_rate", "amount", "total", "subtotal", "tax", "cgst", "sgst",
    "igst", "gst_amount", "labour_cost", "net_payable", "advance_recovery", "delay_cost_per_day",
    "gross_ex_gst", "net_ra", "output_gst_payable", "landed_rate", "cash", "cash_short_on",
    "cash_shortfall", "other_charges", "credit_days", "credit_stop", "baseline_rate",
})
# Never leaves the server for anyone.
SECRET_FIELDS = frozenset({
    "org_id", "code_hash", "secret_hash", "google_sub", "storage_key", "phash",
    "failed_attempts", "locked_until", "request_hash",
})


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: UUID | None
    org_id: UUID
    full_name: str
    role: str
    site_scope_ids: tuple[UUID, ...] = ()
    session_id: UUID | None = None
    access_expires_at: datetime | None = None

    @property
    def org_wide(self) -> bool:
        return self.role in ORG_WIDE_ROLES

    @property
    def can_view_financials(self) -> bool:
        return self.role in FINANCIAL_ROLES

    def can_access_site(self, site_id: UUID | None) -> bool:
        """``None`` means an organisation-level record, visible to org-wide roles only."""
        return self.org_wide or (site_id is not None and site_id in self.site_scope_ids)

    @classmethod
    def system(cls, org_id: UUID) -> Principal:
        return cls(None, org_id, "System", SYSTEM)


def present(value: Any, principal: Principal) -> Any:
    """JSON-ready copy holding only what this person may see."""
    hidden = SECRET_FIELDS if principal.can_view_financials else SECRET_FIELDS | FINANCIAL_FIELDS

    def clean(v: Any) -> Any:
        if isinstance(v, Mapping):
            return {str(k): clean(x) for k, x in v.items() if k not in hidden}
        if isinstance(v, (list, tuple)):
            return [clean(x) for x in v]
        return plain(v)

    return clean(value)
