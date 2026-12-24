#!/bin/sh
# Creates or updates the database roles. Idempotent; runs as the superuser before Alembic.
#
#   migration_owner  owns the database and schema, runs migrations
#   app_user         runtime role: owns nothing, no BYPASSRLS
#   outbox_relay     login limited to outbox_events
#   auth_definer     cannot log in; will own the SECURITY DEFINER auth_lookup() function
#
# Why auth_definer exists: FORCE ROW LEVEL SECURITY also binds the table owner, so an
# auth_lookup() owned by migration_owner would find no user before a tenant is known.
# The migration gives auth_definer SELECT on four columns of users, plus a policy naming
# only that role, so that no role needs BYPASSRLS.
#
# Table grants belong to the migration, where the tables are created.
set -eu

: "${MIGRATION_DB_PASSWORD:?}" "${APP_DB_PASSWORD:?}" "${OUTBOX_DB_PASSWORD:?}" "${PGDATABASE:?}"

# Passwords reach psql through \getenv, so they never appear in a process list.
export PGOPTIONS='-c client_min_messages=warning'
psql --no-psqlrc --quiet --set=ON_ERROR_STOP=1 <<'SQL'
\getenv migration_pw MIGRATION_DB_PASSWORD
\getenv app_pw APP_DB_PASSWORD
\getenv outbox_pw OUTBOX_DB_PASSWORD
\getenv db PGDATABASE

BEGIN;

SELECT format('CREATE ROLE %I', r.name)
FROM (VALUES ('migration_owner'), ('app_user'), ('outbox_relay'), ('auth_definer')) AS r(name)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r.name)
\gexec

-- Privileged attributes are off by default. They are checked below instead of being reset
-- here, because managed services such as Cloud SQL let only a real superuser name them.
ALTER ROLE migration_owner LOGIN PASSWORD :'migration_pw';
ALTER ROLE app_user        LOGIN PASSWORD :'app_pw';
ALTER ROLE outbox_relay    LOGIN PASSWORD :'outbox_pw';

DO $$
DECLARE
  privileged text;
BEGIN
  SELECT string_agg(rolname, ', ') INTO privileged
  FROM pg_roles
  WHERE rolname IN ('migration_owner', 'app_user', 'outbox_relay', 'auth_definer')
    AND (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication);
  IF privileged IS NOT NULL THEN
    RAISE EXCEPTION 'these roles hold privileges they must not have: %', privileged;
  END IF;
END
$$;

-- Lets the migration hand auth_lookup() over to auth_definer.
GRANT auth_definer TO migration_owner;

-- Needed when the bootstrap login is not a superuser: only members may give ownership away.
GRANT migration_owner TO CURRENT_USER;
ALTER DATABASE :"db" OWNER TO migration_owner;

SET ROLE migration_owner;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO app_user, outbox_relay;
-- Schema public belongs to the database owner.
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO app_user, outbox_relay, auth_definer;
RESET ROLE;

COMMIT;
SQL

echo "Database roles are ready."
