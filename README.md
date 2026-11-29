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

# Apply migrations
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/smart_commerce npx prisma migrate deploy
```

Required env: see `.env.example`.

---

## Testing

```bash
# Web (vitest) — 133 tests
cd apps/web && pnpm test

# Agent core (pytest) — 336 unit + 64 assurance tests
cd apps/agent-core && .venv/bin/pytest -m "not integration and not slow"

# Assurance suites only
cd apps/agent-core && .venv/bin/pytest tests/assurance/

# Typecheck
cd apps/web && npx tsc --noEmit

# Playwright smoke (3 tests)
cd apps/web/tests && npx playwright test --project=dev
```

CI runs on every PR via `.github/workflows/ci.yml`, including a Postgres-backed
security-tenant job that applies all migrations and runs RLS tests under the
real `app_user` role.

---

## Current limitations (labeled, not hidden)

- **Live support-system adapter**: not connected. The tool layer uses a mock
  client; tenant filtering is proven at the tool boundary but not against a live
  vendor API. Vendor-neutral: no specific platform is required.
- **Adversarial end-to-end tests**: scaffolded, not yet populated.
- **Critical browser journey**: Playwright smoke passes; full authenticated
  journey (question → sources → action → denial → audit) not yet written.
- **Idempotency store**: in-memory (concurrency-safe via atomic claim); production
  requires a DB-backed `tool_execution` table.
- **Approval bindings**: in-memory; production should persist them.
- **Argon2id**: not yet implemented (bcrypt cost 12 is used).
- **Demo credentials**: present in `lib/auth/store.ts` (dev-only; remove before
  any deployment).

---

## License

MIT