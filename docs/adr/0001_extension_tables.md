# ADR 0001: Four extension tables

Status: accepted.

The core model has 53 tables. Four more support the voice interface and equipment features. They
follow the same rules as the core tables: tenant isolation, composite keys and exact numbers.

| Table | Why it exists | Notable rules |
| --- | --- | --- |
| `user_preferences` | Theme, accent and voice settings follow the user across devices | One row per user; `vad_silence_ms` 200 to 5000; `voice_speed` 0.5 to 2 |
| `site_equipment` | Shared machines limit the schedule as much as people do | `is_shared`, `daily_rental_alt_cost`, optional operator from `workers` |
| `equipment_assignments` | Stops one machine being promised to two sites | Exclusion constraint on equipment, date and half-day |
| `site_expenses` | Diesel, freight, water, medical and petty cash never reach a purchase order | Append-only, corrected by reversal |

**Why `site_expenses` is append-only.** The specification allowed either an immutable or an audited
table. It records money already spent, so it behaves like the other ledgers. That makes 18
append-only tables: 17 core and this one.

**Why not extend core tables.** Equipment is not a worker and an expense is not a purchase order.
Merging them would weaken the CHECK constraints on both.
