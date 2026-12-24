"""Initial schema: 57 tables, 2 views, row-level security, append-only ledgers and grants.

Revision ID: 0001
Revises:

Table definitions were generated from app/infrastructure/db/models.py and are frozen here;
later model changes need a new revision. Everything after _create_tables() is written by hand,
because Alembic does not detect policies, triggers, functions, views or grants.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GLOBAL_TABLES = ("roles", "units")

LEDGER_TABLES = (
    "progress_logs",
    "curing_records",
    "receipts",
    "receipt_lines",
    "vendor_price_baselines",
    "inventory_events",
    "stock_counts",
    "media_evidence",
    "ai_extractions",
    "evidence_links",
    "conversation_turns",
    "risk_signals",
    "risk_case_signals",
    "approvals",
    "change_events",
    "attendance_logs",
    "delivery_handshakes",
    # Extension table, treated as a ledger because it records money already spent.
    "site_expenses",
)

EDITABLE_TABLES = (
    "organizations",
    "users",
    "user_site_roles",
    "auth_sessions",
    "projects",
    "sites",
    "spec_versions",
    "spec_material_coefficients",
    "tasks_boq",
    "materials",
    "unit_conversions",
    "vendors",
    "vendor_rate_cards",
    "purchase_orders",
    "purchase_order_lines",
    "vendor_bills",
    "vendor_bill_lines",
    "stock_transfers",
    "stock_balances",
    "conversation_sessions",
    "pending_actions",
    "risk_cases",
    "workers",
    "site_assignments",
    "funding_tranches",
    "payment_obligations",
    "ripple_previews",
    "daily_briefs",
    "tally_exports",
    "tally_export_items",
    "whatsapp_messages",
    "import_batches",
    "idempotency_keys",
    "user_preferences",
    "site_equipment",
    "equipment_assignments",
)

# Rows other records depend on: the application deactivates these instead of deleting them.
NO_DELETE = ("organizations", "users", "stock_balances")

TENANT_TABLES = (*EDITABLE_TABLES, *LEDGER_TABLES, "outbox_events")

ROLES = (
    ("OWNER", "Owner", 100),
    ("PROJECT_MANAGER", "Project manager", 80),
    ("ACCOUNTANT", "Accountant", 60),
    ("SITE_ENGINEER", "Site engineer", 50),
    ("STORE_KEEPER", "Store keeper", 30),
    ("SUPERVISOR", "Site supervisor", 20),
)

UNITS = (
    ("NOS", "Numbers", "COUNT"),
    ("BAG", "Bag", "PACKAGE"),
    ("KG", "Kilogram", "MASS"),
    ("MT", "Metric tonne", "MASS"),
    ("CUM", "Cubic metre", "VOLUME"),
    ("CFT", "Cubic foot", "VOLUME"),
    ("BRASS", "Brass", "VOLUME"),
    ("LTR", "Litre", "VOLUME"),
    ("SQM", "Square metre", "AREA"),
    ("SFT", "Square foot", "AREA"),
    ("RMT", "Running metre", "LENGTH"),
    ("HOUR", "Hour", "TIME"),
    ("DAY", "Day", "TIME"),
)


def upgrade() -> None:
    # Trusted extension: the database owner may create it without being a superuser.
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    _create_tables()
    _load_global_rows()
    _protect_ledgers()
    _isolate_tenants()
    _create_auth_lookups()
    _create_views()
    _grant_access()


def downgrade() -> None:
    raise NotImplementedError(
        "The initial schema has no downgrade: it would delete every ledger. Restore a backup instead."
    )


def _load_global_rows() -> None:
    connection = op.get_bind()
    connection.execute(
        sa.text("INSERT INTO roles (code, name, rank) VALUES (:code, :name, :rank)"),
        [{"code": code, "name": name, "rank": rank} for code, name, rank in ROLES],
    )
    connection.execute(
        sa.text("INSERT INTO units (code, name, dimension) VALUES (:code, :name, :dimension)"),
        [{"code": code, "name": name, "dimension": dimension} for code, name, dimension in UNITS],
    )


def _protect_ledgers() -> None:
    op.execute(
        """
        CREATE FUNCTION forbid_mutation() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog AS $$
        BEGIN
          RAISE EXCEPTION '% is append-only: % is not allowed; insert a reversing row instead',
            TG_TABLE_NAME, TG_OP
            USING ERRCODE = 'restrict_violation';
        END
        $$
        """
    )
    for table in LEDGER_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION forbid_mutation()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()"
        )


def _isolate_tenants() -> None:
    # An unset app.org_id reads as NULL or '', which matches no row at all.
    current_org = "NULLIF(current_setting('app.org_id', true), '')::uuid"
    for table in TENANT_TABLES:
        column = "id" if table == "organizations" else "org_id"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO app_user, migration_owner "
            f"USING ({column} = {current_org}) WITH CHECK ({column} = {current_org})"
        )
    # The relay works across tenants, on this table only.
    op.execute(
        "CREATE POLICY outbox_relay_access ON outbox_events TO outbox_relay USING (true) WITH CHECK (true)"
    )


def _create_auth_lookups() -> None:
    """Sign-in happens before the tenant is known, so these two functions see past RLS.

    They run as auth_definer, which cannot log in and may read only the columns granted here.
    """
    op.execute(
        "GRANT SELECT (id, org_id, phone, google_sub, credential_hash, is_active) ON users TO auth_definer"
    )
    op.execute("CREATE POLICY auth_lookup_read ON users FOR SELECT TO auth_definer USING (true)")
    # Owning a function requires CREATE on its schema; granted for this step only.
    op.execute("GRANT CREATE ON SCHEMA public TO auth_definer")
    for signature, argument, condition in (
        ("auth_lookup", "phone", "u.phone = $1"),
        ("auth_lookup_google", "google_sub", "u.google_sub = $1"),
    ):
        op.execute(
            f"""
            CREATE FUNCTION {signature}({argument} text)
            RETURNS TABLE (user_id uuid, org_id uuid, credential_hash text, is_active boolean)
            LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog AS $$
              SELECT u.id, u.org_id, u.credential_hash, u.is_active
              FROM public.users AS u WHERE {condition}
            $$
            """
        )
        op.execute(f"REVOKE ALL ON FUNCTION {signature}(text) FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature}(text) TO app_user")
        op.execute(f"ALTER FUNCTION {signature}(text) OWNER TO auth_definer")
    op.execute("REVOKE CREATE ON SCHEMA public FROM auth_definer")


def _create_views() -> None:
    # security_invoker: the caller's row-level security applies, not the view owner's.
    op.execute(
        """
        CREATE VIEW v_task_remaining_qty WITH (security_invoker = true) AS
        SELECT t.org_id, t.site_id, t.id AS task_id, t.planned_qty,
               COALESCE(p.completed_qty, 0) AS completed_qty,
               t.planned_qty - COALESCE(p.completed_qty, 0) AS remaining_qty
        FROM tasks_boq AS t
        LEFT JOIN (
          SELECT org_id, task_id, SUM(output_qty) AS completed_qty
          FROM progress_logs GROUP BY org_id, task_id
        ) AS p ON p.org_id = t.org_id AND p.task_id = t.id
        """
    )
    op.execute(
        """
        CREATE VIEW v_site_material_stock WITH (security_invoker = true) AS
        SELECT s.org_id, s.id AS site_id, m.id AS material_id,
               COALESCE(SUM(e.qty_delta_base), 0) AS stock_qty_base
        FROM sites AS s
        JOIN materials AS m ON m.org_id = s.org_id
        LEFT JOIN inventory_events AS e
          ON e.org_id = s.org_id AND e.site_id = s.id AND e.material_id = m.id
        GROUP BY s.org_id, s.id, m.id
        """
    )


def _grant_access() -> None:
    for table in (*GLOBAL_TABLES, "alembic_version", "v_task_remaining_qty", "v_site_material_stock"):
        op.execute(f"GRANT SELECT ON {table} TO app_user")
    for table in EDITABLE_TABLES:
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO app_user")
        if table not in NO_DELETE:
            op.execute(f"GRANT DELETE ON {table} TO app_user")
    for table in (*LEDGER_TABLES, "outbox_events"):
        op.execute(f"GRANT SELECT, INSERT ON {table} TO app_user")
    op.execute("GRANT SELECT, UPDATE (published_at) ON outbox_events TO outbox_relay")


def _create_tables() -> None:
    op.create_table(
        "organizations",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="ACTIVE", nullable=False),
        sa.Column("timezone", sa.Text(), server_default="Asia/Kolkata", nullable=False),
        sa.Column("industry_template", sa.Text(), nullable=False),
        sa.Column("payroll_cycle", sa.Text(), server_default="WEEKLY", nullable=False),
        sa.Column("payroll_day", sa.SmallInteger(), server_default=sa.text("6"), nullable=False),
        sa.Column("is_sandbox", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "payroll_cycle IN ('WEEKLY', 'FORTNIGHTLY', 'MONTHLY')",
            name=op.f("ck_organizations_payroll_cycle_valid"),
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'SUSPENDED')", name=op.f("ck_organizations_status_valid")),
        sa.CheckConstraint("payroll_day BETWEEN 1 AND 31", name=op.f("ck_organizations_payroll_day_range")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
    )
    op.create_table(
        "roles",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("rank", sa.SmallInteger(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_roles")),
        sa.UniqueConstraint("code", name=op.f("uq_roles_code")),
    )
    op.create_table(
        "units",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("dimension", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "dimension IN ('COUNT', 'MASS', 'VOLUME', 'AREA', 'LENGTH', 'TIME', 'PACKAGE')",
            name=op.f("ck_units_dimension_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_units")),
        sa.UniqueConstraint("code", name=op.f("uq_units_code")),
    )
    op.create_table(
        "idempotency_keys",
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=False),
        sa.Column("response_status", sa.SmallInteger(), nullable=True),
        sa.Column("response_body", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_idempotency_keys_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_idempotency_keys")),
        sa.UniqueConstraint("org_id", "scope", "key", name=op.f("uq_idempotency_keys_org_id_scope_key")),
    )
    op.create_index("ix_idempotency_keys_expiry", "idempotency_keys", ["expires_at"], unique=False)
    op.create_table(
        "materials",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("base_unit_id", sa.UUID(), nullable=False),
        sa.Column("hsn_code", sa.Text(), nullable=True),
        sa.Column("reorder_level_base", sa.Numeric(precision=14, scale=3), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("external_key", sa.Text(), nullable=True),
        sa.Column(
            "data_source_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("reorder_level_base >= 0", name=op.f("ck_materials_reorder_level_not_negative")),
        sa.ForeignKeyConstraint(["base_unit_id"], ["units.id"], name=op.f("fk_materials_base_unit_id")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_materials_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_materials")),
        sa.UniqueConstraint("org_id", "code", name=op.f("uq_materials_org_id_code")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_materials_org_id_id")),
    )
    op.create_index(
        "uq_materials_external_key",
        "materials",
        ["org_id", "external_key"],
        unique=True,
        postgresql_where=sa.text("external_key IS NOT NULL"),
    )
    op.create_table(
        "outbox_events",
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("queue", sa.Text(), nullable=False),
        sa.Column("aggregate_type", sa.Text(), nullable=False),
        sa.Column("aggregate_id", sa.UUID(), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "available_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "queue IN ('interactive', 'documents', 'rules', 'exports')",
            name=op.f("ck_outbox_events_queue_valid"),
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_outbox_events_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_outbox_events")),
    )
    op.create_index(
        "ix_outbox_events_unpublished",
        "outbox_events",
        ["available_at"],
        unique=False,
        postgresql_where=sa.text("published_at IS NULL"),
    )
    op.create_table(
        "projects",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("client_name", sa.Text(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("target_end_date", sa.Date(), nullable=True),
        sa.Column("status", sa.Text(), server_default="ACTIVE", nullable=False),
        sa.Column("external_key", sa.Text(), nullable=True),
        sa.Column(
            "data_source_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('PLANNED', 'ACTIVE', 'ON_HOLD', 'COMPLETED')", name=op.f("ck_projects_status_valid")
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_projects_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_projects")),
        sa.UniqueConstraint("org_id", "code", name=op.f("uq_projects_org_id_code")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_projects_org_id_id")),
    )
    op.create_index(
        "uq_projects_external_key",
        "projects",
        ["org_id", "external_key"],
        unique=True,
        postgresql_where=sa.text("external_key IS NOT NULL"),
    )
    op.create_table(
        "users",
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("phone", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("google_sub", sa.Text(), nullable=True),
        sa.Column("credential_hash", sa.Text(), nullable=True),
        sa.Column("preferred_lang", sa.Text(), server_default="hi", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("phone ~ '^\\+[0-9]{8,15}$'", name=op.f("ck_users_phone_e164")),
        sa.CheckConstraint(
            "preferred_lang IN ('en', 'hi', 'mr')", name=op.f("ck_users_preferred_lang_valid")
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_users_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("google_sub", name=op.f("uq_users_google_sub")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_users_org_id_id")),
        sa.UniqueConstraint("phone", name=op.f("uq_users_phone")),
    )
    op.create_index(
        "uq_users_email",
        "users",
        [sa.literal_column("lower(email)")],
        unique=True,
        postgresql_where=sa.text("email IS NOT NULL"),
    )
    op.create_table(
        "vendors",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column("gstin", sa.Text(), nullable=True),
        sa.Column("payment_terms_days", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("external_key", sa.Text(), nullable=True),
        sa.Column(
            "data_source_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("payment_terms_days >= 0", name=op.f("ck_vendors_payment_terms_not_negative")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_vendors_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vendors")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_vendors_org_id_id")),
        sa.UniqueConstraint("org_id", "name", name=op.f("uq_vendors_org_id_name")),
    )
    op.create_index(
        "uq_vendors_external_key",
        "vendors",
        ["org_id", "external_key"],
        unique=True,
        postgresql_where=sa.text("external_key IS NOT NULL"),
    )
    op.create_table(
        "auth_sessions",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("refresh_token_hash", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "user_id"], ["users.org_id", "users.id"], name="fk_auth_sessions_user_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_auth_sessions_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_sessions")),
        sa.UniqueConstraint("refresh_token_hash", name=op.f("uq_auth_sessions_refresh_token_hash")),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["org_id", "user_id"], unique=False)
    op.create_table(
        "change_events",
        sa.Column("actor_type", sa.Text(), nullable=False),
        sa.Column("actor_user_id", sa.UUID(), nullable=True),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.UUID(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("request_id", sa.Text(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "action IN ('CREATE', 'UPDATE', 'DELETE')", name=op.f("ck_change_events_action_valid")
        ),
        sa.CheckConstraint(
            "actor_type <> 'USER' OR actor_user_id IS NOT NULL",
            name=op.f("ck_change_events_user_actor_named"),
        ),
        sa.CheckConstraint(
            "actor_type IN ('USER', 'SYSTEM', 'IMPORT')", name=op.f("ck_change_events_actor_type_valid")
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "actor_user_id"], ["users.org_id", "users.id"], name="fk_change_events_actor_user_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_change_events_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_change_events")),
    )
    op.create_index(
        "ix_change_events_actor_user_id", "change_events", ["org_id", "actor_user_id"], unique=False
    )
    op.create_index(
        "ix_change_events_entity",
        "change_events",
        ["org_id", "entity_type", "entity_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "funding_tranches",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("expected_on", sa.Date(), nullable=False),
        sa.Column("received_on", sa.Date(), nullable=True),
        sa.Column("status", sa.Text(), server_default="EXPECTED", nullable=False),
        sa.Column("external_key", sa.Text(), nullable=True),
        sa.Column(
            "data_source_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status <> 'RECEIVED' OR received_on IS NOT NULL",
            name=op.f("ck_funding_tranches_received_has_date"),
        ),
        sa.CheckConstraint(
            "status IN ('EXPECTED', 'DELAYED', 'RECEIVED', 'CANCELLED')",
            name=op.f("ck_funding_tranches_status_valid"),
        ),
        sa.CheckConstraint("amount > 0", name=op.f("ck_funding_tranches_amount_positive")),
        sa.ForeignKeyConstraint(
            ["org_id", "project_id"],
            ["projects.org_id", "projects.id"],
            name="fk_funding_tranches_project_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_funding_tranches_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_funding_tranches")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_funding_tranches_org_id_id")),
    )
    op.create_index(
        "ix_funding_tranches_project_id", "funding_tranches", ["org_id", "project_id"], unique=False
    )
    op.create_index(
        "uq_funding_tranches_external_key",
        "funding_tranches",
        ["org_id", "external_key"],
        unique=True,
        postgresql_where=sa.text("external_key IS NOT NULL"),
    )
    op.create_table(
        "import_batches",
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("file_name", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="PENDING", nullable=False),
        sa.Column(
            "row_counts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "errors",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("imported_by", sa.UUID(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "source_type IN ('CSV', 'JSON', 'XLSX')", name=op.f("ck_import_batches_source_type_valid")
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'VALIDATED', 'APPLIED', 'FAILED')",
            name=op.f("ck_import_batches_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "imported_by"], ["users.org_id", "users.id"], name="fk_import_batches_imported_by"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_import_batches_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_batches")),
    )
    op.create_index(
        "ix_import_batches_imported_by", "import_batches", ["org_id", "imported_by"], unique=False
    )
    op.create_table(
        "sites",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("latitude", sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column("longitude", sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column("geofence_radius_m", sa.Integer(), nullable=True),
        sa.Column("status", sa.Text(), server_default="ACTIVE", nullable=False),
        sa.Column("external_key", sa.Text(), nullable=True),
        sa.Column(
            "data_source_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('PLANNED', 'ACTIVE', 'ON_HOLD', 'COMPLETED')", name=op.f("ck_sites_status_valid")
        ),
        sa.CheckConstraint("latitude BETWEEN -90 AND 90", name=op.f("ck_sites_latitude_range")),
        sa.CheckConstraint("longitude BETWEEN -180 AND 180", name=op.f("ck_sites_longitude_range")),
        sa.ForeignKeyConstraint(
            ["org_id", "project_id"], ["projects.org_id", "projects.id"], name="fk_sites_project_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_sites_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sites")),
        sa.UniqueConstraint("org_id", "code", name=op.f("uq_sites_org_id_code")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_sites_org_id_id")),
    )
    op.create_index("ix_sites_project_id", "sites", ["org_id", "project_id"], unique=False)
    op.create_index(
        "uq_sites_external_key",
        "sites",
        ["org_id", "external_key"],
        unique=True,
        postgresql_where=sa.text("external_key IS NOT NULL"),
    )
    op.create_table(
        "spec_versions",
        sa.Column("project_id", sa.UUID(), nullable=True),
        sa.Column("grade_code", sa.Text(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("mix_type", sa.Text(), nullable=False),
        sa.Column("min_curing_days", sa.SmallInteger(), nullable=True),
        sa.Column("source_reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default="DRAFT", nullable=False),
        sa.Column("approved_by", sa.UUID(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("mix_type IN ('NOMINAL', 'DESIGN')", name=op.f("ck_spec_versions_mix_type_valid")),
        sa.CheckConstraint(
            "status <> 'APPROVED' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)",
            name=op.f("ck_spec_versions_approved_has_approver"),
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'APPROVED', 'SUPERSEDED')", name=op.f("ck_spec_versions_status_valid")
        ),
        sa.CheckConstraint(
            "min_curing_days >= 0", name=op.f("ck_spec_versions_min_curing_days_not_negative")
        ),
        sa.CheckConstraint("version_no > 0", name=op.f("ck_spec_versions_version_no_positive")),
        sa.ForeignKeyConstraint(
            ["org_id", "approved_by"], ["users.org_id", "users.id"], name="fk_spec_versions_approved_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "project_id"], ["projects.org_id", "projects.id"], name="fk_spec_versions_project_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_spec_versions_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spec_versions")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_spec_versions_org_id_id")),
        sa.UniqueConstraint(
            "org_id",
            "project_id",
            "grade_code",
            "version_no",
            name=op.f("uq_spec_versions_org_id_project_id_grade_code_version_no"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index("ix_spec_versions_approved_by", "spec_versions", ["org_id", "approved_by"], unique=False)
    op.create_index("ix_spec_versions_project_id", "spec_versions", ["org_id", "project_id"], unique=False)
    op.create_table(
        "tally_exports",
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), server_default="QUEUED", nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("requested_by", sa.UUID(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'RUNNING', 'READY', 'FAILED')", name=op.f("ck_tally_exports_status_valid")
        ),
        sa.CheckConstraint("period_end >= period_start", name=op.f("ck_tally_exports_dates_in_order")),
        sa.ForeignKeyConstraint(
            ["org_id", "requested_by"], ["users.org_id", "users.id"], name="fk_tally_exports_requested_by"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_tally_exports_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tally_exports")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_tally_exports_org_id_id")),
    )
    op.create_index(
        "ix_tally_exports_requested_by", "tally_exports", ["org_id", "requested_by"], unique=False
    )
    op.create_table(
        "unit_conversions",
        sa.Column("material_id", sa.UUID(), nullable=True),
        sa.Column("from_unit_id", sa.UUID(), nullable=False),
        sa.Column("to_unit_id", sa.UUID(), nullable=False),
        sa.Column("factor", sa.Numeric(precision=18, scale=8), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("factor > 0", name=op.f("ck_unit_conversions_factor_positive")),
        sa.CheckConstraint("from_unit_id <> to_unit_id", name=op.f("ck_unit_conversions_units_differ")),
        sa.ForeignKeyConstraint(
            ["from_unit_id"], ["units.id"], name=op.f("fk_unit_conversions_from_unit_id")
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_id"],
            ["materials.org_id", "materials.id"],
            name="fk_unit_conversions_material_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_unit_conversions_org_id")),
        sa.ForeignKeyConstraint(["to_unit_id"], ["units.id"], name=op.f("fk_unit_conversions_to_unit_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_unit_conversions")),
        sa.UniqueConstraint(
            "org_id",
            "material_id",
            "from_unit_id",
            "to_unit_id",
            name=op.f("uq_unit_conversions_org_id_material_id_from_unit_id_to_unit_id"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index(
        "ix_unit_conversions_material_id", "unit_conversions", ["org_id", "material_id"], unique=False
    )
    op.create_table(
        "user_preferences",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("theme", sa.Text(), server_default="SYSTEM", nullable=False),
        sa.Column("accent", sa.Text(), server_default="primary_coral", nullable=False),
        sa.Column("auto_speak_replies", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("hands_free_followup", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("vad_silence_ms", sa.Integer(), server_default=sa.text("900"), nullable=False),
        sa.Column(
            "voice_speed", sa.Numeric(precision=3, scale=2), server_default=sa.text("1.0"), nullable=False
        ),
        sa.Column("preferred_voice_lang", sa.Text(), server_default="hi", nullable=False),
        sa.Column("high_contrast_field_mode", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "preferred_voice_lang IN ('en', 'hi', 'mr')",
            name=op.f("ck_user_preferences_preferred_voice_lang_valid"),
        ),
        sa.CheckConstraint(
            "theme IN ('SYSTEM', 'LIGHT', 'DARK')", name=op.f("ck_user_preferences_theme_valid")
        ),
        sa.CheckConstraint(
            "vad_silence_ms BETWEEN 200 AND 5000", name=op.f("ck_user_preferences_vad_silence_range")
        ),
        sa.CheckConstraint(
            "voice_speed BETWEEN 0.5 AND 2", name=op.f("ck_user_preferences_voice_speed_range")
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "user_id"], ["users.org_id", "users.id"], name="fk_user_preferences_user_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_user_preferences_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_preferences")),
        sa.UniqueConstraint("org_id", "user_id", name=op.f("uq_user_preferences_org_id_user_id")),
    )
    op.create_index("ix_user_preferences_user_id", "user_preferences", ["org_id", "user_id"], unique=False)
    op.create_table(
        "vendor_price_baselines",
        sa.Column("material_id", sa.UUID(), nullable=False),
        sa.Column("vendor_id", sa.UUID(), nullable=True),
        sa.Column("unit_id", sa.UUID(), nullable=False),
        sa.Column("baseline_rate", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("window_start", sa.Date(), nullable=False),
        sa.Column("window_end", sa.Date(), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "baseline_rate >= 0", name=op.f("ck_vendor_price_baselines_baseline_rate_not_negative")
        ),
        sa.CheckConstraint("sample_count > 0", name=op.f("ck_vendor_price_baselines_sample_count_positive")),
        sa.CheckConstraint(
            "window_end >= window_start", name=op.f("ck_vendor_price_baselines_dates_in_order")
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_id"],
            ["materials.org_id", "materials.id"],
            name="fk_vendor_price_baselines_material_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "vendor_id"],
            ["vendors.org_id", "vendors.id"],
            name="fk_vendor_price_baselines_vendor_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_vendor_price_baselines_org_id")
        ),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], name=op.f("fk_vendor_price_baselines_unit_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vendor_price_baselines")),
    )
    op.create_index(
        "ix_vendor_price_baselines_material_id",
        "vendor_price_baselines",
        ["org_id", "material_id"],
        unique=False,
    )
    op.create_index(
        "ix_vendor_price_baselines_vendor_id", "vendor_price_baselines", ["org_id", "vendor_id"], unique=False
    )
    op.create_table(
        "vendor_rate_cards",
        sa.Column("vendor_id", sa.UUID(), nullable=False),
        sa.Column("material_id", sa.UUID(), nullable=False),
        sa.Column("unit_id", sa.UUID(), nullable=False),
        sa.Column("rate", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("rate >= 0", name=op.f("ck_vendor_rate_cards_rate_not_negative")),
        sa.CheckConstraint("valid_to >= valid_from", name=op.f("ck_vendor_rate_cards_dates_in_order")),
        sa.ForeignKeyConstraint(
            ["org_id", "material_id"],
            ["materials.org_id", "materials.id"],
            name="fk_vendor_rate_cards_material_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "vendor_id"], ["vendors.org_id", "vendors.id"], name="fk_vendor_rate_cards_vendor_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_vendor_rate_cards_org_id")),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], name=op.f("fk_vendor_rate_cards_unit_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vendor_rate_cards")),
        sa.UniqueConstraint(
            "org_id",
            "vendor_id",
            "material_id",
            "unit_id",
            "valid_from",
            name=op.f("uq_vendor_rate_cards_org_id_vendor_id_material_id_unit_id_valid_from"),
        ),
    )
    op.create_index(
        "ix_vendor_rate_cards_material_id", "vendor_rate_cards", ["org_id", "material_id"], unique=False
    )
    op.create_index(
        "ix_vendor_rate_cards_vendor_id", "vendor_rate_cards", ["org_id", "vendor_id"], unique=False
    )
    op.create_table(
        "conversation_sessions",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("site_id", sa.UUID(), nullable=True),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("lang", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="ACTIVE", nullable=False),
        sa.Column(
            "last_activity_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "channel IN ('WEB', 'WHATSAPP')", name=op.f("ck_conversation_sessions_channel_valid")
        ),
        sa.CheckConstraint("lang IN ('en', 'hi', 'mr')", name=op.f("ck_conversation_sessions_lang_valid")),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'CLOSED')", name=op.f("ck_conversation_sessions_status_valid")
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_conversation_sessions_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "user_id"], ["users.org_id", "users.id"], name="fk_conversation_sessions_user_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_conversation_sessions_org_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversation_sessions")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_conversation_sessions_org_id_id")),
    )
    op.create_index(
        "ix_conversation_sessions_site_id", "conversation_sessions", ["org_id", "site_id"], unique=False
    )
    op.create_index(
        "ix_conversation_sessions_user_id", "conversation_sessions", ["org_id", "user_id"], unique=False
    )
    op.create_table(
        "daily_briefs",
        sa.Column("site_id", sa.UUID(), nullable=True),
        sa.Column("brief_date", sa.Date(), nullable=False),
        sa.Column("lang", sa.Text(), nullable=False),
        sa.Column(
            "content",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("narration", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("lang IN ('en', 'hi', 'mr')", name=op.f("ck_daily_briefs_lang_valid")),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_daily_briefs_site_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_daily_briefs_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_daily_briefs")),
        sa.UniqueConstraint(
            "org_id",
            "site_id",
            "brief_date",
            "lang",
            name=op.f("uq_daily_briefs_org_id_site_id_brief_date_lang"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index("ix_daily_briefs_site_id", "daily_briefs", ["org_id", "site_id"], unique=False)
    op.create_table(
        "media_evidence",
        sa.Column("site_id", sa.UUID(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("latitude", sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column("longitude", sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column("uploaded_by", sa.UUID(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "kind IN ('AUDIO', 'PHOTO', 'VIDEO', 'DOCUMENT')", name=op.f("ck_media_evidence_kind_valid")
        ),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_media_evidence_sha256_hex")),
        sa.CheckConstraint("size_bytes > 0", name=op.f("ck_media_evidence_size_positive")),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_media_evidence_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "uploaded_by"], ["users.org_id", "users.id"], name="fk_media_evidence_uploaded_by"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_media_evidence_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media_evidence")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_media_evidence_org_id_id")),
        sa.UniqueConstraint("storage_key", name=op.f("uq_media_evidence_storage_key")),
    )
    op.create_index("ix_media_evidence_sha256", "media_evidence", ["org_id", "sha256"], unique=False)
    op.create_index("ix_media_evidence_site_id", "media_evidence", ["org_id", "site_id"], unique=False)
    op.create_index(
        "ix_media_evidence_uploaded_by", "media_evidence", ["org_id", "uploaded_by"], unique=False
    )
    op.create_table(
        "purchase_orders",
        sa.Column("vendor_id", sa.UUID(), nullable=False),
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("po_no", sa.Text(), nullable=False),
        sa.Column("ordered_on", sa.Date(), nullable=False),
        sa.Column("expected_on", sa.Date(), nullable=True),
        sa.Column("status", sa.Text(), server_default="DRAFT", nullable=False),
        sa.Column("approved_by", sa.UUID(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("external_key", sa.Text(), nullable=True),
        sa.Column(
            "data_source_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status <> 'APPROVED' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)",
            name=op.f("ck_purchase_orders_approved_has_approver"),
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'APPROVED', 'PARTIALLY_RECEIVED', 'RECEIVED', 'CANCELLED')",
            name=op.f("ck_purchase_orders_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "approved_by"], ["users.org_id", "users.id"], name="fk_purchase_orders_approved_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_purchase_orders_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "vendor_id"], ["vendors.org_id", "vendors.id"], name="fk_purchase_orders_vendor_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_purchase_orders_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_orders")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_purchase_orders_org_id_id")),
        sa.UniqueConstraint("org_id", "po_no", name=op.f("uq_purchase_orders_org_id_po_no")),
    )
    op.create_index(
        "ix_purchase_orders_approved_by", "purchase_orders", ["org_id", "approved_by"], unique=False
    )
    op.create_index(
        "ix_purchase_orders_expected", "purchase_orders", ["org_id", "site_id", "expected_on"], unique=False
    )
    op.create_index("ix_purchase_orders_site_id", "purchase_orders", ["org_id", "site_id"], unique=False)
    op.create_index("ix_purchase_orders_vendor_id", "purchase_orders", ["org_id", "vendor_id"], unique=False)
    op.create_index(
        "uq_purchase_orders_external_key",
        "purchase_orders",
        ["org_id", "external_key"],
        unique=True,
        postgresql_where=sa.text("external_key IS NOT NULL"),
    )
    op.create_table(
        "ripple_previews",
        sa.Column("site_id", sa.UUID(), nullable=True),
        sa.Column("trigger_type", sa.Text(), nullable=False),
        sa.Column("priority_mode", sa.Text(), server_default="BALANCED", nullable=False),
        sa.Column("parent_preview_id", sa.UUID(), nullable=True),
        sa.Column(
            "scenario",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "result",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("cost_delta", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("delay_days", sa.Numeric(precision=6, scale=1), nullable=True),
        sa.Column("status", sa.Text(), server_default="PREVIEW", nullable=False),
        sa.Column("requested_by", sa.UUID(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "priority_mode IN ('BALANCED', 'COST', 'SCHEDULE')",
            name=op.f("ck_ripple_previews_priority_mode_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('PREVIEW', 'APPLIED', 'DISCARDED', 'EXPIRED')",
            name=op.f("ck_ripple_previews_status_valid"),
        ),
        sa.CheckConstraint(
            "trigger_type IN ('WORKER_ABSENCE', 'MATERIAL_SHORTAGE', 'DELIVERY_DELAY', 'EQUIPMENT_BREAKDOWN', 'FUNDING_DELAY', 'SCHEDULE_CHANGE', 'COMPOSABLE')",
            name=op.f("ck_ripple_previews_trigger_type_valid"),
        ),
        sa.CheckConstraint("parent_preview_id <> id", name=op.f("ck_ripple_previews_parent_differs")),
        sa.ForeignKeyConstraint(
            ["org_id", "parent_preview_id"],
            ["ripple_previews.org_id", "ripple_previews.id"],
            name="fk_ripple_previews_parent_preview_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "requested_by"], ["users.org_id", "users.id"], name="fk_ripple_previews_requested_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_ripple_previews_site_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_ripple_previews_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ripple_previews")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_ripple_previews_org_id_id")),
    )
    op.create_index(
        "ix_ripple_previews_parent_preview_id",
        "ripple_previews",
        ["org_id", "parent_preview_id"],
        unique=False,
    )
    op.create_index(
        "ix_ripple_previews_requested_by", "ripple_previews", ["org_id", "requested_by"], unique=False
    )
    op.create_index("ix_ripple_previews_site_id", "ripple_previews", ["org_id", "site_id"], unique=False)
    op.create_table(
        "risk_cases",
        sa.Column("site_id", sa.UUID(), nullable=True),
        sa.Column("case_key", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="OPEN", nullable=False),
        sa.Column("estimated_impact", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("assigned_to", sa.UUID(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "severity IN ('INFO', 'WARN', 'CRITICAL')", name=op.f("ck_risk_cases_severity_valid")
        ),
        sa.CheckConstraint(
            "status IN ('OPEN', 'IN_REVIEW', 'RESOLVED', 'DISMISSED')",
            name=op.f("ck_risk_cases_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "assigned_to"], ["users.org_id", "users.id"], name="fk_risk_cases_assigned_to"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_risk_cases_site_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_risk_cases_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_risk_cases")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_risk_cases_org_id_id")),
    )
    op.create_index("ix_risk_cases_assigned_to", "risk_cases", ["org_id", "assigned_to"], unique=False)
    op.create_index("ix_risk_cases_site_id", "risk_cases", ["org_id", "site_id"], unique=False)
    op.create_index(
        "one_open_case",
        "risk_cases",
        ["org_id", "case_key"],
        unique=True,
        postgresql_where=sa.text("status IN ('OPEN', 'IN_REVIEW')"),
    )
    op.create_table(
        "risk_signals",
        sa.Column("site_id", sa.UUID(), nullable=True),
        sa.Column("signal_type", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("score", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("entity_type", sa.Text(), nullable=True),
        sa.Column("entity_id", sa.UUID(), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "severity IN ('INFO', 'WARN', 'CRITICAL')", name=op.f("ck_risk_signals_severity_valid")
        ),
        sa.CheckConstraint("score BETWEEN 0 AND 1", name=op.f("ck_risk_signals_score_range")),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_risk_signals_site_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_risk_signals_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_risk_signals")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_risk_signals_org_id_id")),
    )
    op.create_index(
        "ix_risk_signals_recent", "risk_signals", ["org_id", "site_id", "created_at"], unique=False
    )
    op.create_index("ix_risk_signals_site_id", "risk_signals", ["org_id", "site_id"], unique=False)
    op.create_table(
        "spec_material_coefficients",
        sa.Column("spec_version_id", sa.UUID(), nullable=False),
        sa.Column("material_id", sa.UUID(), nullable=False),
        sa.Column("output_unit_id", sa.UUID(), nullable=False),
        sa.Column("qty_per_unit", sa.Numeric(precision=18, scale=8), nullable=False),
        sa.Column(
            "wastage_factor", sa.Numeric(precision=18, scale=8), server_default=sa.text("1"), nullable=False
        ),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "qty_per_unit > 0", name=op.f("ck_spec_material_coefficients_qty_per_unit_positive")
        ),
        sa.CheckConstraint(
            "wastage_factor >= 1", name=op.f("ck_spec_material_coefficients_wastage_factor_at_least_one")
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_id"],
            ["materials.org_id", "materials.id"],
            name="fk_spec_material_coefficients_material_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "spec_version_id"],
            ["spec_versions.org_id", "spec_versions.id"],
            name="fk_spec_material_coefficients_spec_version_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_spec_material_coefficients_org_id")
        ),
        sa.ForeignKeyConstraint(
            ["output_unit_id"], ["units.id"], name=op.f("fk_spec_material_coefficients_output_unit_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spec_material_coefficients")),
        sa.UniqueConstraint(
            "org_id",
            "spec_version_id",
            "material_id",
            name=op.f("uq_spec_material_coefficients_org_id_spec_version_id_material_id"),
        ),
    )
    op.create_index(
        "ix_spec_material_coefficients_material_id",
        "spec_material_coefficients",
        ["org_id", "material_id"],
        unique=False,
    )
    op.create_index(
        "ix_spec_material_coefficients_spec_version_id",
        "spec_material_coefficients",
        ["org_id", "spec_version_id"],
        unique=False,
    )
    op.create_table(
        "stock_balances",
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("material_id", sa.UUID(), nullable=False),
        sa.Column(
            "book_qty_base", sa.Numeric(precision=14, scale=3), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("book_qty_base >= 0", name=op.f("ck_stock_balances_book_qty_not_negative")),
        sa.ForeignKeyConstraint(
            ["org_id", "material_id"],
            ["materials.org_id", "materials.id"],
            name="fk_stock_balances_material_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_stock_balances_site_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_stock_balances_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_balances")),
        sa.UniqueConstraint(
            "org_id", "site_id", "material_id", name=op.f("uq_stock_balances_org_id_site_id_material_id")
        ),
    )
    op.create_index(
        "ix_stock_balances_material_id", "stock_balances", ["org_id", "material_id"], unique=False
    )
    op.create_index("ix_stock_balances_site_id", "stock_balances", ["org_id", "site_id"], unique=False)
    op.create_table(
        "stock_counts",
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("material_id", sa.UUID(), nullable=False),
        sa.Column("counted_on", sa.Date(), nullable=False),
        sa.Column("counted_qty_base", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("book_qty_base", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("counted_by", sa.UUID(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("counted_qty_base >= 0", name=op.f("ck_stock_counts_counted_qty_not_negative")),
        sa.ForeignKeyConstraint(
            ["org_id", "counted_by"], ["users.org_id", "users.id"], name="fk_stock_counts_counted_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_id"],
            ["materials.org_id", "materials.id"],
            name="fk_stock_counts_material_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_stock_counts_site_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_stock_counts_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_counts")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_stock_counts_org_id_id")),
    )
    op.create_index("ix_stock_counts_counted_by", "stock_counts", ["org_id", "counted_by"], unique=False)
    op.create_index("ix_stock_counts_material_id", "stock_counts", ["org_id", "material_id"], unique=False)
    op.create_index("ix_stock_counts_site_id", "stock_counts", ["org_id", "site_id"], unique=False)
    op.create_table(
        "stock_transfers",
        sa.Column("from_site_id", sa.UUID(), nullable=False),
        sa.Column("to_site_id", sa.UUID(), nullable=False),
        sa.Column("material_id", sa.UUID(), nullable=False),
        sa.Column("qty_base", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("status", sa.Text(), server_default="REQUESTED", nullable=False),
        sa.Column("requested_by", sa.UUID(), nullable=False),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('REQUESTED', 'DISPATCHED', 'RECEIVED', 'CANCELLED')",
            name=op.f("ck_stock_transfers_status_valid"),
        ),
        sa.CheckConstraint("from_site_id <> to_site_id", name=op.f("ck_stock_transfers_sites_differ")),
        sa.CheckConstraint("qty_base > 0", name=op.f("ck_stock_transfers_qty_positive")),
        sa.ForeignKeyConstraint(
            ["org_id", "from_site_id"], ["sites.org_id", "sites.id"], name="fk_stock_transfers_from_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_id"],
            ["materials.org_id", "materials.id"],
            name="fk_stock_transfers_material_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "requested_by"], ["users.org_id", "users.id"], name="fk_stock_transfers_requested_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "to_site_id"], ["sites.org_id", "sites.id"], name="fk_stock_transfers_to_site_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_stock_transfers_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_transfers")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_stock_transfers_org_id_id")),
    )
    op.create_index(
        "ix_stock_transfers_from_site_id", "stock_transfers", ["org_id", "from_site_id"], unique=False
    )
    op.create_index(
        "ix_stock_transfers_material_id", "stock_transfers", ["org_id", "material_id"], unique=False
    )
    op.create_index(
        "ix_stock_transfers_requested_by", "stock_transfers", ["org_id", "requested_by"], unique=False
    )
    op.create_index(
        "ix_stock_transfers_to_site_id", "stock_transfers", ["org_id", "to_site_id"], unique=False
    )
    op.create_table(
        "tally_export_items",
        sa.Column("tally_export_id", sa.UUID(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.UUID(), nullable=False),
        sa.Column("voucher_type", sa.Text(), nullable=False),
        sa.Column("voucher_no", sa.Text(), nullable=True),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "tally_export_id"],
            ["tally_exports.org_id", "tally_exports.id"],
            name="fk_tally_export_items_tally_export_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_tally_export_items_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tally_export_items")),
        sa.UniqueConstraint(
            "org_id",
            "tally_export_id",
            "entity_type",
            "entity_id",
            name=op.f("uq_tally_export_items_org_id_tally_export_id_entity_type_entity_id"),
        ),
    )
    op.create_index(
        "ix_tally_export_items_tally_export_id",
        "tally_export_items",
        ["org_id", "tally_export_id"],
        unique=False,
    )
    op.create_table(
        "tasks_boq",
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("spec_version_id", sa.UUID(), nullable=True),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("element_type", sa.Text(), nullable=False),
        sa.Column("unit_id", sa.UUID(), nullable=False),
        sa.Column("planned_qty", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("contract_rate", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("planned_start", sa.Date(), nullable=True),
        sa.Column("planned_end", sa.Date(), nullable=True),
        sa.Column("status", sa.Text(), server_default="PLANNED", nullable=False),
        sa.Column("external_key", sa.Text(), nullable=True),
        sa.Column(
            "data_source_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('PLANNED', 'IN_PROGRESS', 'BLOCKED', 'COMPLETED', 'CANCELLED')",
            name=op.f("ck_tasks_boq_status_valid"),
        ),
        sa.CheckConstraint("planned_end >= planned_start", name=op.f("ck_tasks_boq_dates_in_order")),
        sa.CheckConstraint("planned_qty >= 0", name=op.f("ck_tasks_boq_planned_qty_not_negative")),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_tasks_boq_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "spec_version_id"],
            ["spec_versions.org_id", "spec_versions.id"],
            name="fk_tasks_boq_spec_version_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_tasks_boq_org_id")),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], name=op.f("fk_tasks_boq_unit_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tasks_boq")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_tasks_boq_org_id_id")),
        sa.UniqueConstraint("org_id", "site_id", "code", name=op.f("uq_tasks_boq_org_id_site_id_code")),
    )
    op.create_index(
        "ix_tasks_boq_schedule", "tasks_boq", ["org_id", "site_id", "planned_start"], unique=False
    )
    op.create_index("ix_tasks_boq_site_id", "tasks_boq", ["org_id", "site_id"], unique=False)
    op.create_index("ix_tasks_boq_spec_version_id", "tasks_boq", ["org_id", "spec_version_id"], unique=False)
    op.create_index(
        "uq_tasks_boq_external_key",
        "tasks_boq",
        ["org_id", "external_key"],
        unique=True,
        postgresql_where=sa.text("external_key IS NOT NULL"),
    )
    op.create_table(
        "user_site_roles",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("role_id", sa.UUID(), nullable=False),
        sa.Column("site_id", sa.UUID(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_user_site_roles_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "user_id"], ["users.org_id", "users.id"], name="fk_user_site_roles_user_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_user_site_roles_org_id")),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], name=op.f("fk_user_site_roles_role_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_site_roles")),
        sa.UniqueConstraint(
            "org_id",
            "user_id",
            "role_id",
            "site_id",
            name=op.f("uq_user_site_roles_org_id_user_id_role_id_site_id"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index("ix_user_site_roles_site_id", "user_site_roles", ["org_id", "site_id"], unique=False)
    op.create_index("ix_user_site_roles_user_id", "user_site_roles", ["org_id", "user_id"], unique=False)
    op.create_table(
        "workers",
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("skill_code", sa.Text(), nullable=False),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column("daily_wage", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("home_site_id", sa.UUID(), nullable=True),
        sa.Column("joined_on", sa.Date(), nullable=True),
        sa.Column("status", sa.Text(), server_default="ACTIVE", nullable=False),
        sa.Column("external_key", sa.Text(), nullable=True),
        sa.Column(
            "data_source_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_workers_status_valid")),
        sa.CheckConstraint("daily_wage >= 0", name=op.f("ck_workers_daily_wage_not_negative")),
        sa.ForeignKeyConstraint(
            ["org_id", "home_site_id"], ["sites.org_id", "sites.id"], name="fk_workers_home_site_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_workers_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workers")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_workers_org_id_id")),
    )
    op.create_index("ix_workers_home_site_id", "workers", ["org_id", "home_site_id"], unique=False)
    op.create_index("ix_workers_skill", "workers", ["org_id", "skill_code", "status"], unique=False)
    op.create_index(
        "uq_workers_external_key",
        "workers",
        ["org_id", "external_key"],
        unique=True,
        postgresql_where=sa.text("external_key IS NOT NULL"),
    )
    op.create_table(
        "approvals",
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.UUID(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("decided_by", sa.UUID(), nullable=False),
        sa.Column("risk_case_id", sa.UUID(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("decision IN ('APPROVED', 'REJECTED')", name=op.f("ck_approvals_decision_valid")),
        sa.ForeignKeyConstraint(
            ["org_id", "decided_by"], ["users.org_id", "users.id"], name="fk_approvals_decided_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "risk_case_id"],
            ["risk_cases.org_id", "risk_cases.id"],
            name="fk_approvals_risk_case_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_approvals_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approvals")),
    )
    op.create_index("ix_approvals_decided_by", "approvals", ["org_id", "decided_by"], unique=False)
    op.create_index("ix_approvals_entity", "approvals", ["org_id", "entity_type", "entity_id"], unique=False)
    op.create_index("ix_approvals_risk_case_id", "approvals", ["org_id", "risk_case_id"], unique=False)
    op.create_table(
        "attendance_logs",
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("worker_id", sa.UUID(), nullable=True),
        sa.Column("skill_code", sa.Text(), nullable=False),
        sa.Column("head_count", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("shift_slot", sa.Text(), server_default="FULL", nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("logged_by", sa.UUID(), nullable=False),
        sa.Column("reverses_id", sa.UUID(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "shift_slot IN ('AM', 'PM', 'FULL')", name=op.f("ck_attendance_logs_shift_slot_valid")
        ),
        sa.CheckConstraint(
            "source IN ('VOICE', 'WHATSAPP', 'WEB', 'IMPORT')", name=op.f("ck_attendance_logs_source_valid")
        ),
        sa.CheckConstraint("status IN ('PRESENT', 'ABSENT')", name=op.f("ck_attendance_logs_status_valid")),
        sa.CheckConstraint("head_count > 0", name=op.f("ck_attendance_logs_head_count_positive")),
        sa.CheckConstraint(
            "worker_id IS NULL OR head_count = 1", name=op.f("ck_attendance_logs_named_worker_counts_once")
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "logged_by"], ["users.org_id", "users.id"], name="fk_attendance_logs_logged_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "reverses_id"],
            ["attendance_logs.org_id", "attendance_logs.id"],
            name="fk_attendance_logs_reverses_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_attendance_logs_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "worker_id"], ["workers.org_id", "workers.id"], name="fk_attendance_logs_worker_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_attendance_logs_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_attendance_logs")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_attendance_logs_org_id_id")),
        sa.UniqueConstraint("reverses_id", name=op.f("uq_attendance_logs_reverses_id")),
    )
    op.create_index(
        "ix_attendance_logs_day", "attendance_logs", ["org_id", "site_id", "work_date"], unique=False
    )
    op.create_index("ix_attendance_logs_logged_by", "attendance_logs", ["org_id", "logged_by"], unique=False)
    op.create_index("ix_attendance_logs_site_id", "attendance_logs", ["org_id", "site_id"], unique=False)
    op.create_index("ix_attendance_logs_worker_id", "attendance_logs", ["org_id", "worker_id"], unique=False)
    op.create_table(
        "conversation_turns",
        sa.Column("session_id", sa.UUID(), nullable=False),
        sa.Column("turn_no", sa.Integer(), nullable=False),
        sa.Column("speaker", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("lang", sa.Text(), nullable=True),
        sa.Column("intent", sa.Text(), nullable=True),
        sa.Column("media_id", sa.UUID(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("lang IN ('en', 'hi', 'mr')", name=op.f("ck_conversation_turns_lang_valid")),
        sa.CheckConstraint(
            "speaker IN ('USER', 'ASSISTANT')", name=op.f("ck_conversation_turns_speaker_valid")
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "media_id"],
            ["media_evidence.org_id", "media_evidence.id"],
            name="fk_conversation_turns_media_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "session_id"],
            ["conversation_sessions.org_id", "conversation_sessions.id"],
            name="fk_conversation_turns_session_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_conversation_turns_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversation_turns")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_conversation_turns_org_id_id")),
        sa.UniqueConstraint(
            "org_id", "session_id", "turn_no", name=op.f("uq_conversation_turns_org_id_session_id_turn_no")
        ),
    )
    op.create_index(
        "ix_conversation_turns_media_id", "conversation_turns", ["org_id", "media_id"], unique=False
    )
    op.create_index(
        "ix_conversation_turns_session_id", "conversation_turns", ["org_id", "session_id"], unique=False
    )
    op.create_table(
        "curing_records",
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("curing_date", sa.Date(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("was_cured", sa.Boolean(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("logged_by", sa.UUID(), nullable=False),
        sa.Column("reverses_id", sa.UUID(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "method IN ('PONDING', 'SPRINKLING', 'WET_COVER', 'COMPOUND', 'OTHER')",
            name=op.f("ck_curing_records_method_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "logged_by"], ["users.org_id", "users.id"], name="fk_curing_records_logged_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "reverses_id"],
            ["curing_records.org_id", "curing_records.id"],
            name="fk_curing_records_reverses_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_curing_records_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "task_id"], ["tasks_boq.org_id", "tasks_boq.id"], name="fk_curing_records_task_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_curing_records_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_curing_records")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_curing_records_org_id_id")),
        sa.UniqueConstraint("reverses_id", name=op.f("uq_curing_records_reverses_id")),
    )
    op.create_index(
        "ix_curing_records_day", "curing_records", ["org_id", "task_id", "curing_date"], unique=False
    )
    op.create_index("ix_curing_records_logged_by", "curing_records", ["org_id", "logged_by"], unique=False)
    op.create_index("ix_curing_records_site_id", "curing_records", ["org_id", "site_id"], unique=False)
    op.create_index("ix_curing_records_task_id", "curing_records", ["org_id", "task_id"], unique=False)
    op.create_table(
        "evidence_links",
        sa.Column("media_id", sa.UUID(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.UUID(), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "media_id"],
            ["media_evidence.org_id", "media_evidence.id"],
            name="fk_evidence_links_media_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_evidence_links_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_links")),
        sa.UniqueConstraint(
            "org_id",
            "media_id",
            "entity_type",
            "entity_id",
            name=op.f("uq_evidence_links_org_id_media_id_entity_type_entity_id"),
        ),
    )
    op.create_index(
        "ix_evidence_links_entity", "evidence_links", ["org_id", "entity_type", "entity_id"], unique=False
    )
    op.create_index("ix_evidence_links_media_id", "evidence_links", ["org_id", "media_id"], unique=False)
    op.create_table(
        "pending_actions",
        sa.Column("session_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("action_type", sa.Text(), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('AWAITING_CLARIFICATION', 'AWAITING_CONFIRMATION', 'EXECUTED', 'CANCELLED', 'EXPIRED', 'FAILED')",
            name=op.f("ck_pending_actions_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "session_id"],
            ["conversation_sessions.org_id", "conversation_sessions.id"],
            name="fk_pending_actions_session_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "user_id"], ["users.org_id", "users.id"], name="fk_pending_actions_user_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_pending_actions_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pending_actions")),
    )
    op.create_index(
        "ix_pending_actions_expiry",
        "pending_actions",
        ["expires_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('AWAITING_CLARIFICATION', 'AWAITING_CONFIRMATION')"),
    )
    op.create_index(
        "ix_pending_actions_session_id", "pending_actions", ["org_id", "session_id"], unique=False
    )
    op.create_index("ix_pending_actions_user_id", "pending_actions", ["org_id", "user_id"], unique=False)
    op.create_index(
        "one_active_action",
        "pending_actions",
        ["org_id", "session_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('AWAITING_CLARIFICATION', 'AWAITING_CONFIRMATION')"),
    )
    op.create_table(
        "progress_logs",
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("log_date", sa.Date(), nullable=False),
        sa.Column("output_qty", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("logged_by", sa.UUID(), nullable=False),
        sa.Column("reverses_id", sa.UUID(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "source IN ('VOICE', 'WHATSAPP', 'WEB', 'IMPORT')", name=op.f("ck_progress_logs_source_valid")
        ),
        sa.CheckConstraint(
            "CASE WHEN reverses_id IS NULL THEN output_qty >= 0 ELSE output_qty <= 0 END",
            name=op.f("ck_progress_logs_output_qty_sign"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "logged_by"], ["users.org_id", "users.id"], name="fk_progress_logs_logged_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "reverses_id"],
            ["progress_logs.org_id", "progress_logs.id"],
            name="fk_progress_logs_reverses_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_progress_logs_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "task_id"], ["tasks_boq.org_id", "tasks_boq.id"], name="fk_progress_logs_task_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_progress_logs_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_progress_logs")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_progress_logs_org_id_id")),
        sa.UniqueConstraint("reverses_id", name=op.f("uq_progress_logs_reverses_id")),
    )
    op.create_index("ix_progress_logs_day", "progress_logs", ["org_id", "site_id", "log_date"], unique=False)
    op.create_index("ix_progress_logs_logged_by", "progress_logs", ["org_id", "logged_by"], unique=False)
    op.create_index("ix_progress_logs_site_id", "progress_logs", ["org_id", "site_id"], unique=False)
    op.create_index("ix_progress_logs_task_id", "progress_logs", ["org_id", "task_id"], unique=False)
    op.create_table(
        "purchase_order_lines",
        sa.Column("purchase_order_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("material_id", sa.UUID(), nullable=False),
        sa.Column("unit_id", sa.UUID(), nullable=False),
        sa.Column("ordered_qty", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("rate", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("ordered_qty > 0", name=op.f("ck_purchase_order_lines_ordered_qty_positive")),
        sa.CheckConstraint("rate >= 0", name=op.f("ck_purchase_order_lines_rate_not_negative")),
        sa.ForeignKeyConstraint(
            ["org_id", "material_id"],
            ["materials.org_id", "materials.id"],
            name="fk_purchase_order_lines_material_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "purchase_order_id"],
            ["purchase_orders.org_id", "purchase_orders.id"],
            name="fk_purchase_order_lines_purchase_order_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_purchase_order_lines_org_id")
        ),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], name=op.f("fk_purchase_order_lines_unit_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_order_lines")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_purchase_order_lines_org_id_id")),
        sa.UniqueConstraint(
            "org_id",
            "purchase_order_id",
            "line_no",
            name=op.f("uq_purchase_order_lines_org_id_purchase_order_id_line_no"),
        ),
    )
    op.create_index(
        "ix_purchase_order_lines_material_id", "purchase_order_lines", ["org_id", "material_id"], unique=False
    )
    op.create_index(
        "ix_purchase_order_lines_purchase_order_id",
        "purchase_order_lines",
        ["org_id", "purchase_order_id"],
        unique=False,
    )
    op.create_table(
        "receipts",
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("vendor_id", sa.UUID(), nullable=False),
        sa.Column("purchase_order_id", sa.UUID(), nullable=True),
        sa.Column("challan_no", sa.Text(), nullable=True),
        sa.Column("received_on", sa.Date(), nullable=False),
        sa.Column("received_by", sa.UUID(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("reverses_id", sa.UUID(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "purchase_order_id"],
            ["purchase_orders.org_id", "purchase_orders.id"],
            name="fk_receipts_purchase_order_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "received_by"], ["users.org_id", "users.id"], name="fk_receipts_received_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "reverses_id"], ["receipts.org_id", "receipts.id"], name="fk_receipts_reverses_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_receipts_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "vendor_id"], ["vendors.org_id", "vendors.id"], name="fk_receipts_vendor_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_receipts_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_receipts")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_receipts_org_id_id")),
        sa.UniqueConstraint("reverses_id", name=op.f("uq_receipts_reverses_id")),
    )
    op.create_index("ix_receipts_day", "receipts", ["org_id", "site_id", "received_on"], unique=False)
    op.create_index(
        "ix_receipts_purchase_order_id", "receipts", ["org_id", "purchase_order_id"], unique=False
    )
    op.create_index("ix_receipts_received_by", "receipts", ["org_id", "received_by"], unique=False)
    op.create_index("ix_receipts_site_id", "receipts", ["org_id", "site_id"], unique=False)
    op.create_index("ix_receipts_vendor_id", "receipts", ["org_id", "vendor_id"], unique=False)
    op.create_table(
        "risk_case_signals",
        sa.Column("risk_case_id", sa.UUID(), nullable=False),
        sa.Column("risk_signal_id", sa.UUID(), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "risk_case_id"],
            ["risk_cases.org_id", "risk_cases.id"],
            name="fk_risk_case_signals_risk_case_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "risk_signal_id"],
            ["risk_signals.org_id", "risk_signals.id"],
            name="fk_risk_case_signals_risk_signal_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_risk_case_signals_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_risk_case_signals")),
        sa.UniqueConstraint(
            "org_id",
            "risk_case_id",
            "risk_signal_id",
            name=op.f("uq_risk_case_signals_org_id_risk_case_id_risk_signal_id"),
        ),
    )
    op.create_index(
        "ix_risk_case_signals_risk_case_id", "risk_case_signals", ["org_id", "risk_case_id"], unique=False
    )
    op.create_index(
        "ix_risk_case_signals_risk_signal_id", "risk_case_signals", ["org_id", "risk_signal_id"], unique=False
    )
    op.create_table(
        "site_assignments",
        sa.Column("worker_id", sa.UUID(), nullable=False),
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=True),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("shift_slot", sa.Text(), server_default="FULL", nullable=False),
        sa.Column(
            "day_fraction", sa.Numeric(precision=2, scale=1), server_default=sa.text("1"), nullable=False
        ),
        sa.Column("status", sa.Text(), server_default="PLANNED", nullable=False),
        sa.Column("assigned_by", sa.UUID(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        postgresql.ExcludeConstraint(
            (sa.text("org_id"), "="),
            (sa.text("worker_id"), "="),
            (sa.text("work_date"), "="),
            (
                sa.text(
                    "(CASE shift_slot WHEN 'AM' THEN int4range(0, 1) WHEN 'PM' THEN int4range(1, 2) ELSE int4range(0, 2) END)"
                ),
                "&&",
            ),
            where=sa.text("status <> 'CANCELLED'"),
            using="gist",
            name="no_worker_double_booking",
        ),
        sa.CheckConstraint(
            "day_fraction = CASE shift_slot WHEN 'FULL' THEN 1 ELSE 0.5 END",
            name=op.f("ck_site_assignments_day_fraction_matches_slot"),
        ),
        sa.CheckConstraint(
            "shift_slot IN ('AM', 'PM', 'FULL')", name=op.f("ck_site_assignments_shift_slot_valid")
        ),
        sa.CheckConstraint(
            "status IN ('PLANNED', 'CONFIRMED', 'CANCELLED')", name=op.f("ck_site_assignments_status_valid")
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "assigned_by"], ["users.org_id", "users.id"], name="fk_site_assignments_assigned_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_site_assignments_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "task_id"], ["tasks_boq.org_id", "tasks_boq.id"], name="fk_site_assignments_task_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "worker_id"], ["workers.org_id", "workers.id"], name="fk_site_assignments_worker_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_site_assignments_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_assignments")),
    )
    op.create_index(
        "ix_site_assignments_assigned_by", "site_assignments", ["org_id", "assigned_by"], unique=False
    )
    op.create_index(
        "ix_site_assignments_day", "site_assignments", ["org_id", "site_id", "work_date"], unique=False
    )
    op.create_index("ix_site_assignments_site_id", "site_assignments", ["org_id", "site_id"], unique=False)
    op.create_index("ix_site_assignments_task_id", "site_assignments", ["org_id", "task_id"], unique=False)
    op.create_index(
        "ix_site_assignments_worker_id", "site_assignments", ["org_id", "worker_id"], unique=False
    )
    op.create_table(
        "site_equipment",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("equipment_type", sa.Text(), nullable=False),
        sa.Column("home_site_id", sa.UUID(), nullable=True),
        sa.Column("is_shared", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("status", sa.Text(), server_default="AVAILABLE", nullable=False),
        sa.Column("daily_rental_alt_cost", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("operator_worker_id", sa.UUID(), nullable=True),
        sa.Column("external_key", sa.Text(), nullable=True),
        sa.Column(
            "data_source_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('AVAILABLE', 'IN_USE', 'BREAKDOWN', 'MAINTENANCE', 'RETIRED')",
            name=op.f("ck_site_equipment_status_valid"),
        ),
        sa.CheckConstraint(
            "daily_rental_alt_cost >= 0", name=op.f("ck_site_equipment_rental_cost_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "home_site_id"], ["sites.org_id", "sites.id"], name="fk_site_equipment_home_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "operator_worker_id"],
            ["workers.org_id", "workers.id"],
            name="fk_site_equipment_operator_worker_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_site_equipment_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_equipment")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_site_equipment_org_id_id")),
    )
    op.create_index(
        "ix_site_equipment_home_site_id", "site_equipment", ["org_id", "home_site_id"], unique=False
    )
    op.create_index(
        "ix_site_equipment_operator_worker_id",
        "site_equipment",
        ["org_id", "operator_worker_id"],
        unique=False,
    )
    op.create_index(
        "uq_site_equipment_external_key",
        "site_equipment",
        ["org_id", "external_key"],
        unique=True,
        postgresql_where=sa.text("external_key IS NOT NULL"),
    )
    op.create_table(
        "site_expenses",
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("expense_date", sa.Date(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("petty_cash_flag", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("paid_to", sa.Text(), nullable=True),
        sa.Column("vendor_id", sa.UUID(), nullable=True),
        sa.Column("media_id", sa.UUID(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("logged_by", sa.UUID(), nullable=False),
        sa.Column("reverses_id", sa.UUID(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "category IN ('DIESEL', 'FREIGHT', 'WATER', 'MEDICAL_MISC', 'OTHER')",
            name=op.f("ck_site_expenses_category_valid"),
        ),
        sa.CheckConstraint(
            "CASE WHEN reverses_id IS NULL THEN amount >= 0 ELSE amount <= 0 END",
            name=op.f("ck_site_expenses_amount_sign"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "logged_by"], ["users.org_id", "users.id"], name="fk_site_expenses_logged_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "media_id"],
            ["media_evidence.org_id", "media_evidence.id"],
            name="fk_site_expenses_media_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "reverses_id"],
            ["site_expenses.org_id", "site_expenses.id"],
            name="fk_site_expenses_reverses_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_site_expenses_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "vendor_id"], ["vendors.org_id", "vendors.id"], name="fk_site_expenses_vendor_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_site_expenses_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_expenses")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_site_expenses_org_id_id")),
        sa.UniqueConstraint("reverses_id", name=op.f("uq_site_expenses_reverses_id")),
    )
    op.create_index(
        "ix_site_expenses_day", "site_expenses", ["org_id", "site_id", "expense_date"], unique=False
    )
    op.create_index("ix_site_expenses_logged_by", "site_expenses", ["org_id", "logged_by"], unique=False)
    op.create_index("ix_site_expenses_media_id", "site_expenses", ["org_id", "media_id"], unique=False)
    op.create_index("ix_site_expenses_site_id", "site_expenses", ["org_id", "site_id"], unique=False)
    op.create_index("ix_site_expenses_vendor_id", "site_expenses", ["org_id", "vendor_id"], unique=False)
    op.create_table(
        "vendor_bills",
        sa.Column("vendor_id", sa.UUID(), nullable=False),
        sa.Column("purchase_order_id", sa.UUID(), nullable=True),
        sa.Column("invoice_no", sa.Text(), nullable=False),
        sa.Column("invoice_date", sa.Date(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("subtotal", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "tax_amount", sa.Numeric(precision=14, scale=2), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("total_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("status", sa.Text(), server_default="RECEIVED", nullable=False),
        sa.Column("approved_by", sa.UUID(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status <> 'APPROVED' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)",
            name=op.f("ck_vendor_bills_approved_has_approver"),
        ),
        sa.CheckConstraint(
            "status IN ('RECEIVED', 'MATCHED', 'DISPUTED', 'APPROVED', 'PAID', 'CANCELLED')",
            name=op.f("ck_vendor_bills_status_valid"),
        ),
        sa.CheckConstraint(
            "subtotal >= 0 AND tax_amount >= 0 AND total_amount >= 0",
            name=op.f("ck_vendor_bills_amounts_not_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "approved_by"], ["users.org_id", "users.id"], name="fk_vendor_bills_approved_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "purchase_order_id"],
            ["purchase_orders.org_id", "purchase_orders.id"],
            name="fk_vendor_bills_purchase_order_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "vendor_id"], ["vendors.org_id", "vendors.id"], name="fk_vendor_bills_vendor_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_vendor_bills_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vendor_bills")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_vendor_bills_org_id_id")),
        sa.UniqueConstraint(
            "org_id", "vendor_id", "invoice_no", name=op.f("uq_vendor_bills_org_id_vendor_id_invoice_no")
        ),
    )
    op.create_index("ix_vendor_bills_approved_by", "vendor_bills", ["org_id", "approved_by"], unique=False)
    op.create_index("ix_vendor_bills_due", "vendor_bills", ["org_id", "status", "due_on"], unique=False)
    op.create_index(
        "ix_vendor_bills_purchase_order_id", "vendor_bills", ["org_id", "purchase_order_id"], unique=False
    )
    op.create_index("ix_vendor_bills_vendor_id", "vendor_bills", ["org_id", "vendor_id"], unique=False)
    op.create_table(
        "whatsapp_messages",
        sa.Column("wa_message_id", sa.Text(), nullable=True),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("phone", sa.Text(), nullable=False),
        sa.Column("message_type", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("media_id", sa.UUID(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "direction IN ('INBOUND', 'OUTBOUND')", name=op.f("ck_whatsapp_messages_direction_valid")
        ),
        sa.CheckConstraint(
            "status IN ('RECEIVED', 'QUEUED', 'SENT', 'DELIVERED', 'READ', 'FAILED')",
            name=op.f("ck_whatsapp_messages_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "media_id"],
            ["media_evidence.org_id", "media_evidence.id"],
            name="fk_whatsapp_messages_media_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "user_id"], ["users.org_id", "users.id"], name="fk_whatsapp_messages_user_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_whatsapp_messages_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_whatsapp_messages")),
        sa.UniqueConstraint(
            "wa_message_id", "direction", name=op.f("uq_whatsapp_messages_wa_message_id_direction")
        ),
    )
    op.create_index(
        "ix_whatsapp_messages_media_id", "whatsapp_messages", ["org_id", "media_id"], unique=False
    )
    op.create_index("ix_whatsapp_messages_user_id", "whatsapp_messages", ["org_id", "user_id"], unique=False)
    op.create_table(
        "ai_extractions",
        sa.Column("media_id", sa.UUID(), nullable=True),
        sa.Column("turn_id", sa.UUID(), nullable=True),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("model_id", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("input_hash", sa.Text(), nullable=False),
        sa.Column(
            "output",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("mode IN ('LIVE', 'REPLAY')", name=op.f("ck_ai_extractions_mode_valid")),
        sa.CheckConstraint("confidence BETWEEN 0 AND 1", name=op.f("ck_ai_extractions_confidence_range")),
        sa.ForeignKeyConstraint(
            ["org_id", "media_id"],
            ["media_evidence.org_id", "media_evidence.id"],
            name="fk_ai_extractions_media_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "turn_id"],
            ["conversation_turns.org_id", "conversation_turns.id"],
            name="fk_ai_extractions_turn_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_ai_extractions_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_extractions")),
    )
    op.create_index("ix_ai_extractions_input", "ai_extractions", ["org_id", "input_hash"], unique=False)
    op.create_index("ix_ai_extractions_media_id", "ai_extractions", ["org_id", "media_id"], unique=False)
    op.create_index("ix_ai_extractions_turn_id", "ai_extractions", ["org_id", "turn_id"], unique=False)
    op.create_table(
        "delivery_handshakes",
        sa.Column("purchase_order_id", sa.UUID(), nullable=False),
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("receipt_id", sa.UUID(), nullable=True),
        sa.Column("step", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("vehicle_no", sa.Text(), nullable=True),
        sa.Column("media_id", sa.UUID(), nullable=True),
        sa.Column("confirmed_by", sa.UUID(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "step IN ('DISPATCHED', 'ARRIVED', 'ACCEPTED', 'REJECTED')",
            name=op.f("ck_delivery_handshakes_step_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "confirmed_by"],
            ["users.org_id", "users.id"],
            name="fk_delivery_handshakes_confirmed_by",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "media_id"],
            ["media_evidence.org_id", "media_evidence.id"],
            name="fk_delivery_handshakes_media_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "purchase_order_id"],
            ["purchase_orders.org_id", "purchase_orders.id"],
            name="fk_delivery_handshakes_purchase_order_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "receipt_id"],
            ["receipts.org_id", "receipts.id"],
            name="fk_delivery_handshakes_receipt_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_delivery_handshakes_site_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_delivery_handshakes_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_delivery_handshakes")),
        sa.UniqueConstraint(
            "org_id",
            "purchase_order_id",
            "vehicle_no",
            "step",
            "occurred_at",
            name=op.f("uq_delivery_handshakes_org_id_purchase_order_id_vehicle_no_step_occurred_at"),
        ),
    )
    op.create_index(
        "ix_delivery_handshakes_confirmed_by", "delivery_handshakes", ["org_id", "confirmed_by"], unique=False
    )
    op.create_index(
        "ix_delivery_handshakes_media_id", "delivery_handshakes", ["org_id", "media_id"], unique=False
    )
    op.create_index(
        "ix_delivery_handshakes_purchase_order_id",
        "delivery_handshakes",
        ["org_id", "purchase_order_id"],
        unique=False,
    )
    op.create_index(
        "ix_delivery_handshakes_receipt_id", "delivery_handshakes", ["org_id", "receipt_id"], unique=False
    )
    op.create_index(
        "ix_delivery_handshakes_site_id", "delivery_handshakes", ["org_id", "site_id"], unique=False
    )
    op.create_table(
        "equipment_assignments",
        sa.Column("equipment_id", sa.UUID(), nullable=False),
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=True),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("shift_slot", sa.Text(), server_default="FULL", nullable=False),
        sa.Column("status", sa.Text(), server_default="PLANNED", nullable=False),
        sa.Column("assigned_by", sa.UUID(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        postgresql.ExcludeConstraint(
            (sa.text("org_id"), "="),
            (sa.text("equipment_id"), "="),
            (sa.text("work_date"), "="),
            (
                sa.text(
                    "(CASE shift_slot WHEN 'AM' THEN int4range(0, 1) WHEN 'PM' THEN int4range(1, 2) ELSE int4range(0, 2) END)"
                ),
                "&&",
            ),
            where=sa.text("status <> 'CANCELLED'"),
            using="gist",
            name="no_equipment_double_booking",
        ),
        sa.CheckConstraint(
            "shift_slot IN ('AM', 'PM', 'FULL')", name=op.f("ck_equipment_assignments_shift_slot_valid")
        ),
        sa.CheckConstraint(
            "status IN ('PLANNED', 'CONFIRMED', 'CANCELLED')",
            name=op.f("ck_equipment_assignments_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "assigned_by"],
            ["users.org_id", "users.id"],
            name="fk_equipment_assignments_assigned_by",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "equipment_id"],
            ["site_equipment.org_id", "site_equipment.id"],
            name="fk_equipment_assignments_equipment_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_equipment_assignments_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "task_id"],
            ["tasks_boq.org_id", "tasks_boq.id"],
            name="fk_equipment_assignments_task_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_equipment_assignments_org_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_equipment_assignments")),
    )
    op.create_index(
        "ix_equipment_assignments_assigned_by",
        "equipment_assignments",
        ["org_id", "assigned_by"],
        unique=False,
    )
    op.create_index(
        "ix_equipment_assignments_day",
        "equipment_assignments",
        ["org_id", "site_id", "work_date"],
        unique=False,
    )
    op.create_index(
        "ix_equipment_assignments_equipment_id",
        "equipment_assignments",
        ["org_id", "equipment_id"],
        unique=False,
    )
    op.create_index(
        "ix_equipment_assignments_site_id", "equipment_assignments", ["org_id", "site_id"], unique=False
    )
    op.create_index(
        "ix_equipment_assignments_task_id", "equipment_assignments", ["org_id", "task_id"], unique=False
    )
    op.create_table(
        "payment_obligations",
        sa.Column("project_id", sa.UUID(), nullable=True),
        sa.Column("site_id", sa.UUID(), nullable=True),
        sa.Column("obligation_type", sa.Text(), nullable=False),
        sa.Column("vendor_bill_id", sa.UUID(), nullable=True),
        sa.Column("funding_tranche_id", sa.UUID(), nullable=True),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), server_default="PENDING", nullable=False),
        sa.Column("approved_by", sa.UUID(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_on", sa.Date(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "obligation_type IN ('WAGES', 'VENDOR_BILL', 'RENTAL', 'OTHER')",
            name=op.f("ck_payment_obligations_obligation_type_valid"),
        ),
        sa.CheckConstraint(
            "status <> 'APPROVED' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)",
            name=op.f("ck_payment_obligations_approved_has_approver"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'PAID', 'CANCELLED')",
            name=op.f("ck_payment_obligations_status_valid"),
        ),
        sa.CheckConstraint("amount > 0", name=op.f("ck_payment_obligations_amount_positive")),
        sa.ForeignKeyConstraint(
            ["org_id", "approved_by"], ["users.org_id", "users.id"], name="fk_payment_obligations_approved_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "funding_tranche_id"],
            ["funding_tranches.org_id", "funding_tranches.id"],
            name="fk_payment_obligations_funding_tranche_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "project_id"],
            ["projects.org_id", "projects.id"],
            name="fk_payment_obligations_project_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_payment_obligations_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "vendor_bill_id"],
            ["vendor_bills.org_id", "vendor_bills.id"],
            name="fk_payment_obligations_vendor_bill_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_payment_obligations_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payment_obligations")),
    )
    op.create_index(
        "ix_payment_obligations_approved_by", "payment_obligations", ["org_id", "approved_by"], unique=False
    )
    op.create_index(
        "ix_payment_obligations_due", "payment_obligations", ["org_id", "status", "due_on"], unique=False
    )
    op.create_index(
        "ix_payment_obligations_funding_tranche_id",
        "payment_obligations",
        ["org_id", "funding_tranche_id"],
        unique=False,
    )
    op.create_index(
        "ix_payment_obligations_project_id", "payment_obligations", ["org_id", "project_id"], unique=False
    )
    op.create_index(
        "ix_payment_obligations_site_id", "payment_obligations", ["org_id", "site_id"], unique=False
    )
    op.create_index(
        "ix_payment_obligations_vendor_bill_id",
        "payment_obligations",
        ["org_id", "vendor_bill_id"],
        unique=False,
    )
    op.create_table(
        "receipt_lines",
        sa.Column("receipt_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("purchase_order_line_id", sa.UUID(), nullable=True),
        sa.Column("material_id", sa.UUID(), nullable=False),
        sa.Column("unit_id", sa.UUID(), nullable=False),
        sa.Column("received_qty", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column(
            "rejected_qty", sa.Numeric(precision=14, scale=3), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("accepted_qty_base", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "material_id"],
            ["materials.org_id", "materials.id"],
            name="fk_receipt_lines_material_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "purchase_order_line_id"],
            ["purchase_order_lines.org_id", "purchase_order_lines.id"],
            name="fk_receipt_lines_purchase_order_line_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "receipt_id"], ["receipts.org_id", "receipts.id"], name="fk_receipt_lines_receipt_id"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_receipt_lines_org_id")),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], name=op.f("fk_receipt_lines_unit_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_receipt_lines")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_receipt_lines_org_id_id")),
        sa.UniqueConstraint(
            "org_id", "receipt_id", "line_no", name=op.f("uq_receipt_lines_org_id_receipt_id_line_no")
        ),
    )
    op.create_index("ix_receipt_lines_material_id", "receipt_lines", ["org_id", "material_id"], unique=False)
    op.create_index(
        "ix_receipt_lines_purchase_order_line_id",
        "receipt_lines",
        ["org_id", "purchase_order_line_id"],
        unique=False,
    )
    op.create_index("ix_receipt_lines_receipt_id", "receipt_lines", ["org_id", "receipt_id"], unique=False)
    op.create_table(
        "vendor_bill_lines",
        sa.Column("vendor_bill_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("purchase_order_line_id", sa.UUID(), nullable=True),
        sa.Column("material_id", sa.UUID(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("unit_id", sa.UUID(), nullable=False),
        sa.Column("billed_qty", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("rate", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("tax_rate", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "billed_qty >= 0 AND rate >= 0 AND amount >= 0",
            name=op.f("ck_vendor_bill_lines_values_not_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_id"],
            ["materials.org_id", "materials.id"],
            name="fk_vendor_bill_lines_material_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "purchase_order_line_id"],
            ["purchase_order_lines.org_id", "purchase_order_lines.id"],
            name="fk_vendor_bill_lines_purchase_order_line_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "vendor_bill_id"],
            ["vendor_bills.org_id", "vendor_bills.id"],
            name="fk_vendor_bill_lines_vendor_bill_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_vendor_bill_lines_org_id")),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], name=op.f("fk_vendor_bill_lines_unit_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vendor_bill_lines")),
        sa.UniqueConstraint(
            "org_id",
            "vendor_bill_id",
            "line_no",
            name=op.f("uq_vendor_bill_lines_org_id_vendor_bill_id_line_no"),
        ),
    )
    op.create_index(
        "ix_vendor_bill_lines_material_id", "vendor_bill_lines", ["org_id", "material_id"], unique=False
    )
    op.create_index(
        "ix_vendor_bill_lines_purchase_order_line_id",
        "vendor_bill_lines",
        ["org_id", "purchase_order_line_id"],
        unique=False,
    )
    op.create_index(
        "ix_vendor_bill_lines_vendor_bill_id", "vendor_bill_lines", ["org_id", "vendor_bill_id"], unique=False
    )
    op.create_table(
        "inventory_events",
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column("material_id", sa.UUID(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("qty_delta_base", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("receipt_line_id", sa.UUID(), nullable=True),
        sa.Column("transfer_id", sa.UUID(), nullable=True),
        sa.Column("stock_count_id", sa.UUID(), nullable=True),
        sa.Column("task_id", sa.UUID(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("logged_by", sa.UUID(), nullable=False),
        sa.Column("reverses_id", sa.UUID(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "(event_type = 'REVERSAL') = (reverses_id IS NOT NULL)",
            name=op.f("ck_inventory_events_reversal_has_original"),
        ),
        sa.CheckConstraint(
            "CASE WHEN event_type IN ('OPENING', 'RECEIPT', 'TRANSFER_IN') THEN qty_delta_base > 0 WHEN event_type IN ('CONSUMPTION', 'WASTAGE', 'TRANSFER_OUT') THEN qty_delta_base < 0 ELSE true END",
            name=op.f("ck_inventory_events_qty_delta_direction"),
        ),
        sa.CheckConstraint(
            "event_type IN ('OPENING', 'RECEIPT', 'CONSUMPTION', 'WASTAGE', 'TRANSFER_OUT', 'TRANSFER_IN', 'ADJUSTMENT', 'REVERSAL')",
            name=op.f("ck_inventory_events_event_type_valid"),
        ),
        sa.CheckConstraint("qty_delta_base <> 0", name=op.f("ck_inventory_events_qty_delta_not_zero")),
        sa.ForeignKeyConstraint(
            ["org_id", "logged_by"], ["users.org_id", "users.id"], name="fk_inventory_events_logged_by"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_id"],
            ["materials.org_id", "materials.id"],
            name="fk_inventory_events_material_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "receipt_line_id"],
            ["receipt_lines.org_id", "receipt_lines.id"],
            name="fk_inventory_events_receipt_line_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "reverses_id"],
            ["inventory_events.org_id", "inventory_events.id"],
            name="fk_inventory_events_reverses_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["sites.org_id", "sites.id"], name="fk_inventory_events_site_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "stock_count_id"],
            ["stock_counts.org_id", "stock_counts.id"],
            name="fk_inventory_events_stock_count_id",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "task_id"], ["tasks_boq.org_id", "tasks_boq.id"], name="fk_inventory_events_task_id"
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "transfer_id"],
            ["stock_transfers.org_id", "stock_transfers.id"],
            name="fk_inventory_events_transfer_id",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_inventory_events_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_events")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_inventory_events_org_id_id")),
        sa.UniqueConstraint("reverses_id", name=op.f("uq_inventory_events_reverses_id")),
    )
    op.create_index(
        "ix_inventory_events_logged_by", "inventory_events", ["org_id", "logged_by"], unique=False
    )
    op.create_index(
        "ix_inventory_events_material_id", "inventory_events", ["org_id", "material_id"], unique=False
    )
    op.create_index(
        "ix_inventory_events_receipt_line_id", "inventory_events", ["org_id", "receipt_line_id"], unique=False
    )
    op.create_index("ix_inventory_events_site_id", "inventory_events", ["org_id", "site_id"], unique=False)
    op.create_index(
        "ix_inventory_events_stock",
        "inventory_events",
        ["org_id", "site_id", "material_id", "event_date"],
        unique=False,
    )
    op.create_index(
        "ix_inventory_events_stock_count_id", "inventory_events", ["org_id", "stock_count_id"], unique=False
    )
    op.create_index("ix_inventory_events_task_id", "inventory_events", ["org_id", "task_id"], unique=False)
    op.create_index(
        "ix_inventory_events_transfer_id", "inventory_events", ["org_id", "transfer_id"], unique=False
    )
