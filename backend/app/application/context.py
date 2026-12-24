"""What a use case works with: the transaction, the person, and audit helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from app.application.errors import AppError, not_found
from app.application.ports import Page, Row, Services, Tx
from app.application.principal import Principal
from app.application.schemas import PageParams
from app.domain.common import plain

IST = timezone(timedelta(hours=5, minutes=30))  # sites, pay days and due dates are Indian dates

DEFAULT_PREFERENCES: dict[str, Any] = {
    "language": "en", "voice_replies": True, "high_contrast": False, "priority_mode": "deadline",
    "theme": "light", "accent": "coral", "locale": "en",
    "auto_speak": True, "hands_free": False, "vad_threshold": "0.3", "voice_speed": "1.0",
}
DEFAULT_ASSUMPTIONS: dict[str, Any] = {
    "ot_multiplier": "2.0", "petty_cash_threshold": "2000.00", "road_factor": "1.4",
    "max_travel_km": "25", "wastage_min_pct": "5", "wastage_max_pct": "10",
    "partial_pay_pct": "50", "split_bill_threshold": "50000.00", "opening_cash": "0.00",
}


@dataclass(frozen=True, slots=True)
class Done:
    """A command's result. If ``error`` is set, the changes are saved and then it is raised,
    for example to keep a failed attempt on record."""

    body: Any
    status: int = 200
    error: AppError | None = None


@dataclass(slots=True)
class Ctx:
    tx: Tx
    principal: Principal
    services: Services
    now: datetime
    occurred_at: datetime
    command: str = "query"
    trigger_src: str = "web_form"
    pending_action_id: UUID | None = None

    @property
    def today(self) -> date:
        return self.now.astimezone(IST).date()

    async def ref(self, entity: str, id: UUID, *, lock: bool = False) -> Row:
        """Load a record through the tenant session, or 404.

        Foreign keys ignore row-level security, so every id from outside is checked here. A record
        at a site the person cannot access is reported as missing too.
        """
        row = await self.tx.get(entity, id, lock=lock)
        label = entity.rstrip("s").replace("_", " ").capitalize()
        if row is None:
            raise not_found(label)
        if entity == "sites" and not self.principal.can_access_site(row["id"]):
            raise not_found(label)
        if "site_id" in row and row["site_id"] is not None and (
            not self.principal.can_access_site(row["site_id"])
        ):
            raise not_found(label)
        return row

    async def record(
        self, entity_type: str, entity_id: UUID, after: Any, *, before: Any = None,
        site_id: UUID | None = None, event: str | None = None,
    ) -> None:
        """Write the audit row and the outbox row for one change."""
        await self.tx.insert(
            "change_events", actor_id=self.principal.user_id, command=self.command,
            trigger_src=self.trigger_src, pending_action_id=self.pending_action_id,
            entity_type=entity_type, entity_id=entity_id, site_id=site_id,
            before_json=plain(before), after_json=plain(after), occurred_at=self.occurred_at,
        )
        await self.tx.insert(
            "outbox_events", id=uuid4(), event_type=event or self.command,
            resource_type=entity_type, resource_id=entity_id, site_id=site_id,
        )

    def scope(self, site_id: UUID | None = None, column: str = "site_id") -> dict[str, Any]:
        """Filter limiting a list to the sites this person may see."""
        if site_id is not None:
            if not self.principal.can_access_site(site_id):
                raise not_found("Site")
            return {column: site_id}
        if self.principal.org_wide:
            return {}
        return {f"{column}__in": list(self.principal.site_scope_ids)}

    async def page(self, entity: str, where: dict[str, Any], page: PageParams) -> Page:
        kept = {k: v for k, v in where.items() if v is not None}
        return await self.tx.page(entity, kept, limit=page.limit, cursor=page.cursor)

    async def settings(self) -> dict[str, Any]:
        org = await self.tx.get("orgs", self.principal.org_id)
        if org is None:
            raise not_found("Organisation")
        return {
            **DEFAULT_ASSUMPTIONS, **org["assumptions"],
            "payroll_cycle": org["payroll_cycle"], "payroll_day": org["payroll_day"],
        }

    async def assumption(self, name: str) -> Decimal:
        return Decimal((await self.settings())[name])

    async def check_not_own_work(self, created_by: UUID | None) -> bool:
        """Separation of duties. Returns True if the single-owner exception was used.

        The exception exists because a one-owner firm would otherwise be stuck. The caller must
        put the returned flag in the audit row.
        """
        if self.principal.user_id is None or created_by != self.principal.user_id:
            return False
        if self.principal.role == "OWNER" and await self.tx.count(
            "users", {"role": "OWNER", "status": "ACTIVE"}
        ) == 1:
            return True
        raise AppError(
            403, "SELF_APPROVAL_NOT_ALLOWED", "Someone else must approve what you entered.",
            "error.approval.self_not_allowed",
        )
