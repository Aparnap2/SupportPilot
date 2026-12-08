/**
 * Playwright configuration — critical browser journey + security negatives.
 *
 * Runs the REAL stack:
 *   - web (Next.js) against Postgres as the least-privilege `app_user` (RLS on)
 *   - agent-core (FastAPI/LangGraph) with LLM_PROVIDER=scripted (deterministic
 *     tool selection; real tools/policy/tenant filtering/HITL) and
 *     SALESFORCE_MODE=mock (in-process mock support adapter — NOT a live
 *     vendor integration; cases/articles are mock data tagged org-A/org-B).
 *
 * Prerequisites (see README "Demo" section):
 *   docker compose up -d postgres   (or your Postgres on $DEMO_PG_PORT)
 *   ./node_modules/.bin/prisma migrate deploy --schema prisma/schema.prisma
 *   MIGRATION_DATABASE_URL=… node apps/web/scripts/seed-demo.mjs
 *
 * Env overrides:
 *   DEMO_WEB_DATABASE_URL    app_user DSN for the web app
 *   DEMO_ADMIN_DATABASE_URL  superuser DSN for agent-core + seed/revocation helpers
 *   NEXT_PUBLIC_BASE_URL     web base URL (default http://localhost:3000)
 */
import { defineConfig } from '@playwright/test'
import path from 'path'
import { fileURLToPath } from 'url'

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)

const baseURL = process.env.NEXT_PUBLIC_BASE_URL || 'http://localhost:3000'
const agentURL = process.env.AGENT_CORE_URL || 'http://127.0.0.1:8000'

const pgPort = process.env.DEMO_PG_PORT || '5432'
const adminDatabaseUrl =
  process.env.DEMO_ADMIN_DATABASE_URL ||
  `postgresql://postgres:postgres@localhost:${pgPort}/smart_commerce`
const webDatabaseUrl =
  process.env.DEMO_WEB_DATABASE_URL ||
  `postgresql://app_user:CHANGE_ME_BEFORE_STAGING@localhost:${pgPort}/smart_commerce`

const agentSecret = process.env.AGENT_CORE_SECRET || 'demo-agent-secret-change-me'
const authSecret = process.env.AUTH_SECRET || process.env.NEXTAUTH_SECRET || 'demo-auth-secret-change-me'

export default defineConfig({
  testDir: './e2e',
  // Serial: tests share one mock support adapter and one database; the
  // revoked-approver test mutates a membership row.
  workers: 1,
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  timeout: 120_000,
  reporter: [
    ['list'],
    ['html', { outputFolder: 'playwright-report', open: 'never' }],
  ],

  webServer: [
    {
      command: '.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000',
      cwd: '../../agent-core',
      url: `${agentURL}/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      env: {
        LLM_PROVIDER: 'scripted',
        SALESFORCE_MODE: 'mock',
        AGENT_CORE_SECRET: agentSecret,
        AUTH_SECRET: authSecret,
        NEXTAUTH_SECRET: authSecret,
        DATABASE_URL: adminDatabaseUrl,
        APP_ENV: 'development',
      },
    },
    {
      command: 'pnpm dev',
      cwd: '..',
      url: baseURL,
      reuseExistingServer: !process.env.CI,
      timeout: 180_000,
      env: {
        DATABASE_URL: webDatabaseUrl,
        AUTH_SECRET: authSecret,
        NEXTAUTH_SECRET: authSecret,
        NEXTAUTH_URL: baseURL,
        AGENT_CORE_SECRET: agentSecret,
        AGENT_CORE_URL: agentURL,
        NODE_ENV: 'development',
      },
    },
  ],

  use: {
    baseURL,
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
    trace: 'on-first-retry',
    navigationTimeout: 60_000,
    actionTimeout: 15_000,
  },

  projects: [
    {
      name: 'setup',
      testDir: './playwright',
      testMatch: 'auth.setup.ts',
      use: { baseURL },
    },
    {
      name: 'smoke',
      testMatch: 'smoke.spec.ts',
      use: { baseURL },
    },
    {
      name: 'demo',
      testMatch: ['support-journey.spec.ts', 'security-negative.spec.ts'],
      use: {
        baseURL,
        storageState: path.join(__dirname, 'playwright/.auth/lead.json'),
      },
      dependencies: ['setup'],
    },
  ],
})
