# ADR 0001: Foundation decisions

Status: accepted for the initial schema.

The product architecture document numbers its decisions D-01 to D-13 and OD-01 to OD-15. That
document was not available when this file was written, so those numbers are **not mapped here**. Add
the matching number to each heading below once someone has the document at hand, and add any decision
that is missing.

## Decisions taken from the build specification

**Modular monolith.** One backend codebase runs as API, worker and beat. A small team gets one
deployment and real transactions across modules.

**Shared database with row-level security.** `org_id` on each tenant table, policies forced even for
the table owner, and the tenant set per transaction.

**Separate database roles.** `app_user`, `migration_owner` and `outbox_relay` have their own logins.

**Append-only ledgers with reversals.** Site records settle disputes, so history is never rewritten.

**Derived remaining quantity and stock.** Both are views. A stored `remaining_qty` would drift.

**Text with CHECK instead of enums.** Changing a list is an ordinary migration.

**Exact numeric types.** Money and quantities never pass through floating point.

**Half-day scheduling enforced by the database.** Exclusion constraints hold under concurrency, where
an application check would not.

**Transactional outbox.** Background work exists exactly when the change that caused it was committed.

**One beat.** `container_name` in Compose and a manual count of 1 on Cloud Run.

**53 core tables plus 4 extensions, 57 in total.** See [0001_extension_tables.md](0001_extension_tables.md).

**Fail fast in production.** Replay mode, the WhatsApp simulator and weak secrets stop the process
from starting.

## Decisions made while building

These filled gaps in the specification. Change them through a new migration if the architecture
document says otherwise.

**A fourth role, `auth_definer`.** Forced row-level security also binds the owner of a function's
tables, so a lookup owned by `migration_owner` would find no user. A role that cannot log in, with
access to six columns, avoids giving any role `BYPASSRLS`.

**A second lookup, `auth_lookup_google`.** Google sign-in has the same chicken-and-egg problem as phone.

**Phone numbers are unique across all organisations.** The lookup and WhatsApp both identify the
tenant from the phone number alone, so one number cannot belong to two companies.

**Composite tenant foreign keys.** See the architecture guide.

**Choice of the 17 core ledgers.** `progress_logs`, `curing_records`, `receipts`, `receipt_lines`,
`vendor_price_baselines`, `inventory_events`, `stock_counts`, `media_evidence`, `ai_extractions`,
`evidence_links`, `conversation_turns`, `risk_signals`, `risk_case_signals`, `approvals`,
`change_events`, `attendance_logs`, `delivery_handshakes`. The specification gives the number, not
the names.

**Columns, status values and most indexes.** Inferred from table names and the rules in the
specification. Every link between tables is indexed, plus the obvious date and status queries.

**Global rows.** The role list and the units are inserted by the first migration.

**`stock_balances` is maintained by application code**, not by a trigger, so that the code taking the
lock is also the code that explains a shortage to the user.
