# Deploy — SupportPilot

This directory holds the **desired deployment state** (image tags only; no secrets).
Secrets live in GitHub Environments / a secrets manager.

## Files
- `staging-env.template` — staging image tags
- `production-env.template` — production image tags

## GitOps approach (solo-founder, GitHub Actions first)
- CI runs on PR/push (`.github/workflows/ci.yml`).
- On merge to `main`, `build.yml` builds immutable images tagged with the full commit SHA and pushes to ghcr.io.
- `deploy-staging.yml` updates the staging desired state (image tag) via a reviewed commit.
- `deploy-production.yml` promotes a verified image tag to production (requires `production` environment approval).
- `db-migrations.yml` runs `prisma migrate deploy` against a target DB (workflow_dispatch, restricted creds).
- `e2e.yml` runs Playwright smoke tests.

Kubernetes + Argo CD/Flux is intentionally NOT introduced yet. Add a reconciler only if hosting/scale requires it.

## Required GitHub settings
- Branch protection on `main`: require CI checks (typecheck, lint, tests, build), 1 review, no force push.
- Environments: `staging`, `production` (production requires reviewers).
- Secrets: `STAGING_DATABASE_URL`, `PRODUCTION_DATABASE_URL`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, plus `GITHUB_TOKEN` (auto).
- Prefer GitHub OIDC for cloud creds over long-lived keys.

## Rollback
Re-run `deploy-production.yml` with the previous known-good image tag (commit SHA). Database rollback requires a restore from backup — never auto-reset production.

## Manual infra still required
- Container registry (ghcr.io) is automatic via GITHUB_TOKEN.
- DNS / ingress / TLS termination at the hosting provider.
- Non-superuser DB role for RLS (see Run 4 follow-up).