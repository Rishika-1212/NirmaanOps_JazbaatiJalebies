# Architecture

NirmaanOps is a modular monolith: one FastAPI codebase that runs as an API, a Celery worker and a
Celery beat, with a Next.js front end.

```mermaid
flowchart LR
  user([Browser]) --> caddy[Caddy]
  wa([WhatsApp]) --> caddy
  caddy -->|/api, /ws| api[API]
  caddy -->|everything else| web[Next.js]
  api --> pg[(PostgreSQL 16)]
  api --> redis[(Redis 7)]
  beat[Beat, 1 copy] --> redis
  redis --> worker[Worker]
  worker --> pg
  worker --> ext([Gemini, R2, WhatsApp])
```

PostgreSQL and Redis sit on an internal Docker network with no internet route. Each container gets
only the variables it needs: no long-running application container holds the superuser or
`migration_owner` password.

## Tenant isolation

Every tenant table has an `org_id` and forced row-level security. Four layers have to fail before
one company sees another's data:

1. **Sessions.** `Database.tenant_session(org_id)` sets `app.org_id` for each transaction only, so a
   pooled connection never carries a tenant into the next request. Without a tenant it refuses to run.
2. **Policies.** PostgreSQL compares `org_id` with that setting. Unset means no rows.
3. **Composite foreign keys.** Links are `(org_id, x_id)`, because ordinary foreign-key checks bypass
   row-level security and would let one tenant reference another's row.
4. **Roles.** None of the four application roles is a superuser or can bypass row-level security.

| Role | Used by | May |
| --- | --- | --- |
| `app_user` | API, worker, seed | Read and write within one tenant; read `roles` and `units` |
| `migration_owner` | Alembic | Own the schema |
| `outbox_relay` | Worker's relay task | Read `outbox_events` and set `published_at` |
| `auth_definer` | Nobody; cannot log in | Own the two sign-in lookup functions |

Sign-in happens before the tenant is known. `auth_lookup(phone)` and `auth_lookup_google(google_sub)`
return only `user_id`, `org_id`, `credential_hash` and `is_active`.

`migration_owner` is bound by the policies as well. A migration that changes tenant data must set
`app.org_id` for each organisation in turn; otherwise it silently updates nothing.

## Ledgers

Eighteen tables are append-only: 17 core tables plus `site_expenses`. `app_user` has no UPDATE or
DELETE grant on them, and the `forbid_mutation()` trigger stops everyone else. To correct a mistake,
insert a new row whose `reverses_id` names the original and whose quantity is negated. An original
can be reversed once.

Derived numbers come from two views, never from stored columns:

- `v_task_remaining_qty`: planned minus logged progress
- `v_site_material_stock`: sum of inventory events

`stock_balances` is the one running total, kept so that it can be locked. **Code that inserts an
`inventory_events` row must update the matching `stock_balances` row in the same transaction.** No
trigger does this. Its `CHECK (book_qty_base >= 0)` is what stops two people issuing the last bag.

## Scheduling

Exclusion constraints on `site_assignments` and `equipment_assignments` treat AM and PM as separate
halves and FULL as both. A worker can do a morning at one site and an afternoon at another, but
cannot be booked twice for the same half-day. Cancelled bookings do not count.

## Background work

A request writes its change and an `outbox_events` row in one transaction. Every few seconds the
relay turns new rows into Celery tasks named after `event_type`. An event whose task does not exist
yet waits in the table. Delivery is at least once, so handlers must be idempotent.

Queues: `interactive`, `documents`, `rules`, `exports`. One worker serves all four, so long document
jobs can delay interactive ones; run a second worker for `interactive` if that becomes noticeable.

## Conventions

- UUID keys. Quantities `numeric(14,3)`, money `(14,2)`, rates `(14,4)`, factors `(18,8)`. Never floats.
- Timestamps in UTC; business days as `date` in the organisation's time zone.
- Allowed values are `text` with a CHECK, not PostgreSQL enums.
- Mix ratios, curing days, tax rates and wages are data in the database, not constants in code.
- Spreadsheet imports match rows through `external_key`, unique per organisation when present.

## Adding a table

1. Add the model, then run `make migration MSG="..."`.
2. In that migration, add row-level security, the `tenant_isolation` policy and grants, copying
   `0001_initial_schema.py`. Ledgers also need both triggers.
3. Update the count in `tests/test_schema.py`. Those tests fail if a protection is missing.

## Tables

| Group | Count | Tables |
| --- | --- | --- |
| Tenancy | 5 | organizations, roles, users, user_site_roles, auth_sessions |
| Projects | 7 | projects, sites, spec_versions, spec_material_coefficients, tasks_boq, progress_logs, curing_records |
| Procurement | 12 | units, materials, unit_conversions, vendors, vendor_rate_cards, purchase_orders, purchase_order_lines, receipts, receipt_lines, vendor_bills, vendor_bill_lines, vendor_price_baselines |
| Inventory | 4 | inventory_events, stock_transfers, stock_counts, stock_balances |
| Evidence and AI | 6 | media_evidence, ai_extractions, evidence_links, conversation_sessions, conversation_turns, pending_actions |
| Risk and audit | 5 | risk_signals, risk_cases, risk_case_signals, approvals, change_events |
| Workforce and funding | 8 | workers, site_assignments, attendance_logs, funding_tranches, payment_obligations, ripple_previews, daily_briefs, delivery_handshakes |
| Integrations | 6 | tally_exports, tally_export_items, whatsapp_messages, import_batches, idempotency_keys, outbox_events |
| **Core total** | **53** | |
| Extensions | 4 | user_preferences, site_equipment, equipment_assignments, site_expenses |
| **Total** | **57** | |
