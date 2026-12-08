/**
 * Negative security scenarios through real HTTP paths (browser session →
 * web proxy → agent-core), complementing support-journey.spec.ts.
 *
 * Covered here:
 *   - unauthenticated access rejected
 *   - cross-tenant knowledge: org-B sees its own evidence, never org-A's
 *   - cross-tenant action: org-B lead approval cannot execute on an org-A
 *     case (tool returns "not found"; audit shows EXECUTION_BLOCKED, and
 *     EXECUTED count stays 0)
 *   - unauthorized approver (SUPPORT_AGENT) → 403, no dispatch
 *   - revoked approver (membership deleted mid-flight) → 403, no dispatch
 *
 * Modified-argument rejection is covered at the agent-core level
 * (tests/assurance/execution_integrity/test_approval_provenance.py) because
 * pending actions are server-side state with no client mutation surface.
 */
import { test, expect, type APIRequestContext, type Browser } from '@playwright/test'
import { PrismaClient } from '@prisma/client'
import path from 'path'
import { fileURLToPath } from 'url'

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)

function storageState(name: string): string {
  return path.join(__dirname, '../playwright/.auth', `${name}.json`)
}

async function apiAs(browser: Browser, user: string): Promise<APIRequestContext> {
  const ctx = await browser.newContext({ storageState: storageState(user) })
  return ctx.request
}

/** Start a chat that proposes closing a case; return the run thread_id. */
async function proposeClose(request: APIRequestContext, caseId = '500000000'): Promise<string> {
  const resp = await request.post('/api/agent', {
    data: { messages: [{ role: 'user', content: `Please close case ${caseId}, the issue is resolved` }] },
  })
  expect(resp.ok(), await resp.text().catch(() => '')).toBeTruthy()
  const body = await resp.text()
  let threadId = ''
  for (const line of body.split('\n')) {
    if (line.startsWith('data: ')) {
      try {
        const parsed = JSON.parse(line.slice(6))
        if (parsed?.threadId) threadId = parsed.threadId
      } catch {
        /* ignore non-JSON lines */
      }
    }
  }
  expect(threadId, 'agent must emit a thread_id').toBeTruthy()
  expect(body).toContain('approval_required')
  return threadId
}

async function auditFor(request: APIRequestContext, threadId: string) {
  const resp = await request.get(`/api/agent/audit?thread_id=${encodeURIComponent(threadId)}`)
  expect(resp.ok()).toBeTruthy()
  return resp.json()
}

test.describe('negative security scenarios', () => {
  test('unauthenticated /support redirects to login', async ({ browser }) => {
    // Explicitly empty storage: project storageState must not leak in.
    const ctx = await browser.newContext({ storageState: { cookies: [], origins: [] } })
    const page = await ctx.newPage()
    await page.goto('/support')
    await expect(page).toHaveURL(/\/auth\/login/)
    await ctx.close()
  })

  test('cross-tenant knowledge isolation (org-B)', async ({ browser }) => {
    const ctx = await browser.newContext({ storageState: storageState('agent-b') })
    const page = await ctx.newPage()
    await page.goto('/support')

    // org-B sees its OWN billing article…
    await page.getByTestId('chat-input').fill('Tell me about billing payment sync problems')
    await page.getByTestId('chat-input').press('Enter')
    await expect(page.getByText(/Payment Gateway Integration/)).toBeVisible({ timeout: 30_000 })

    // …but never org-A's login article.
    await page.getByTestId('chat-input').fill('How do I troubleshoot a login issue after a password reset?')
    await page.getByTestId('chat-input').press('Enter')
    await expect(page.getByText(/couldn't find any knowledge-base evidence/)).toBeVisible({ timeout: 30_000 })
    await ctx.close()
  })

  test('cross-tenant action is blocked at execution (no EXECUTED event)', async ({ browser }) => {
    const leadB = await apiAs(browser, 'lead-b')
    const threadId = await proposeClose(leadB, '500000000') // org-A case

    const resume = await leadB.post('/api/agent/resume', {
      data: { thread_id: threadId, decision: 'APPROVED' },
    })
    expect(resume.status()).toBe(200)

    const audit = await auditFor(leadB, threadId)
    expect(audit.executed_count).toBe(0)
    const events = (audit.events as Array<{ event: string }>).map((e) => e.event)
    expect(events).toContain('EXECUTION_BLOCKED')
    expect(events).not.toContain('EXECUTED')
  })

  test('unauthorized approver (SUPPORT_AGENT) → 403, no dispatch', async ({ browser }) => {
    // A lead creates the approval thread; a SUPPORT_AGENT (non-owner,
    // non-approver) must not be able to resume/approve it.
    const lead = await apiAs(browser, 'lead')
    const threadId = await proposeClose(lead)

    const agent = await apiAs(browser, 'agent')
    const resume = await agent.post('/api/agent/resume', {
      data: { thread_id: threadId, decision: 'APPROVED' },
    })
    expect(resume.status()).toBe(403)

    const audit = await auditFor(lead, threadId)
    expect(audit.executed_count).toBe(0)
  })

  test('revoked approver (membership deleted) → 403, no dispatch', async ({ browser }) => {
    const lead = await apiAs(browser, 'lead')
    const threadId = await proposeClose(lead)

    const adminUrl =
      process.env.DEMO_ADMIN_DATABASE_URL ||
      `postgresql://postgres:postgres@localhost:${process.env.DEMO_PG_PORT || '5432'}/smart_commerce`
    const admin = new PrismaClient({ datasources: { db: { url: adminUrl } } })
    try {
      await admin.membership.deleteMany({ where: { userId: 'user-revoked-a' } })

      const revoked = await apiAs(browser, 'revoked')
      const resume = await revoked.post('/api/agent/resume', {
        data: { thread_id: threadId, decision: 'APPROVED' },
      })
      expect(resume.status()).toBe(403)

      const audit = await auditFor(lead, threadId)
      expect(audit.executed_count).toBe(0)
    } finally {
      // Restore so re-runs (and other tests) see the seeded membership again.
      await admin.membership.upsert({
        where: { userId_organizationId: { userId: 'user-revoked-a', organizationId: 'org-A' } },
        update: { role: 'SUPPORT_MANAGER' },
        create: {
          id: 'membership-user-revoked-a',
          userId: 'user-revoked-a',
          organizationId: 'org-A',
          role: 'SUPPORT_MANAGER',
        },
      })
      await admin.$disconnect()
    }
  })
})
