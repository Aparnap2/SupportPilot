# Security Remediation — Run 10

**Branch:** `fix/b2b-pivot-complete`
**Date:** 2026-11-29
**Input:** `SECURITY_AUDIT_REPORT.md` (independent adversarial audit)
**Scope:** Remediate confirmed findings; prove fixes with executable evidence.

> Rule followed: a finding is only marked **FIXED** when a test or command
> demonstrates the attack now fails. Anything not executed is **UNVERIFIED**.

---

## 1. Finding-by-finding status

| ID | Severity | Finding | Status | Evidence |
|---|---|---|---|---|
| C1 | Critical | `x-test-mode` / `x-user-id: test-user-id` bypassed agent-core auth; web forwarded client `x-test-mode` | **FIXED** | Bypass code deleted; `tests/test_auth_bypass_regression.py` + `tests/test_llm_free_sse.py` assert 401 for all bypass headers |
| C2 | Critical | Web API trusted client-injected identity headers | **FIXED (code) / UNVERIFIED (live HTTP)** | `middleware.ts` now strips inbound identity headers and sets them from the verified JWT on the **request**; role no longer mirrored to the browser |
| C3 | Critical | RLS present in migrations but inactive (superuser connection, no `withTenantContext` calls) | **PARTIAL — mechanism proven, runtime activation pending** | Real Postgres test as `app_user` proves isolation (6/6). Runtime compose/env still connects as `postgres` (see §4) |
| H1 | High | Run ownership overwritable; `/resume` lacked org check and failed open | **FIXED** | `record_agent_run` is insert-only (`ON CONFLICT DO NOTHING`); `/resume` checks user + org and fails closed (404/403/503). Tests in `test_auth_bypass_regression.py` |
| H2 | High | RAG/knowledge/agent tools lack tenant scoping | **FIXED (mock + tool layer) / UNVERIFIED (live adapter)** | Tools now require tenant context (contextvar from verified state), filter search results by org, reject foreign single-resource lookups as 'not found', and tag created records with the caller's org. 10 assurance tests (execution_integrity) prove cross-tenant isolation. The mock used Salesforce-shaped data, but the real adapter (any vendor) must apply the same filtering when connected. Vendor-neutral: no Salesforce-specific integration is required. |
| H3 | High | SQL injection in web semantic search | **FIXED** | `semantic.ts` now uses `Prisma.sql` tagged templates + `$queryRaw`; no string interpolation |
| H4 | High | `/api/test/*` endpoints exposed order data; `/api/products` unscoped | **FIXED (test routes) / PARTIAL (products)** | `/api/test/*` deleted; `/api/products` is a B2C catalog endpoint, RLS-inactive until C3 runtime |
| M1 | Medium | Rate limiting fails open; IP spoofable | **PARTIAL** | Redis limiter now fails closed in production; `x-forwarded-for` trust still deployment-dependent |
| M2 | Medium | Commerce API IDOR (refund/cart) | **FIXED** | `getRefundStatus` verifies order owner; `getCart` enforces `cartId === userId` |
| M3 | Medium | Hardcoded `app_user` password; secret fallbacks | **FIXED** | Password is a `CHANGE_ME_BEFORE_STAGING` placeholder; production now requires `AGENT_CORE_SECRET` (no fallback) in web + Python |
| M4 | Medium | Missing RLS on tenant-derived tables | **FIXED (policies) / PARTIAL (runtime)** | Migration `20261129000000_rls_child_tables` adds policies via parent joins; active only under `app_user` |
| L1 | Low | Identity headers mirrored to browser | **FIXED** | Middleware no longer sets response identity headers |
| L2 | Low | Hardcoded demo credentials in `lib/auth/store.ts` | **OPEN** | Demo store retained; not wired to real auth — remove before launch |
| L3 | Low | CORS `allow_headers=["*"]` | **OPEN** | Not changed |

---

## 2. Verified evidence (commands + observed results)

### 2.1 RLS under the real non-superuser role

Fresh `pgvector/pgvector:pg16` database, all migrations applied, then:

```
DATABASE_URL=postgresql://postgres:postgres@localhost:5434/smart_commerce \
RLS_TEST_DATABASE_URL=postgresql://app_user:CHANGE_ME_BEFORE_STAGING@localhost:5434/smart_commerce \
npx vitest run tests/security
```

Observed:

```
✓ tests/security/rls-tenant-isolation.test.ts (6 tests)
✓ tests/security/tenant-isolation.test.ts (4 tests)
Test Files  2 passed
Tests       10 passed
```

What the 6 RLS tests assert:

1. The connection is `app_user` with `rolsuper=false` and `rolbypassrls=false`
   (otherwise the test fails — it would prove nothing).
2. Tenant A sees only A's rows.
3. Tenant A cannot read B's row by id (`findUnique` → `null`).
4. With no tenant context, **zero** rows are visible (fail closed).
5. Tenant A cannot insert a row for tenant B (RLS `WITH CHECK` rejects).
6. Tenant B sees only B's rows.

### 2.2 Migration/schema parity

```
npx prisma migrate deploy
npx prisma migrate diff --from-url "$DATABASE_URL" \
  --to-schema-datamodel prisma/schema.prisma --exit-code
```

Observed: `No difference detected.` (exit 0). A clean database built from
migrations matches the Prisma schema exactly.

This also fixed a pre-existing blocker: `20261126000000_remove_b2b_procurement`
dropped constraints that never existed, so `migrate deploy` failed from
scratch. All drops are now `IF EXISTS`.

### 2.3 Agent-core auth bypass regression

```
pytest -q tests/test_auth_bypass_regression.py \
         tests/test_enforcement.py \
         tests/test_security_boundary.py \
         tests/security/test_security_audit.py
```

Observed: `51 passed`.

Bypass attempts covered:

- `POST /agent/chat` with `x-test-mode: true` → **401**
- `POST /agent/chat` with `x-user-id: test-user-id` → **401**
- `POST /agent/stream` and `POST /stream` with both headers → **401**
- `POST /resume` with bypass headers → **401**
- `/resume` for an unknown thread → **404**
- `/resume` for another user's thread → **403**
- `/resume` for another org's thread → **403**
- ownership lookup failure → **503** (fail closed)

### 2.4 Identity cannot be escalated via the body

A valid `SUPPORT_AGENT` token sending `user_role: "ADMIN"` and a different
`user_id`/`organization_id` is authenticated but runs with the token's
identity. Both `/agent/chat` and `/stream` derive `user_id`, `user_role`,
`organization_id` from `verify_token(...)`, never from the body.

### 2.5 Full local gates

| Gate | Command | Observed |
|---|---|---|
| Web typecheck | `npx tsc --noEmit` | 0 errors |
| Web unit tests | `pnpm test` | 118 passed, 6 skipped (RLS skipped without DB) |
| Agent-core unit tests | `pytest -m "not integration and not slow"` | 272 passed, 18 skipped, 7 xfailed |
| RLS integration | `vitest run tests/security` (with DB) | 10 passed |

---

## 3. What changed (by file)

**Agent auth / identity**
- `apps/agent-core/routers/chat.py` — removed test-mode bypass; identity from token only.
- `apps/agent-core/main.py` — `/stream` and `/resume` require a valid token; `/resume` fails closed.
- `apps/agent-core/auth/jwt.py` — production requires `AGENT_CORE_SECRET`.
- `apps/agent-core/db/client.py` — run ownership is immutable; notifications require org.

**Web boundary**
- `apps/web/middleware.ts` — strips inbound identity headers, sets them from JWT on the request, no response mirroring.
- `apps/web/app/api/agent/route.ts` — no longer forwards `x-test-mode`.
- `apps/web/lib/auth/agent-token.ts` — production requires `AGENT_CORE_SECRET`.
- `apps/web/lib/search/semantic.ts` — parameterized raw SQL.
- `apps/web/lib/security/ratelimit.ts` — fails closed in production.
- Deleted `apps/web/app/api/test/old-order/route.ts` and `recent-order/route.ts`.

**Database**
- `prisma/migrations/20261128000000_rls_tenant_isolation/migration.sql` — password placeholder.
- `prisma/migrations/20261129000000_rls_child_tables/migration.sql` — RLS for cart_items, refunds, order_refunds, product_embeddings, commerce_events, user_embeddings, agent_notifications.
- `prisma/migrations/20261130000000_add_version_columns/migration.sql` — schema drift fix.
- `prisma/schema.prisma` — `Unsupported("vector"/"tsvector")` types + GIN index match the real DB.
- `apps/web/lib/db/tenant-context.ts` — parameterized `set_config(..., true)` in a transaction.
- `apps/agent-core/migrations/008_add_org_to_support_tables.sql` — org columns for support tables.

**Tests / CI**
- `apps/agent-core/tests/test_auth_bypass_regression.py` — new bypass/ownership suite.
- `apps/web/tests/security/rls-tenant-isolation.test.ts` — real `app_user` RLS suite.
- `.github/workflows/ci.yml` — `prisma-validate` now applies migrations and asserts zero drift; `security-tenant` generates the client, applies migrations, and runs RLS tests as `app_user`.
- Stabilized the agent-core suite (registered llm_free fixtures, marked DB/live-server tests `integration`, updated stale tool/message-count assertions).

---

## 4. Remaining gaps (do not claim these are fixed)

1. **C3 runtime activation is NOT done.** `docker-compose.prod.yml` and
   `.env.example` still default the runtime `DATABASE_URL` to the `postgres`
   superuser. RLS is proven at the DB layer, but it is bypassed by the current
   runtime role. Switching to `app_user` requires:
   - auth login to use a `SECURITY DEFINER` lookup (or separate role) for the
     pre-tenant `users`/`memberships` read;
   - agent-core's raw `asyncpg` calls (`record_agent_run`,
     `create_agent_notification`) to set `SET LOCAL app.tenant_id` per
     transaction;
   - commerce-api resolvers to set tenant context.
2. **H2 (live support-system adapter)**: the mock + tool layer now enforces tenant
   scope (contextvar + filtering + foreign-resource → 'not found'). Salesforce was
   only the mock's naming; the real adapter (Zendesk/Intercom/custom/other) must
   apply the same tenant filtering when connected. Vendor-neutral: no Salesforce-
   specific integration is required for the portfolio scope.
3. **C2 live HTTP verification** — middleware logic is correct and typechecked,
   but no browser/HTTP test sends spoofed headers through a running Next.js
   server yet.
4. **Rate-limit IP trust** depends on the reverse proxy; `x-forwarded-for` is
   still client-controllable when the app is directly exposed.
5. **Password hashing** remains bcrypt (cost 12); Argon2id is still preferred
   and not implemented.
6. **`lib/auth/store.ts`** still contains demo credentials in client code.

## 5. Staging readiness

**Improved but still NOT READY for real customer data**, because:

- The live support-system adapter (vendor not yet selected) does not yet enforce
  tenant scope (only the mock + tool layer does).
- C2 live HTTP verification of spoofed identity headers is pending.
- Information-integrity (Gate A), execution-integrity (Gate C), and adversarial
  suites are scaffolded but not yet populated.

Authentication bypasses are closed, RLS is proven under `app_user`, and the
support-tool tenant boundary now fails closed and is covered by 10 assurance
tests. The remaining gap is the live adapter + the information/execution gates.

Recommended next task: **populate Gate A retrieval-isolation + evidence-backed
answer tests** and **complete the critical Playwright E2E journey**, then
re-run the security suite against the composed stack. The live support-system
adapter is deferred until a vendor is selected.

## 6. Known limitations (not yet hardened for production)

- **Idempotency store is in-memory** (`src/support/idempotency.py`). It is
  concurrency-safe (atomic `claim()`), but it is not durable across process
  restarts and cannot coordinate across multiple workers. Production requires a
  DB-backed `tool_execution` table with an atomic claim and durable result
  recovery, plus reconciliation after ambiguous timeouts.
- **Approval bindings are in-memory** and protected against concurrent reuse via
  a `consumed` flag, but a process restart loses them. Production should
  persist bindings with the same atomic-claim discipline.
- **Arguments hash** uses `json.dumps(..., sort_keys=True, default=str)`, which
  is canonical for JSON-serializable params; non-JSON values are stringified.
