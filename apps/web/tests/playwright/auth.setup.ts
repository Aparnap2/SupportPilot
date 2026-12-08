/**
 * Playwright auth setup — logs in each demo user through the real UI and
 * saves storage state for reuse.
 *
 * Users come from scripts/seed-demo.mjs (two tenants). Password is the
 * demo password (DEMO_PASSWORD env override, default DemoPass123!).
 */
import { test as setup } from '@playwright/test'
import path from 'path'
import { fileURLToPath } from 'url'
import fs from 'fs'

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)

const AUTH_DIR = path.join(__dirname, '.auth')
fs.mkdirSync(AUTH_DIR, { recursive: true })

const PASSWORD = process.env.DEMO_PASSWORD || 'DemoPass123!'

const USERS: Array<[string, string]> = [
  ['lead', 'lead@demo.local'],
  ['agent', 'agent@demo.local'],
  ['agent-b', 'agent-b@demo.local'],
  ['lead-b', 'lead-b@demo.local'],
  ['revoked', 'revoked@demo.local'],
]

for (const [name, email] of USERS) {
  setup(`authenticate ${name}`, async ({ page, baseURL }) => {
    await page.goto(`${baseURL}/auth/login`)
    await page.fill('[data-testid="email-input"]', email)
    await page.fill('[data-testid="password-input"]', PASSWORD)
    await page.click('[data-testid="login-btn"]')
    // Login lands on '/' which middleware redirects to /chat.
    await page.waitForURL('**/chat**', { timeout: 30_000 })
    await page.context().storageState({ path: path.join(AUTH_DIR, `${name}.json`) })
  })
}
