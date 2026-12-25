# NirmaanOps (Team JazbaatiJalebies) — Pitch, Architecture & Readiness Brief

## 1. Problem Statement
Multi-site construction contractors (~100+ workers) lose margin, schedule accuracy, and trust to disconnected spreadsheets, unverified progress photos, delayed wage settlements, and manual WhatsApp chasing. Field workers lack transparent, timely confirmation that their pay has been released.

## 2. Solution & Expectation Coverage
NirmaanOps is a voice-first, multi-tenant operations platform (Next.js frontend on Vercel; FastAPI + PostgreSQL + Redis backend on Render).
- **Expected PS-03 scope:** Worker enrolment/QR flow, multi-site scheduling bars, attendance and BOQ progress tracking, evidence verification, funding/obligation tracking, and dynamic event handling.
- **Role-based WhatsApp & payday layer:** Adds structured notification formatting (`notifications.py`) and Day-1 payment-intent scaffolding (`manual_demo`, `upi_intent`, `razorpay`) on top of existing `whatsapp.queue` and `obligation.pay` hooks.

## 3. USP, Brownie Points & Market Differentiation
- **Ledger-backed messaging, not chat-only bots:** Every confirmation or payout alert anchors to tenant-scoped records and idempotent command envelopes rather than ad-hoc group chats.
- **5-recipient sandbox pitch:** Meta WhatsApp Cloud API sandbox supports up to 5 verified numbers for live demos at zero cost; moving to market swaps credentials and approved utility templates (roughly INR 0.115 per delivered utility message in India as a planning estimate—verify current Meta rate cards before billing).
- **Explicit safety rails:** `config.py` blocks unsafe production combinations (such as simulator mode or insecure cookies under `APP_ENV=production`).

## 4. Feasibility, Viability & Scalability
- **Feasibility & Viability:** Verified end-to-end deployment split (Vercel + Render + managed Postgres + Redis) keeps pilot infrastructure lean while isolating experimental features on branch `Rishika`.
- **Honest Scalability & Production Limits:**
  - Free/hobby tiers sleep after inactivity and use ephemeral local disks; real market launch requires Cloudflare R2 (or S3) for media, always-on workers or external cron/webhooks for payday dispatch, and restored PostgreSQL least-privilege roles (`app_user`, `migration_owner`, `outbox_relay`, `auth_definer`) instead of collapsing onto one managed user.
  - **Sparring-partner check on "real-time payday":** Recording an obligation as paid and dispatching a WhatsApp alert is near-real-time, but actual bank/UPI settlement finality depends on payment-gateway webhooks and reconciliation—never treat a UI click as settled funds.

## 5. Answers to Earlier Deployment & Architecture Doubts
- **Local accounts missing on live site:** Local Docker Postgres and Render Postgres are separate databases; migrations create schema, not rows.
- **Migration role patches (`PUBLIC` / `CURRENT_USER`):** Required where managed Postgres restricts custom role creation; shifts enforcement toward app-layer RBAC and tenant checks until dedicated DB roles exist.
- **Python 3.12.8 & `--factory`:** Matches PEP 695 syntax (`def query[**P, R]`) and `app.main:create_app`.
- **UTF-8 without BOM on `vercel.json`:** Prevents strict JSON parser failures caused by PowerShell BOM headers.
- **Dev vs. Prod:** `development` enables demo simulators; `production` enforces HTTPS CORS, secure cookies, live AI mode, verified WhatsApp credentials, and durable storage.

## 6. Tech Stack Rationale (Why This, Not Alternatives)
- **Next.js + TypeScript (Vercel):** Fast frontend delivery, strict typing, isolated branch previews vs. raw static HTML (harder state/routing).
- **FastAPI + Python 3.12 + SQLAlchemy/asyncpg:** Async I/O, Pydantic validation, clean factory startup vs. sync-only frameworks.
- **PostgreSQL + Alembic + Redis:** Relational constraints, auditable migrations, and queues/locks vs. NoSQL (harder multi-table ledgers and invariants).

## 7. Roles, Responsibilities, Accountability & Access
| Role | Responsibilities & Accountability | Accessible Pages & Features |
| :--- | :--- | :--- |
| Owner / Contractor | Capital allocation, top-level approvals, runway, compliance | Org overview, funding & obligations, approvals, audit views |
| Site Engineer / PM | Schedules, BOQ output, evidence checks, site escalations | Site views, scheduling bars, case review, media uploads |
| Finance / Accounts | Wage obligations, payout execution, reconciliation | Obligations, payout triggers, exports, payment status |
| Worker / Crew | Attendance/QR check-in, task updates, payday receipts | Enrolment/QR flow, assigned tasks, WhatsApp alerts & confirmations |