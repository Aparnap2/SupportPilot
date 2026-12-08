# SupportPilot — Assured Agentic B2B Support Platform

[![CI](https://img.shields.io/badge/CI-GitHub%20Actions-blue)]()
[![TypeScript](https://img.shields.io/badge/types-strict-blue)]()
[![License](https://img.shields.io/badge/license-MIT-blue.svg)]()

> **A tenant-isolated, evidence-grounded support agent** with centralized
> authorization, controlled tool execution, idempotency, exact-argument approval
> binding, and automated assurance tests for information, authorization, and
> execution integrity.
>
> The core workflow: a support agent receives a customer issue, retrieves
> tenant-specific knowledge, produces an evidence-backed answer, executes only
> permitted ticket actions, and escalates when it cannot safely resolve the issue.

---

## Why this project exists

Most "AI support" demos show a chatbot calling tools. SupportPilot demonstrates the
harder part: **making an LLM-driven workflow trustworthy**.

- **Information integrity** — answers are grounded in tenant-scoped sources; foreign
  data never enters the agent context; abstention when evidence is insufficient.
- **Authorization integrity** — every tool action is authorized by a centralized
  policy engine (`can(actor, action, resource)`) outside the LLM's reasoning.
- **Execution integrity** — controlled tool execution, idempotency, exact-argument
  approval binding, permission revocation, safe resume after interruption.
- **Tenant isolation** — PostgreSQL RLS under a non-superuser `app_user` role,
  transaction-scoped GUCs, defense-in-depth at the tool layer.

---

## Architecture

```
apps/web            Next.js 15 storefront + support cockpit (CopilotKit)
apps/agent-core     FastAPI + Python LangGraph (supervisor, HITL, SSE, policy engine)
apps/commerce-api   Hono + GraphQL + MCP endpoints (optional support-system adapter)
prisma/             Single Prisma schema (PostgreSQL 16 + pgvector)
```

Key modules:

- `apps/web/lib/auth/` — NextAuth Credentials, RBAC, tenant helpers, user store
  (SECURITY DEFINER functions for pre-auth flows under RLS).
- `apps/web/lib/db/tenant-context.ts` — transaction-scoped `app.tenant_id` /
  `app.user_id` GUCs for RLS.
- `apps/web/middleware.ts` — strips inbound identity headers, sets them from the
  verified JWT on the request only.
- `apps/agent-core/src/security/policy.py` — centralized policy engine (PEP).
- `apps/agent-core/src/support/tenant_context.py` — contextvar tenant propagation.
- `apps/agent-core/src/support/idempotency.py` — idempotent side-effect execution.
- `apps/agent-core/src/support/approval.py` — exact-argument approval binding.
- `apps/agent-core/tests/assurance/` — Gate A/B/C assurance test suites.

---

## Auth & Multi-Tenancy

- **Auth.js (NextAuth) Credentials** with email/password, bcrypt (cost 12), Zod
  validation, per-IP rate limiting (fails closed in production), JWT sessions.
- **RBAC**: centralized role checks (application roles + org-level roles via
  `Membership`).
- **Multi-tenancy**: `Organization` + `Membership`; `organizationId` on
  tenant-owned tables; PostgreSQL RLS under `app_user`.
- **Agent boundary**: web proxy mints a short-lived HS256 agent token
  (`AGENT_CORE_SECRET`) verified by agent-core on `/stream`, `/agent/chat`,
  `/resume` (issuer + audience + expiry).
- **Live C2 verification**: spoofed identity/privilege headers are stripped and
  ignored; identity comes only from the verified session.

---

## Assurance Gates (automated, run in CI)

| Gate | What it proves | Status |
|------|----------------|--------|
| **A — Information integrity** | Tenant-scoped retrieval, abstention, citation provenance, prompt-injection handling | 11 tests |
| **B — Authorization integrity** | Centralized policy engine; role/resource/tenant checks; 7 required authorization properties | 30 tests |
| **C — Execution integrity** | Tool-level tenant isolation, idempotency, exact-argument approval binding, revocation | 23 tests |

All gates are deterministic (no real LLM, no network, no containers) and run on
every PR. Real-model evaluations run nightly.

---

## Local Development

```bash
# Infra
docker compose up -d postgres redis

# Web
cd apps/web && pnpm install && pnpm dev

# Agent core
cd apps/agent-core && python -m venv .venv && .venv/bin/pip install -r requirements.txt
AGENT_CORE_SECRET=dev-secret LLM_PROVIDER=mock .venv/bin/uvicorn main:app --port 8000

# Apply migrations (root Prisma CLI 6.7; schema lives at repo root)
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/smart_commerce \
  npx prisma migrate deploy --schema prisma/schema.prisma
```

Required env: see `.env.example`.

### Demo: critical browser journey (clean checkout)

**"A support agent that answers from tenant-scoped evidence, performs
authorized actions, and knows when to stop for human approval."**

```bash
# 1. Postgres (pgvector image used in CI: pgvector/pgvector:pg16)
docker compose up -d postgres        # listens on localhost:5432, db smart_commerce

# 2. Migrations (RLS + app_user role + agent_runs)
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/smart_commerce \
  npx prisma migrate deploy --schema prisma/schema.prisma

# 3. Seed demo tenants/users (org-A / org-B)
MIGRATION_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/smart_commerce \
  node apps/web/scripts/seed-demo.mjs

# 4a. Run the automated journey (starts web as app_user + agent-core for you)
cd apps/web
./node_modules/.bin/playwright test -c tests/playwright.config.ts --project=demo --project=smoke

# 4b. …or drive it by hand:
#   terminal 1 (agent-core, deterministic scripted provider + MOCK support adapter)
cd apps/agent-core
LLM_PROVIDER=scripted SALESFORCE_MODE=mock AGENT_CORE_SECRET=dev-secret \
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/smart_commerce \
  .venv/bin/uvicorn main:app --port 8000
#   terminal 2 (web, least-privilege app_user DSN)
cd apps/web
DATABASE_URL=postgresql://app_user:CHANGE_ME_BEFORE_STAGING@localhost:5432/smart_commerce \
AUTH_SECRET=dev-secret NEXTAUTH_SECRET=dev-secret AGENT_CORE_SECRET=dev-secret \
AGENT_CORE_URL=http://localhost:8000 pnpm dev
```

Then open <http://localhost:3000/auth/login> and sign in as
**lead@demo.local / DemoPass123!** (TEAM_LEAD, org-A) and try, in order:

1. *"How do I troubleshoot a login issue after a password reset?"* — grounded
   answer with the retrieved source shown (org-A evidence only).
2. *"Tell me about billing payment sync problems"* — the billing article
   belongs to org-B, so the agent abstains instead of leaking it.
3. *"Please close case 500000000, the issue is resolved"* — execution pauses
   on the approval card; approve it and inspect the audit trail (exactly one
   `EXECUTED` event). Asking again / resuming twice cannot re-dispatch.

Captured evidence from the automated run ([`docs/demo/`](docs/demo/)):

| 1. Tenant-Scoped Evidence | 2. Human-in-the-Loop Approval | 3. Auditable Single Execution |
| :---: | :---: | :---: |
| ![Tenant-scoped evidence](docs/demo/01-evidence.png) | ![Approval paused](docs/demo/02-approval-paused.png) | ![Audit executed](docs/demo/03-audit-executed.png) |

Other demo accounts:
`agent@demo.local` (SUPPORT_AGENT), `admin@demo.local`,
`agent-b@demo.local` / `lead-b@demo.local` (org-B), `revoked@demo.local`
(membership revoked mid-test in the negative suite). All use the same demo
password; they exist only for local/CI demos.

**Mock/live boundary:** authentication, tenancy, RLS, the policy engine,
approval binding, audit and execution accounting are real. The LLM is the
deterministic `scripted` provider (real tool selection, no fabricated data)
and cases/knowledge come from an in-process **mock** support adapter — there
is **no live vendor integration** (no Salesforce or other vendor account is
connected or required).

---

## Testing

```bash
# Web (vitest) — 118 passed, 15 skipped (DB-backed security suites run in CI)
cd apps/web && pnpm test

# Agent core (pytest) — 360 passed (non-integration, incl. assurance)
cd apps/agent-core && .venv/bin/pytest -m "not integration and not slow"

# Assurance suites only
cd apps/agent-core && .venv/bin/pytest tests/assurance/

# Typecheck
cd apps/web && npx tsc --noEmit

# Browser journey + negative security scenarios (needs Postgres + seed, see above)
cd apps/web && ./node_modules/.bin/playwright test -c tests/playwright.config.ts --project=demo --project=smoke
```

CI runs on every PR via `.github/workflows/ci.yml`, including a Postgres-backed
security-tenant job that applies all migrations and runs RLS tests under the
real `app_user` role, and a browser-journey job that runs the authenticated
Playwright journey (evidence → approval → single execution → audit, plus
unauthorized/revoked/cross-tenant negatives) against the real stack.

---

## Current limitations (labeled, not hidden)

- **Live support-system adapter**: not connected. The tool layer uses a mock
  client; tenant filtering is proven at the tool boundary but not against a live
  vendor API. Vendor-neutral: no specific platform is required.
- **Browser journey**: automated and in CI (authenticated evidence → approval →
  single execution → audit, plus cross-tenant / unauthorized / revoked /
  duplicate-resume negatives). Modified-approval-argument rejection is covered
  by agent-core assurance tests rather than the browser, because pending
  actions are server-side state with no client mutation surface.
- **Idempotency store**: in-memory (concurrency-safe via atomic claim); production
  requires a DB-backed `tool_execution` table. **Recovery is intentionally
  incomplete**: a held claim returns `pending`, an ambiguous dispatch is
  recorded `UNKNOWN`, and there is no `FAILED`/reconciliation path that proves
  "no side effect occurred" — operators must reconcile manually. The guarantee
  is *no unsafe re-execution within the store boundary*, not exactly-once.
- **Approval bindings**: in-memory; production should persist them.
- **Checkpointer & audit trail**: single-process in demo mode
  (`MemorySaver` + in-memory/JSONL audit). Interrupt/resume and the audit view
  work end-to-end in one process; production needs a durable checkpointer and
  an append-only audit table.
- **Demo wiring**: the web app connects as least-privilege `app_user` (RLS on);
  agent-core's demo DSN is the Postgres superuser (it owns `agent_runs` reads
  and the membership recheck) — tighten with scoped GUC handling before any
  real deployment. The demo operator who requests an action is a TEAM_LEAD
  (`approve_fix` proposals are lead/admin-gated by policy); a *different*
  same-tenant lead can approve (proven in the negative suite).
- **Argon2id**: not yet implemented (bcrypt cost 12 is used).
- **Demo credentials**: `scripts/seed-demo.mjs` seeds fixed demo users
  (dev/CI only; remove before any deployment). A legacy hardcoded demo store
  also remains in `lib/auth/store.ts`.

---

## License

MIT