# CI Verification — Portfolio Release Candidate

Verified commit: `4074d21` (tag `v1.0.0-rc.1`)
CI run (GitHub Actions, workflow **CI**, PR #10):
<https://github.com/AparnaP2/SupportPilot/actions/runs/47986828539>

All jobs passed:

| Job | Result |
| --- | --- |
| Typecheck (web) | ✅ |
| Lint (web) | ✅ |
| Unit tests (web) | ✅ |
| Python tests (agent-core) | ✅ |
| Prisma validate + migration drift | ✅ |
| Security — tenant isolation (Postgres) | ✅ |
| Browser journey (Playwright, real Postgres) | ✅ |
| Build (web) | ✅ |

The browser-journey job (ubuntu-24.04) applied all Prisma migrations
(including RLS + `app_user`), seeded the demo tenants/users with
`scripts/seed-demo.mjs`, installed Chromium, and ran the authenticated
Playwright journey (evidence → approval pause → single execution → audit,
plus cross-tenant / unauthorized / revoked-approver negatives and smoke).
Screenshots from the equivalent local run are alongside this file
(`01-evidence.png`, `02-approval-paused.png`, `03-audit-executed.png`), and
the job uploads its own Playwright evidence as a workflow artifact.

Preserved caveats (see README “Current limitations”):

- Web connects as least-privilege `app_user`; agent-core’s demo DSN is the
  Postgres superuser, so agent-core-side least-privilege is not demonstrated.
- Checkpointer + audit trail are in-memory/single-process in demo mode.
- Idempotency recovery is incomplete by design (no `FAILED`/reconciliation);
  the guarantee is no unsafe re-execution within the store boundary.
- The support-system adapter is an in-process mock; no live vendor
  integration is connected or claimed.
