"""Tables, row-level security and the few functions that run before a tenant is known.

The migrations are owned by another module. These definitions state exactly what this backend
expects, and ``bootstrap.py`` can create them for local work and tests.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

metadata = sa.MetaData()
TS = sa.DateTime(timezone=True)
QTY = sa.Numeric(18, 3)
MONEY = sa.Numeric(16, 2)
Col = sa.Column


def fk(target: str, null: bool = False, name: str | None = None) -> sa.Column[Any]:
    column = name or {"purchase_orders": "po_id", "media_assets": "media_id"}.get(
        target, target.rstrip("s") + "_id"
    )
    return Col(column, sa.Uuid, sa.ForeignKey(f"{target}.id"), nullable=null, index=True)


def text(name: str, default: str | None = None, null: bool = False) -> sa.Column[Any]:
    return Col(name, sa.Text, nullable=null, server_default=default)


def json(name: str, default: str = "{}") -> sa.Column[Any]:
    return Col(name, JSONB, nullable=False, server_default=default)


def uuids(name: str) -> sa.Column[Any]:
    return Col(name, ARRAY(sa.Uuid), nullable=False, server_default="{}")


def num(name: str, kind: Any = QTY, null: bool = False, default: str | None = None) -> Any:
    return Col(name, kind, nullable=null, server_default=default)


def table(name: str, *cols: Any) -> sa.Table:
    return sa.Table(
        name, metadata, Col("id", sa.Uuid, primary_key=True),
        Col("org_id", sa.Uuid, nullable=False),
        Col("created_at", TS, nullable=False, server_default=sa.func.now()),
        *cols, sa.Index(f"ix_{name}_page", "org_id", "created_at", "id"),
    )


def by() -> sa.Column[Any]:
    return Col("created_by", sa.Uuid)


def assumed() -> sa.Column[Any]:
    """Columns filled with a default during import, so screens can ask for the real value."""
    return Col("assumed_defaults", ARRAY(sa.Text), nullable=False, server_default="{}")


orgs = sa.Table(
    "orgs", metadata, Col("id", sa.Uuid, primary_key=True), text("name"),
    text("payroll_cycle", "WEEKLY"), Col("payroll_day", sa.Integer, nullable=False,
                                         server_default="6"),
    json("assumptions"), json("tally_map"),
    Col("created_at", TS, nullable=False, server_default=sa.func.now()),
)

# ---- identity
users = table(
    "users", text("full_name"), Col("phone", sa.Text, nullable=False, unique=True),
    text("email", null=True), Col("google_sub", sa.Text, unique=True), text("role"),
    uuids("site_scope_ids"), text("status"),  # INVITED | ACTIVE | DISABLED
    text("secret_hash", null=True),
    Col("failed_attempts", sa.Integer, nullable=False, server_default="0"),
    Col("locked_until", TS), json("preferences"), Col("updated_at", TS),
    sa.Index("uq_users_email_lower", sa.text("lower(email)"), unique=True),
)
enrolments = table(
    "enrolments", fk("users"), Col("code_hash", sa.LargeBinary, nullable=False),
    Col("expires_at", TS, nullable=False), Col("used_at", TS),
)
auth_sessions = table(
    "auth_sessions", fk("users"), text("method"), Col("expires_at", TS, nullable=False),
    Col("revoked_at", TS), text("revoke_reason", null=True),
)
refresh_tokens = table(
    "refresh_tokens", fk("auth_sessions", name="session_id"),
    Col("token_hash", sa.LargeBinary, nullable=False, unique=True), Col("used_at", TS),
)

# ---- write path
table(
    "idempotency_keys", text("key"), Col("request_hash", sa.LargeBinary, nullable=False),
    Col("response_status", sa.Integer, nullable=False), Col("response_json", JSONB),
    Col("expires_at", TS, nullable=False), sa.UniqueConstraint("org_id", "key"),
)
table(
    "change_events", Col("actor_id", sa.Uuid), text("command"), text("trigger_src"),
    Col("pending_action_id", sa.Uuid), text("entity_type"),
    Col("entity_id", sa.Uuid, nullable=False), Col("site_id", sa.Uuid), Col("before_json", JSONB),
    Col("after_json", JSONB), Col("occurred_at", TS, nullable=False),
)
table(
    "outbox_events", text("event_type"), text("resource_type"),
    Col("resource_id", sa.Uuid, nullable=False), Col("site_id", sa.Uuid), Col("published_at", TS),
    sa.Index("ix_outbox_unpublished", "org_id", "created_at",
             postgresql_where=sa.text("published_at IS NULL")),
)
table(
    "pending_actions", text("command"), json("payload"), text("status", "PENDING"),
    # PENDING | CONFIRMED | CANCELLED | EXPIRED
    text("channel"), text("summary", null=True), by(), Col("conversation_id", sa.Uuid),
    Col("expires_at", TS, nullable=False), Col("decided_at", TS),
)

# ---- master data
table("projects", text("name"), text("status", "ACTIVE"), text("client_name", null=True))
table(
    "sites", fk("projects"), text("name"), num("lat", sa.Numeric(10, 7), True),
    num("lng", sa.Numeric(10, 7), True), text("zone", null=True), text("status", "ACTIVE"),
)
table(
    "materials", text("name"), text("unit"), text("category", "OTHER"),
    num("pack_size", QTY, True), text("pack_unit", null=True), text("hsn", null=True),
    num("gst_pct", sa.Numeric(5, 2), default="18"), assumed(),
    sa.UniqueConstraint("org_id", "name"),
)
table(
    "vendors", text("name"), text("gstin", null=True), text("state_code", null=True),
    text("phone", null=True), Col("credit_days", sa.Integer, nullable=False, server_default="30"),
    Col("credit_stop", sa.Boolean, nullable=False, server_default="false"), assumed(),
    sa.UniqueConstraint("org_id", "name"),
)
table(
    "contract_rates", fk("vendors"), fk("materials"), num("contracted_rate", MONEY),
    Col("valid_from", sa.Date, nullable=False), Col("valid_to", sa.Date),
)
table(
    "workers", text("name"), fk("sites", True), Col("skills", ARRAY(sa.Text), nullable=False),
    num("daily_rate", MONEY), text("zone", null=True), num("lat", sa.Numeric(10, 7), True),
    num("lng", sa.Numeric(10, 7), True), text("status", "ACTIVE"), assumed(),
)
table(
    "site_equipment", fk("sites"), text("type"),
    Col("available", sa.Integer, nullable=False, server_default="1"),
    sa.UniqueConstraint("org_id", "site_id", "type"),
)
table(
    "specs", text("scope_type"), Col("scope_id", sa.Uuid, nullable=False), text("grade"),
    Col("version", sa.Integer, nullable=False), text("status", "DRAFT"),
    num("cement_kg_per_m3", sa.Numeric(8, 2)), num("wastage_min_pct", sa.Numeric(5, 2)),
    num("wastage_max_pct", sa.Numeric(5, 2)), Col("curing_days", sa.Integer, nullable=False),
    by(), Col("approved_by", sa.Uuid), Col("approved_at", TS),
    sa.UniqueConstraint("org_id", "scope_type", "scope_id", "grade", "version"),
)
table(
    "tasks", fk("sites"), text("name"), text("work_type", "OTHER"),
    Col("planned_start", sa.Date, nullable=False), num("duration_days", sa.Numeric(8, 2)),
    json("gang"), json("materials"),
    Col("equipment", ARRAY(sa.Text), nullable=False, server_default="{}"), uuids("depends_on"),
    Col("deadline", sa.Date), num("delay_cost_per_day", MONEY, default="0"),
    num("area_sqft", QTY, True), num("thickness_mm", QTY, True),
    num("beam_allowance_pct", sa.Numeric(5, 2), True), fk("specs", True),
    num("baseline_hours_per_unit", sa.Numeric(10, 3), True), text("status", "PLANNED"), assumed(),
)

# ---- media
table(
    "media_assets", text("kind"), text("mime"), Col("size", sa.BigInteger, nullable=False),
    text("storage_key"), text("sha256", null=True), text("phash", null=True),
    text("status", "UPLOADING"), by(), Col("site_id", sa.Uuid),
    Col("expires_at", TS),
)
table(
    "evidence_links", fk("media_assets"), text("entity_type"),
    Col("entity_id", sa.Uuid, nullable=False), Col("site_id", sa.Uuid), by(),
    sa.UniqueConstraint("org_id", "media_id", "entity_type", "entity_id"),
)

# ---- buying and stock
table(
    "purchase_orders", fk("sites"), fk("vendors"), text("status", "OPEN"),
    Col("eta", sa.Date), text("note", null=True), by(),
)
table(
    "po_lines", fk("purchase_orders"), fk("materials"), num("qty"), num("rate", MONEY),
    num("received_qty", default="0"),
)
table(
    "receipts", fk("sites"), fk("vendors", True), fk("purchase_orders", True),
    text("challan_no", null=True), Col("received_on", sa.Date, nullable=False),
    text("status", "UNVERIFIED"), by(),  # UNVERIFIED | VERIFIED
)
table("receipt_lines", fk("receipts"), fk("materials"), num("qty"))
table(
    "stock_ledger", Col("event_id", sa.Uuid, nullable=False, index=True), text("event_type"),
    fk("sites"), fk("materials"), num("qty"), num("book_delta"), num("verified_delta"),
    num("in_transit_delta"), text("ref_type", null=True), Col("ref_id", sa.Uuid, index=True),
    uuids("task_ids"), text("reason", null=True), Col("reversal_of", sa.Uuid),
    Col("actor_id", sa.Uuid), Col("occurred_at", TS, nullable=False),
    sa.Index("ix_stock_ledger_pair", "org_id", "site_id", "material_id"),
)
table(
    "stock_balances", fk("sites"), fk("materials"), num("book", default="0"),
    num("verified", default="0"), num("in_transit", default="0"),
    sa.UniqueConstraint("org_id", "site_id", "material_id"),
    sa.CheckConstraint("book >= 0 AND verified >= 0 AND in_transit >= 0 AND verified <= book",
                       name="ck_stock_balances_possible"),
)
table(
    "transfers", fk("sites", name="from_site_id"), fk("sites", name="to_site_id"),
    fk("materials"), num("qty"), num("received_qty", default="0"),
    text("status", "IN_TRANSIT"), by(),  # IN_TRANSIT | PARTIAL | RECEIVED
)
table(
    "stock_counts", fk("sites"), fk("materials"), num("counted"), num("book_at_count"),
    num("variance"), json("split"), text("status", "SUBMITTED"), by(),
    Col("decided_by", sa.Uuid), Col("decided_at", TS),
)

# ---- engineering
table(
    "progress_logs", fk("sites"), fk("tasks", True), Col("on_date", sa.Date, nullable=False),
    num("qty", QTY, True), text("unit", null=True), Col("headcount", sa.Integer),
    json("by_skill"), num("person_hours", sa.Numeric(10, 2), True), text("note", null=True), by(),
)
table(
    "curing_records", fk("sites"), fk("tasks"), fk("specs"),
    Col("pour_date", sa.Date, nullable=False), Col("curing_days", sa.Integer, nullable=False),
    Col("approved_ext_days", sa.Integer, nullable=False, server_default="0"),
    Col("rain_days", sa.Integer, nullable=False, server_default="0"),
    Col("cure_until", sa.Date, nullable=False), by(),
)

# ---- bills and review
table(
    "bills", fk("vendors"), fk("sites"), fk("purchase_orders", True), text("invoice_no"),
    Col("invoice_date", sa.Date, nullable=False), num("subtotal", MONEY),
    num("other_charges", MONEY, default="0"), num("cgst", MONEY), num("sgst", MONEY),
    num("igst", MONEY), num("total", MONEY), text("status", "SUBMITTED"),
    text("file_sha256", null=True), fk("media_assets", True), by(), Col("decided_by", sa.Uuid),
    Col("decided_at", TS), text("decision_note", null=True),
    Col("sod_override", sa.Boolean, nullable=False, server_default="false"),
)
table(
    "bill_lines", fk("bills"), fk("materials"), num("qty"), num("rate", MONEY),
    num("amount", MONEY), json("price_check"),
)
table(
    "risk_cases", text("correlation_key"), text("priority"), text("status", "OPEN"),
    text("summary"), Col("site_id", sa.Uuid), Col("decided_by", sa.Uuid), Col("decided_at", TS),
    text("decision_note", null=True),
    sa.Index("uq_risk_cases_open", "org_id", "correlation_key", unique=True,
             postgresql_where=sa.text("status = 'OPEN'")),
)
table(
    "risk_signals", fk("risk_cases", name="case_id", null=True), text("type"), text("severity"),
    text("correlation_key"), text("dedupe_key"), text("message"), json("facts"),
    text("status", "OPEN"), Col("site_id", sa.Uuid),
    Col("financial", sa.Boolean, nullable=False, server_default="false"),
    sa.UniqueConstraint("org_id", "dedupe_key"),
)

# ---- people
table(
    "attendance", fk("sites"), fk("workers"), Col("on_date", sa.Date, nullable=False),
    text("shift"), num("hours", sa.Numeric(5, 2)), num("ot_hours", sa.Numeric(5, 2)), by(),
    sa.UniqueConstraint("org_id", "worker_id", "on_date", "shift"),
)
table(
    "worker_advances", fk("workers"), num("amount", MONEY), num("recovered", MONEY, default="0"),
    Col("given_on", sa.Date, nullable=False), by(),
)
table(
    "payroll_runs", Col("from_date", sa.Date, nullable=False),
    Col("to_date", sa.Date, nullable=False), num("labour_cost", MONEY), num("net_payable", MONEY),
    json("lines", "[]"), by(),
)
table(
    "assignments", fk("workers"), fk("tasks"), fk("sites"),
    Col("on_date", sa.Date, nullable=False), text("shift"), text("status", "ACTIVE"),
    json("explanation"), by(),
)

# ---- cash
table(
    "funding_tranches", fk("projects"), text("kind", "TRANCHE"), num("amount", MONEY),
    text("status", "EXPECTED"), Col("expected_on", sa.Date, nullable=False),
    Col("received_on", sa.Date), num("gross_ex_gst", MONEY, True), json("breakdown"), by(),
)
table(
    "payment_obligations", text("type"), text("label"), num("amount", MONEY),
    num("paid_amount", MONEY, default="0"), Col("due_on", sa.Date, nullable=False),
    fk("vendors", True), Col("site_id", sa.Uuid), text("ref_type", null=True),
    Col("ref_id", sa.Uuid), text("status", "OPEN"), Col("paid_on", sa.Date),
    sa.UniqueConstraint("org_id", "type", "ref_id"),
)

# ---- planning and handovers
table(
    "ripple_runs", text("snapshot_hash"), json("mutations", "[]"), json("result"),
    text("status", "OPEN"), Col("chosen_option", sa.Text), Col("expires_at", TS, nullable=False),
    by(),
)
table(
    "handshakes", text("purpose"), Col("ref_id", sa.Uuid, nullable=False),
    Col("site_id", sa.Uuid), Col("code_hash", sa.LargeBinary, nullable=False),
    Col("expires_at", TS, nullable=False),
    Col("attempts", sa.Integer, nullable=False, server_default="0"), text("status", "PENDING"),
    by(), Col("verified_by", sa.Uuid), Col("verified_at", TS),
)

# ---- conversations, briefs, exports, imports, messaging
table("conversations", text("channel"), text("title", null=True), by(),
      Col("site_id", sa.Uuid), Col("last_turn_at", TS))
table("conversation_turns", fk("conversations"), text("role"), text("text"),
      Col("media_id", sa.Uuid), Col("pending_action_id", sa.Uuid))
table("briefs", Col("on_date", sa.Date, nullable=False), text("audience"), text("language"),
      text("text"), json("facts_json"),
      sa.UniqueConstraint("org_id", "on_date", "audience", "language"))
table("tally_exports", text("status", "QUEUED"), uuids("bill_ids"), json("checks", "[]"),
      Col("xml", sa.LargeBinary), json("result"), by())
table("import_jobs", text("filename"), text("status", "PREVIEWED"), json("sheets"), json("report"),
      by())
table("import_keys", text("entity"), text("external_key"),
      Col("record_id", sa.Uuid, nullable=False),
      sa.UniqueConstraint("org_id", "entity", "external_key"))
table("whatsapp_inbound", Col("wa_message_id", sa.Text, nullable=False),
      Col("user_id", sa.Uuid, nullable=False), text("body"), text("status", "RECEIVED"),
      sa.UniqueConstraint("org_id", "wa_message_id"))
table("whatsapp_outbound", fk("users"), text("body"), text("status", "QUEUED"),
      text("provider_id", null=True))
table("price_baselines", fk("materials"), num("median_rate", MONEY, True),
      Col("points", sa.Integer, nullable=False), Col("as_of", sa.Date, nullable=False),
      sa.UniqueConstraint("org_id", "material_id"))


def security_statements(app_role: str) -> list[str]:
    """Row-level security for every table, plus the lookups that run before a tenant is set."""
    if not app_role.replace("_", "").isalnum():
        raise ValueError("invalid role name")
    out = [f'GRANT USAGE ON SCHEMA public TO "{app_role}"']
    for name in metadata.tables:
        key = "id" if name == "orgs" else "org_id"
        same = f"{key} = nullif(current_setting('app.org_id', true), '')::uuid"
        out += [
            f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY",
            f"ALTER TABLE {name} FORCE ROW LEVEL SECURITY",
            f"DROP POLICY IF EXISTS tenant ON {name}",
            f"CREATE POLICY tenant ON {name} USING ({same}) WITH CHECK ({same})",
        ]
    # Audit rows can be added but never changed or removed by the application.
    out += [
        f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{app_role}"',
        f'REVOKE UPDATE, DELETE ON change_events, stock_ledger FROM "{app_role}"',
    ]
    functions = {
        "auth_lookup(p_phone text) RETURNS TABLE (user_id uuid, org_id uuid)":
            "SELECT id, org_id FROM users WHERE phone = p_phone",
        "auth_lookup_google(p_subject text, p_email text) "
        "RETURNS TABLE (user_id uuid, org_id uuid)":
            "SELECT id, org_id FROM users WHERE google_sub = p_subject "
            "OR (google_sub IS NULL AND lower(email) = lower(p_email)) "
            "ORDER BY google_sub NULLS LAST LIMIT 1",
        "worker_org_ids() RETURNS TABLE (org_id uuid)": "SELECT id FROM orgs",
    }
    for signature, body in functions.items():
        name = signature.split("(")[0]
        types = {"auth_lookup": "text", "auth_lookup_google": "text, text"}.get(name, "")
        out += [
            f"CREATE OR REPLACE FUNCTION {signature} LANGUAGE sql STABLE SECURITY DEFINER "
            f"SET search_path = public, pg_temp AS $$ {body} $$",
            f"REVOKE ALL ON FUNCTION {name}({types}) FROM PUBLIC",
            f'GRANT EXECUTE ON FUNCTION {name}({types}) TO "{app_role}"',
        ]
    return out
