"""Align database schema with runtime schema.py (Cookbook B) and auth_definer lookups.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.infrastructure.db import schema as runtime_schema

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    conn = op.get_bind()

    # Safety check: never wipe a database that already holds organisations or users.
    existing_tables = set(
        conn.execute(
            sa.text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ).scalars()
    )
    for guard_table in ("organizations", "users"):
        if guard_table in existing_tables:
            count = conn.execute(sa.text(f'SELECT count(*) FROM public."{guard_table}"')).scalar_one()
            if count > 0:
                raise RuntimeError(
                    f"Refusing to run destructive 0002 alignment: {guard_table} has {count} rows."
                )

    # 1. Drop old Cookbook A views and tables (keep alembic_version).
    views = conn.execute(
        sa.text("SELECT table_name FROM information_schema.views WHERE table_schema = 'public'")
    ).scalars().all()
    for view in views:
        conn.exec_driver_sql(f'DROP VIEW IF EXISTS public."{view}" CASCADE')

    for tbl in sorted(existing_tables - {"alembic_version"}):
        conn.exec_driver_sql(f'DROP TABLE IF EXISTS public."{tbl}" CASCADE')

    # 2. Drop old functions (parameter names/signatures differ from runtime schema).
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS public.auth_lookup(text)")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS public.auth_lookup_google(text)")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS public.auth_lookup_google(text, text)")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS public.worker_org_ids()")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS public.forbid_mutation() CASCADE")

    # 3. Create the 51 runtime tables directly from app.infrastructure.db.schema.
    runtime_schema.metadata.create_all(bind=conn)

    # 4. Enable and force row-level security on every runtime table.
    current_org = "NULLIF(current_setting('app.org_id', true), '')::uuid"
    for name in runtime_schema.metadata.tables:
        key = "id" if name == "orgs" else "org_id"
        conn.exec_driver_sql(f'ALTER TABLE public."{name}" ENABLE ROW LEVEL SECURITY')
        conn.exec_driver_sql(f'ALTER TABLE public."{name}" FORCE ROW LEVEL SECURITY')
        conn.exec_driver_sql(
            f'CREATE POLICY tenant_isolation ON public."{name}" TO app_user, migration_owner '
            f"USING ({key} = {current_org}) WITH CHECK ({key} = {current_org})"
        )

    # 5. Runtime grants: CRUD for app_user, except append-only ledgers and alembic_version.
    conn.exec_driver_sql("GRANT USAGE ON SCHEMA public TO app_user")
    conn.exec_driver_sql(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_user"
    )
    conn.exec_driver_sql("REVOKE ALL ON TABLE public.alembic_version FROM app_user")
    conn.exec_driver_sql(
        "REVOKE UPDATE, DELETE ON public.change_events, public.stock_ledger FROM app_user"
    )

    # 6. Narrow SECURITY DEFINER lookups owned by auth_definer (no BYPASSRLS anywhere).
    conn.exec_driver_sql(
        "GRANT SELECT (id, org_id, phone, google_sub, email) ON public.users TO auth_definer"
    )
    conn.exec_driver_sql(
        "CREATE POLICY auth_lookup_read ON public.users FOR SELECT TO auth_definer USING (true)"
    )
    conn.exec_driver_sql("GRANT SELECT (id) ON public.orgs TO auth_definer")
    conn.exec_driver_sql(
        "CREATE POLICY worker_orgs_read ON public.orgs FOR SELECT TO auth_definer USING (true)"
    )
    conn.exec_driver_sql("GRANT CREATE ON SCHEMA public TO auth_definer")

    conn.exec_driver_sql(
        """
        CREATE FUNCTION public.auth_lookup(p_phone text)
        RETURNS TABLE (user_id uuid, org_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
          SELECT u.id, u.org_id FROM public.users AS u WHERE u.phone = p_phone
        $$
        """
    )
    conn.exec_driver_sql(
        """
        CREATE FUNCTION public.auth_lookup_google(p_subject text, p_email text)
        RETURNS TABLE (user_id uuid, org_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
          SELECT u.id, u.org_id
          FROM public.users AS u
          WHERE u.google_sub = p_subject
             OR (u.google_sub IS NULL AND p_email IS NOT NULL AND lower(u.email) = lower(p_email))
          ORDER BY u.google_sub NULLS LAST
          LIMIT 1
        $$
        """
    )
    conn.exec_driver_sql(
        """
        CREATE FUNCTION public.worker_org_ids()
        RETURNS TABLE (org_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
          SELECT o.id FROM public.orgs AS o
        $$
        """
    )
    for sig in (
        "public.auth_lookup(text)",
        "public.auth_lookup_google(text, text)",
        "public.worker_org_ids()",
    ):
        conn.exec_driver_sql(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC")
        conn.exec_driver_sql(f"GRANT EXECUTE ON FUNCTION {sig} TO app_user")
        conn.exec_driver_sql(f"ALTER FUNCTION {sig} OWNER TO auth_definer")

    conn.exec_driver_sql("REVOKE CREATE ON SCHEMA public FROM auth_definer")


def downgrade() -> None:
    raise NotImplementedError(
        "Destructive schema alignment cannot be downgraded automatically; re-run 0001 on an empty DB."
    )
