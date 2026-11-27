# SupportPilot — Agentic B2B Support Platform

[![CI](https://img.shields.io/badge/CI-GitHub%20Actions-blue)]()
[![TypeScript](https://img.shields.io/badge/types-strict-blue)]()
[![License](https://img.shields.io/badge/license-MIT-blue.svg)]()

> **Production-grade agentic B2B support platform** — an AI agent handles
> product discovery, cart/checkout, order tracking, and customer support via
> natural language + Generative UI. Backed by PostgreSQL + pgvector, Redis,
> LangGraph, and Auth.js.

---

## Core Design Principles

| Principle | Description |
|-----------|-------------|
| **AGENT-FIRST** | Every user action is a conversation turn routed by a LangGraph supervisor |
| **DETERMINISTIC BOUNDARIES** | Authorization, tenant isolation, ticket state, and side effects are code, not LLM decisions |
| **MCP OVER RAW DB** | All agent side effects go through Zod-validated, user-scoped, traced MCP tools |
| **FTS + pgvector** | Hybrid search lives in Postgres (no external search service) |
| **REAL INFRA IN TESTS** | Integration tests use real Docker Postgres + Redis |

---

## Architecture

```
apps/web            Next.js 15 storefront + AI sidebar (CopilotKit)
apps/agent-core     FastAPI + Python LangGraph (supervisor, HITL, SSE)
apps/commerce-api   Hono + GraphQL + MCP endpoints
prisma/             Single Prisma schema (PostgreSQL 16 + pgvector)
```

Key modules:
- `lib/llm/client.ts` — Azure AI Foundry client (single source)
- `lib/agents/supervisor.ts` — LangGraph graph
- `lib/mcp/tools.ts` + `server.ts` — tool registry + executor
- `lib/search/hybrid.ts` — FTS → pgvector rerank
- `lib/auth/` — NextAuth Credentials, RBAC, tenant helpers

---

## Auth & Multi-Tenancy

- **Auth.js (NextAuth) Credentials** with email/password, bcrypt, Zod validation,
  per-IP rate limiting, JWT sessions.
- **RBAC**: centralized role checks (SHOPPER/MERCHANT/SUPPORT/ADMIN application roles;
  org-level roles OWNER/ADMIN/SUPPORT_MANAGER/SUPPORT_AGENT/VIEWER via Membership).
- **Multi-tenancy**: `Organization` + `Membership`; `organizationId` on tenant-owned tables.
- **Agent boundary**: web proxy mints a short-lived HS256 agent token
  (`AGENT_CORE_SECRET`) verified by agent-core on `/stream`, `/agent/chat`, `/resume`.

---

## Local Development

```bash
# Infra
docker compose up -d postgres redis

# Web
cd apps/web && pnpm install && pnpm dev

# Agent core
cd apps/agent-core && uv sync && uvicorn main:app --reload --port 8000

# Commerce API
cd apps/commerce-api && pnpm install && pnpm dev
```

Required env (`.env.local`): see `AGENTS.md` → Environment Variables.

---

## Testing

```bash
# Web (vitest)
cd apps/web && pnpm test

# Agent core (pytest)
cd apps/agent-core && uv run pytest

# Commerce API
cd apps/commerce-api && pnpm test

# Typecheck
cd apps/web && npx tsc --noEmit
```

CI runs on every PR via `.github/workflows/ci.yml`.

---

## CI/CD

GitHub Actions workflows live at `.github/workflows/`:
`ci.yml`, `security.yml`, `build.yml`, `deploy-staging.yml`,
`deploy-production.yml`, `db-migrations.yml`, `e2e.yml`.

Images are tagged with the full commit SHA and pushed to ghcr.io.
GitOps desired state lives in `deploy/`. See `deploy/README.md`.

---

## License

MIT
