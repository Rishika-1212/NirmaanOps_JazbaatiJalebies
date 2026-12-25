# NirmaanOps (Team JazbaatiJalebies) — Complete Pitch, Architecture & Readiness Document

## 1. Problem Statement
Multi-site construction contractors managing roughly 100+ workers lose margin, schedule accuracy, and trust due to disconnected spreadsheets, unverified site photos, delayed wage settlements, and manual WhatsApp follow-ups. Field workers rarely receive clear, auditable confirmation when payouts are initiated or completed, while site engineers and finance teams lack a single source of truth linking attendance, BOQ progress, obligations, and approvals.

## 2. Proposed Solution & How We Fulfill Expectations
NirmaanOps is a voice-first, multi-tenant construction operations platform backed by Next.js (Vercel) and FastAPI + PostgreSQL + Redis (Render).
- **Core PS-03 expectations covered:** Worker enrolment/QR flow, multi-site scheduling bars, attendance and BOQ tracking, evidence verification, funding/obligation ledgers, and dynamic event handling.
- **Role-based WhatsApp & payday layer:** Combines inbound WhatsApp command/confirmation handling (`whatsapp.py`) with structured role alerts and payday payload builders (`notifications.py`) and Day-1 payment-intent scaffolds (`manual_demo`, `upi_intent`, `razorpay`).
- **Branch-isolated delivery:** Active feature work lives on branch `Rishika` so `main` and live deployments stay stable until smoke tests pass.

## 3. Extra Features, USP, Brownie Points & Market Differentiation
- **Ledger-backed messaging (not a chat-only bot):** Messages and confirmations anchor to tenant-scoped entities and idempotency keys rather than ad-hoc group chats.
- **5-recipient sandbox strategy for demos:** Meta WhatsApp Cloud API sandbox supports up to 5 verified numbers for live stage demos at zero cost; moving to market swaps credentials and approved utility templates (planning estimate ~INR 0.115 per delivered utility message in India—verify current Meta pricing before billing).
- **Explicit environment safety rails:** `config.py` blocks unsafe production combinations (such as simulator mode or insecure cookies under `APP_ENV=production`).
- **Honest "real-time payday" framing:** Recording an obligation as paid and dispatching a WhatsApp alert is near-real-time, but bank/UPI finality still depends on gateway webhooks and reconciliation.

## 4. Market Analysis, Feasibility, Viability & Scalability
- **Market gap:** Legacy ERPs are too heavy for daily site crews; messaging-only tools lack RBAC, audit trails, and financial invariants.
- **Feasibility & viability:** Vercel + Render + managed PostgreSQL + Redis keeps pilot infrastructure lean while supporting multi-tenant isolation.
- **Scalability & current bottlenecks:**
  - Free/hobby tiers sleep after inactivity and use ephemeral local disks; real market launch requires Cloudflare R2 (or S3) for evidence media, always-on workers or external cron/webhooks for outbox dispatch, and restored PostgreSQL least-privilege roles (`app_user`, `migration_owner`, `outbox_relay`, `auth_definer`) instead of relying on a single managed user.

## 5. Answers to Key Deployment & Architecture Doubts
- **Why local accounts do not appear on the live site:** Local Docker Postgres and Render Postgres are separate databases; Alembic migrations create schema, not user rows.
- **Migration role patches (`PUBLIC` / `CURRENT_USER`):** Needed where managed free Postgres restricts custom role creation; shifts enforcement toward app-layer RBAC and tenant checks until dedicated DB roles are provisioned.
- **Python 3.12.8 & `--factory`:** Required for PEP 695 generic syntax (`def query[**P, R]`) and `app.main:create_app`.
- **UTF-8 without BOM on `vercel.json`:** Prevents strict JSON parser failures caused by PowerShell BOM headers.
- **Development vs. production:** `development` allows demo simulators; `production` enforces HTTPS `CORS_ORIGINS`, secure cookies, live AI mode, verified WhatsApp credentials, and durable storage.

## 6. Tech Stack Rationale (Why This Stack, Not Alternatives)
- **Next.js + TypeScript (Vercel):** Fast frontend delivery, strict types, branch previews vs. raw static HTML (harder state/routing).
- **FastAPI + Python 3.12 + SQLAlchemy/asyncpg:** Async I/O, Pydantic validation, clean factory startup vs. sync-only frameworks.
- **PostgreSQL + Alembic + Redis:** Relational invariants, versioned migrations, and queues/locks vs. NoSQL (harder multi-table ledgers and reconciliation).

## 7. Roles, Responsibilities, Accountability & Page Access
| Role | Responsibilities & Accountability | Accessible Pages & Features |
| :--- | :--- | :--- |
| Owner / Contractor | Funding, top-level approvals, runway, compliance | Org overview, funding & obligations, approvals, audit views |
| Site Engineer / PM | Schedules, BOQ output, evidence checks, escalations | Site views, scheduling bars, case review, media uploads |
| Finance / Accounts | Wage obligations, payout triggers, reconciliation | Obligations, payment status, exports, ledger checks |
| Worker / Crew | Attendance/QR check-in, task updates, payday receipts | Enrolment/QR flow, assigned tasks, WhatsApp alerts & YES/NO confirms |