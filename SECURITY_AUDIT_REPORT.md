# SupportPilot Independent Adversarial Security Audit

**Branch:** `fix/b2b-pivot-complete`  
**Date:** 2026-11-27  
**Auditor:** Independent security subagent  
**Scope:** Tenant isolation, authentication/identity propagation, agent authorization, RAG/data leakage, DB/transaction boundaries, test-mode/development bypasses.

> This audit did **not** modify repository files. No production data or infrastructure was accessed. Findings are based on code inspection plus controlled local probes using synthetic data.

---

## 1. Executive security assessment

SupportPilot currently has **multiple critical, remotely exploitable authorization and tenant-isolation failures**. The most severe are:

1. **Client-controlled test-mode bypasses** in `agent-core` (`x-test-mode: true`, `x-user-id: test-user-id`) that disable JWT verification and allow arbitrary role/org impersonation. The web proxy forwards a client-supplied `x-test-mode` header to agent-core.
2. **Web API identity headers are spoofable** because middleware injects identity via response headers rather than overriding request headers, and does not strip inbound identity headers.
3. **RLS is effectively disabled in all shipped runtime configurations** because `DATABASE_URL` uses the `postgres` superuser; the non-superuser `app_user` role is never used, and `withTenantContext` is never called anywhere.

As a result, the system cannot currently be treated as tenant-isolated or production-safe. Several claimed security controls exist as code but are not wired into request paths or database connections.

**Staging readiness:** **NOT READY** (see Section 6).

---

## 2. Confirmed vulnerabilities

### Critical

#### C1. Agent-core authentication bypass via client-controlled test mode
**Affected files/functions:**
- `apps/agent-core/routers/chat.py` — `chat()` computes `test_mode = request.headers.get("x-test-mode") == "true" or request.headers.get("x-user-id") == "test-user-id"`
- `apps/agent-core/main.py` — `/stream` (`test_mode = request.headers.get("x-test-mode") == "true"`)
- `apps/agent-core/main.py` — `/resume` (`test_mode = request.headers.get("x-test-mode") == "true"`)
- `apps/web/app/api/agent/route.ts` — forwards `'x-test-mode': req.headers.get('x-test-mode') ?? ''`

**Attack steps:**
1. Send `POST /agent/chat` with header `x-test-mode: true` and body containing arbitrary `user_id`, `user_role: "ADMIN"`, `organization_id: "victim-org"`.
2. Or send `x-user-id: test-user-id` to satisfy the chat router bypass.
3. No `Authorization` header is required.

**Observed result (local probe, synthetic data):**
- Agent returned `HTTP 200` and executed the graph as `ADMIN` for attacker-controlled identity.
- `/stream` and `/resume` also returned `HTTP 200` in test mode.
- Probe log: `/tmp/probe1.txt`, `/tmp/probe2.txt`, `/tmp/probe5.txt`.

**Impact:** Complete authentication/authorization bypass; arbitrary impersonation of any user, role, and organization; direct access to agent tools and checkpoints.

---

#### C2. Web API trusts client-injected identity headers
**Affected files/functions:**
- `apps/web/middleware.ts` — sets `x-role`, `x-user-id`, `x-org-id` as **response** headers only; TODO comment confirms request headers are not overridden; inbound headers are not stripped.
- `apps/web/app/api/agent/route.ts` — reads `req.headers.get('x-user-id')`, `x-role`, `x-org-id`
- `apps/web/app/api/agent/session/route.ts` — reads the same headers

**Attack steps:**
1. Authenticate as any low-privilege user (valid session cookie).
2. Send a request to `/api/agent` or `/api/agent/session` with spoofed request headers: `x-role: ADMIN`, `x-org-id: <victim org>`, `x-user-id: <victim user>`.
3. Middleware validates the cookie but does not remove or overwrite these inbound headers; route handlers trust them.

**Observed result:** Confirmed by code trace. Middleware matcher includes `/api/agent/:path*`, so requests reach handlers; inbound identity headers remain present because `NextResponse.next()` is used without `{ request: { headers } }`.

**Impact:** Privilege escalation and cross-tenant access using any valid account.

---

#### C3. RLS is ineffective in all shipped runtime configurations
**Affected files/functions/config:**
- `.env.example` — `DATABASE_URL=postgresql://postgres:postgres@...`
- `docker-compose.yml`, `docker-compose.prod.yml` — `DATABASE_URL` uses `${POSTGRES_USER:-postgres}` (superuser)
- `apps/web/lib/db/tenant-context.ts` — `withTenantContext()` exists but is **never called** anywhere
- `prisma/migrations/20261128000000_rls_tenant_isolation/migration.sql` — creates `app_user` with hardcoded password `app_user_change_me`
- `prisma/schema.prisma` — `organizationId` nullable on tenant-owned tables

**Attack/verification steps:**
1. Search repository for `withTenantContext`: no call sites.
2. Inspect compose/env: all runtime `DATABASE_URL` values use `postgres` superuser.
3. Postgres superusers bypass RLS regardless of `ENABLE/FORCE ROW LEVEL SECURITY`.

**Observed result:** RLS policies are present in migrations but cannot be active in shipped configurations. Tenant isolation therefore depends entirely on application filtering, which is largely absent.

**Impact:** No database-level tenant isolation; any query path can read/write across tenants.

---

### High

#### H1. Agent run ownership can be overwritten; resume lacks tenant check
**Affected files/functions:**
- `apps/agent-core/main.py` — `/stream` calls `record_agent_run(body.thread_id, user_id, org_id)`
- `apps/agent-core/db/client.py` — `record_agent_run()` performs an `ON CONFLICT (thread_id) DO UPDATE` that overwrites `user_id` and `organization_id`
- `apps/agent-core/main.py` — `/resume` checks only `owner["user_id"] != caller_user_id`, not organization; skips ownership entirely in test mode
- `apps/agent-core/main.py` — `/stream` and `/agent/chat` do not validate thread ownership before execution

**Attack steps:**
1. Attacker obtains or guesses a `thread_id`.
2. Attacker calls `/stream` with a valid or test-mode token and the same `thread_id`, overwriting ownership to themselves.
3. Attacker calls `/resume` for that thread.

**Observed result:** Code trace confirms ownership overwrite and missing org check. Combined with C1, fully exploitable.

---

#### H2. RAG/knowledge base and agent tools lack tenant scoping
**Affected files/functions:**
- `apps/agent-core/migrations/006_add_support_tables.sql` — `KnowledgeArticle`, `SupportConversation`, `CaseReference`, etc. have no `organization_id`
- `apps/agent-core/src/support/tools.py` — Salesforce mock tools do not accept or enforce tenant/org context
- `apps/agent-core/src/graph.py` — `organization_id` is stored in state but tools do not use it for filtering

**Attack steps:**
1. Create documents/articles for tenant A.
2. Query as tenant B using the same knowledge-base search tool.
3. No tenant filter is applied in retrieval.

**Observed result:** Confirmed by schema and tool code. RAG retrieval cannot be tenant-isolated with current schema.

---

#### H3. SQL injection in web semantic search
**Affected files/functions:**
- `apps/web/lib/search/semantic.ts` — `semanticSearch()` interpolates `options.category`, `options.brand`, `options.minPrice`, etc. directly into SQL strings using template literals and `$queryRawUnsafe`.

**Attack steps:**
1. Call semantic search with `category` or `brand` containing SQL metacharacters (for example `' OR '1'='1`).
2. The value is interpolated into the `WHERE` clause.

**Observed result:** Confirmed by code inspection. Prisma tagged template is not used for these filters.

---

#### H4. Web test endpoints and product route expose global data
**Affected files/functions:**
- `apps/web/app/api/test/old-order/route.ts`
- `apps/web/app/api/test/recent-order/route.ts`
- `apps/web/app/api/products/route.ts`

**Attack steps:**
1. In any non-production `NODE_ENV` (including staging if configured as `development`), `/api/test/*` returns real order IDs.
2. `/api/products` returns all products without tenant filtering and without RLS enforcement (superuser connection).

**Observed result:** Code trace. Staging activation risk if `NODE_ENV !== 'production'`.

---

### Medium

#### M1. Rate limiting fails open and is spoofable
**Affected files/functions:**
- `apps/web/lib/auth/rate-limit.ts` — in-memory, per-instance
- `apps/web/lib/security/ratelimit.ts` — returns `allowed: true` when Redis is unavailable
- `apps/web/lib/auth/auth-options.ts` — login rate limit uses `x-forwarded-for` from request headers

**Impact:** Attackers can bypass or exhaust rate limits; IP spoofing via `x-forwarded-for`.

---

#### M2. Commerce API IDOR and unauthenticated handling
**Affected files/functions:**
- `apps/commerce-api/src/middleware/auth.ts` — allows unauthenticated requests (`userId = null`) instead of rejecting
- `apps/commerce-api/src/graphql/resolvers/query.ts` — `getRefundStatus` does not verify ownership; `getCart` does not verify cart ownership
- `apps/commerce-api/src/graphql/resolvers/mutation.ts` — several paths use `parseInt(userId)` without tenant checks

**Impact:** Cross-user data access in commerce API; refund status leakage.

---

#### M3. Hardcoded `app_user` password and secret fallbacks
**Affected files/functions:**
- `prisma/migrations/20261128000000_rls_tenant_isolation/migration.sql` — `CREATE ROLE app_user ... PASSWORD 'app_user_change_me'`
- `apps/web/lib/auth/agent-token.ts` — falls back from `AGENT_CORE_SECRET` to `AUTH_SECRET`/`NEXTAUTH_SECRET`
- `apps/agent-core/auth/jwt.py` — same fallback chain

**Impact:** Known DB role password; shared/fallback secrets reduce blast-radius isolation.

---

#### M4. Missing RLS on tenant-derived tables
**Affected tables:** `cart_items`, `refunds`, `order_refunds`, `commerce_events`, `agent_notifications`, `product_embeddings`, `user_embeddings`, `agent_runs`, `KnowledgeArticle`, and related support tables.  
Many of these can reveal or mutate tenant data if reached via superuser connection or raw queries.

---

### Low

- `apps/web/lib/auth/store.ts` contains hardcoded demo credentials in client-side code.
- Middleware exposes identity headers in browser responses.
- `apps/agent-core/main.py` CORS allows all headers (`allow_headers=["*"]`).

---

## 3. Security claims that remain unverified

1. **"RLS enforces tenant isolation"** — unverified in practice. No runtime code calls `withTenantContext`; shipped connections use superuser.
2. **"Cross-tenant security tests"** — only helper-level tests exist (`apps/web/tests/security/tenant-isolation.test.ts` checks header parsing). No end-to-end cross-tenant API/RAG/checkpoint tests were found.
3. **"RLS pooling safety"** — transaction-local `SET LOCAL` behavior under Prisma/asyncpg pooling has not been tested; no evidence.
4. **"Agent boundary auth"** — unit tests verify JWT signature/issuer/audience, but do not cover test-mode bypass, thread ownership, or org enforcement.
5. **"Production activation safety of test routes"** — depends on `NODE_ENV`; no deployment-time assertion or CI check found.
6. **"Commerce API authorization"** — auth middleware allows null users; resolver ownership is inconsistent and untested.

---

## 4. Missing tests

- Cross-tenant read/write/update/delete tests for every tenant-owned API path.
- Header-spoofing tests against web API routes.
- Agent-core tests asserting `x-test-mode` and `x-user-id: test-user-id` are rejected in production.
- RLS tests connecting as `app_user` (non-superuser, no `BYPASSRLS`) with two tenants.
- Thread/checkpoint ownership tests across users and organizations.
- RAG retrieval tenant-filter tests with synthetic markers.
- SQL injection tests for `semanticSearch`.
- Commerce API ownership tests for refunds and carts.

---

## 5. Recommended remediation order

1. **Remove or hard-gate test-mode bypasses** (C1):
   - Delete `x-test-mode` handling from production code or require an explicit non-production env flag that cannot be set via headers.
   - Remove `x-user-id == "test-user-id"` bypass.
   - Stop forwarding client `x-test-mode` in `apps/web/app/api/agent/route.ts`.
2. **Make middleware authoritative** (C2):
   - Use `NextResponse.next({ request: { headers } })` to overwrite identity headers from the verified JWT.
   - Strip inbound `x-user-id`, `x-role`, `x-org-id`, `x-org-role`, `x-sf-org`, `x-test-mode` before forwarding.
3. **Activate RLS at runtime** (C3):
   - Use `app_user` (or equivalent non-superuser) in all runtime `DATABASE_URL` values.
   - Call `withTenantContext` for every tenant-owned query; make `organizationId` required where applicable.
   - Add RLS policies to missing tenant-derived tables (M4).
   - Remove hardcoded DB password; provision via secrets.
4. **Fix agent authorization** (H1):
   - Make thread ownership immutable; check both user and organization on `/stream`, `/agent/chat`, and `/resume`.
   - Reject test mode in production.
5. **Tenant-scope RAG and tools** (H2):
   - Add `organization_id` to knowledge/RAG tables and filter all retrieval.
6. **Fix SQL injection** (H3) using parameterized queries.
7. **Harden commerce API** (M2) and rate limiting (M1).
8. Add the missing tests in Section 4.

---

## 6. Staging readiness decision

**Decision: NOT READY for staging.**

**Required conditions before staging:**
- C1, C2, and C3 are fully remediated and verified.
- No client-controlled test-mode bypass remains reachable.
- Web identity headers are server-derived and spoof-proof.
- Runtime DB connections use a non-superuser role and RLS context is set for tenant queries.
- Cross-tenant tests pass in CI (not just helper tests).
- Test endpoints are either removed or protected by an explicit server-side staging flag, not `NODE_ENV` alone.

---

## 7. Test-mode bypass inventory and production activation risk

| Bypass | Location | Production activation risk |
|---|---|---|
| `x-test-mode: true` disables JWT verification | `apps/agent-core/routers/chat.py`, `apps/agent-core/main.py` (`/stream`, `/resume`) | **High** — header is accepted unconditionally; web forwards client value |
| `x-user-id: test-user-id` disables auth | `apps/agent-core/routers/chat.py` | **High** — hardcoded sentinel accepted in all environments |
| Client `x-test-mode` forwarded to agent | `apps/web/app/api/agent/route.ts` | **High** — client can activate backend bypass |
| `/api/test/*` endpoints | `apps/web/app/api/test/old-order/route.ts`, `recent-order/route.ts` | **Medium** — only hidden when `NODE_ENV === 'production'`; staging/dev exposure possible |
| Env validation skipped | `apps/web/lib/config/env.ts` | **Low/Medium** — optional validation skipped in test mode |
| Rate limit fail-open | `apps/web/lib/security/ratelimit.ts` | **Medium** — Redis outage disables protection |
| Mock LLM mode | `apps/agent-core/src/dependencies.py` | **Medium** — `LLM_PROVIDER=mock` disables DB and uses mock data; must not be deployed |

---

## 8. RLS coverage table

| Table | RLS enabled? | Forced? | Policy present? | App role can bypass? | Notes |
|---|---|---|---|---|---|
| `users` | Yes (migration) | Yes | `user_self_read` (own row by `app.user_id`) | Yes, if connected as `postgres` superuser | Auth queries likely use root client |
| `organizations` | Yes | Yes | `org_self_read` (tenant org only) | Yes (superuser) | |
| `memberships` | Yes | Yes | `org_membership_read` (user or tenant org) | Yes (superuser) | |
| `carts` | Yes | Yes | `tenant_isolation` (org match) | Yes (superuser) | `organizationId` nullable |
| `Customer` | Yes | Yes | `tenant_isolation` | Yes (superuser) | Capitalized table name |
| `SupportTicket` | Yes | Yes | `tenant_isolation` | Yes (superuser) | |
| `Order` | Yes | Yes | `tenant_isolation` | Yes (superuser) | `organizationId` nullable |
| `Product` | Yes | Yes | `tenant_isolation` | Yes (superuser) | Products may be global catalog; RLS may hide null-org rows |
| `documents` | Yes | Yes | `tenant_isolation` | Yes (superuser) | |
| `document_chunks` | Yes | Yes | `tenant_isolation` | Yes (superuser) | |
| `cart_items` | **No** | **No** | **No** | N/A (no policy) | Tenant derived via cart; unprotected |
| `refunds` | **No** | **No** | **No** | N/A | No `organization_id` column |
| `order_refunds` | **No** | **No** | **No** | N/A | No `organization_id` column |
| `commerce_events` | **No** | **No** | **No** | N/A | No `organization_id` column |
| `agent_notifications` | **No** | **No** | **No** | N/A | No `organization_id` column |
| `product_embeddings` | **No** | **No** | **No** | N/A | No `organization_id` column |
| `user_embeddings` | **No** | **No** | **No** | N/A | No `organization_id` column |
| `coupons` | **No** | **No** | **No** | N/A | Global by design |
| `webhook_events` | **No** | **No** | **No** | N/A | Global idempotency by design |
| `KnowledgeArticle` | **No** | **No** | **No** | N/A | No `organization_id` column; RAG leakage risk |
| `SupportConversation` | **No** | **No** | **No** | N/A | No `organization_id` column |
| `CaseReference` | **No** | **No** | **No** | N/A | No `organization_id` column |
| `EscalationRequest` | **No** | **No** | **No** | N/A | No `organization_id` column |
| `SlaPolicy` | **No** | **No** | **No** | N/A | Global by design |
| `agent_runs` | **No** | **No** | **No** | N/A | Has `organization_id` but no RLS; ownership table |

**Key RLS caveat:** Even for tables marked “Yes,” the policies are inactive in shipped configurations because the application connects as the `postgres` superuser. In addition, `withTenantContext` is never invoked, so `app.tenant_id`/`app.user_id` are unset and policies would fail closed if enforced.

---

## 9. Evidence references

- Local probe outputs: `/tmp/probe1.txt`, `/tmp/probe2.txt`, `/tmp/probe3.txt`, `/tmp/probe4.txt`, `/tmp/probe5.txt`
- Agent probe server log: `/tmp/agent-probe.log`
- Source files cited throughout Sections 2–8.
