/**
 * Critical browser journey — the portfolio demo scenario.
 *
 * Authenticated as the org-A TEAM_LEAD (storage state from auth.setup.ts):
 *   1. Ask a support question answerable from tenant-owned knowledge.
 *   2. Inspect the retrieved source (evidence attribution).
 *   3. Confirm a cross-tenant article is NOT surfaced (billing is org-B's).
 *   4. Request a case action → graph pauses for human approval.
 *   5. Approve as TEAM_LEAD → exactly one execution, audit trail visible.
 *   6. Re-resuming the completed run is rejected (409) — no second dispatch.
 *   7. A question with no tenant evidence abstains instead of guessing.
 *
 * The support adapter behind the agent is an in-process MOCK (cases/articles
 * tagged org-A/org-B); auth, tenancy, RLS, policy, approval and audit are real.
 */
import { test, expect, type Page } from '@playwright/test'
import fs from 'fs'
import path from 'path'
import { fileURLToPath } from 'url'

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)
const DEMO_DIR = path.join(__dirname, '../../test-results/demo')

async function send(page: Page, text: string) {
  const input = page.getByTestId('chat-input')
  await input.fill(text)
  await input.press('Enter')
}

test.beforeAll(() => {
  fs.mkdirSync(DEMO_DIR, { recursive: true })
})

test.describe('critical browser journey (org-A team lead)', () => {
  test('evidence → approval pause → single execution → audit; duplicate resume rejected', async ({ page }) => {
    await page.goto('/support')
    await expect(page.getByText('TEAM_LEAD').first()).toBeVisible()

    // 1–2. Tenant-scoped knowledge question with source attribution.
    await send(page, 'How do I troubleshoot a login issue after a password reset?')
    await expect(page.getByText(/Troubleshooting Login Issues/)).toBeVisible({ timeout: 30_000 })
    await page.screenshot({ path: path.join(DEMO_DIR, '01-evidence.png'), fullPage: true })

    // 3. Cross-tenant evidence must not leak: the billing article belongs to
    // org-B, so org-A gets an honest "no evidence" instead.
    await send(page, 'Tell me about billing payment sync problems')
    await expect(page.getByText(/couldn't find any knowledge-base evidence/)).toBeVisible({ timeout: 30_000 })
    await expect(page.getByText(/Payment Gateway Integration/)).toHaveCount(0)

    // 4. Request a permitted action → approval pause (no execution yet).
    await send(page, 'Please close case 500000000, the issue is resolved')
    const card = page.getByTestId('approval-card')
    await expect(card).toBeVisible({ timeout: 30_000 })
    const threadId = (await page.getByTestId('approval-thread-id').innerText()).trim()
    expect(threadId.length).toBeGreaterThan(0)
    await page.screenshot({ path: path.join(DEMO_DIR, '02-approval-paused.png'), fullPage: true })

    // 5. TEAM_LEAD approves → single dispatch through the enforced path.
    await page.getByTestId('approve-btn').click()
    const audit = page.getByTestId('audit-trail')
    await expect(audit).toBeVisible({ timeout: 30_000 })
    await expect(audit).toContainText('EXECUTED')
    await expect(audit).toContainText('update_case')
    await expect(audit).toContainText('500000000')
    await expect(page.getByTestId('approval-card')).toHaveCount(0)
    await page.screenshot({ path: path.join(DEMO_DIR, '03-audit-executed.png'), fullPage: true })

    // 6. Duplicate resume → 409, and the audit still shows exactly one execution.
    const again = await page.request.post('/api/agent/resume', {
      data: { thread_id: threadId, decision: 'APPROVED' },
    })
    expect(again.status()).toBe(409)

    const auditResp = await page.request.get(`/api/agent/audit?thread_id=${encodeURIComponent(threadId)}`)
    expect(auditResp.ok()).toBeTruthy()
    const auditJson = await auditResp.json()
    expect(auditJson.executed_count).toBe(1)
  })

  test('insufficient evidence → abstention, no fabricated answer', async ({ page }) => {
    await page.goto('/support')
    await send(page, 'What is the weather on Mars today?')
    await expect(page.getByText(/couldn't find relevant evidence/)).toBeVisible({ timeout: 30_000 })
    await expect(page.getByText(/Troubleshooting Login Issues/)).toHaveCount(0)
  })
})
