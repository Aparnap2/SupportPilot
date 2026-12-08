import { test, expect } from '@playwright/test'

test.describe('SupportPilot smoke', () => {
  test('login page renders', async ({ page }) => {
    await page.goto('/auth/login')
    await expect(page.getByRole('heading', { name: /welcome back/i })).toBeVisible()
    await expect(page.locator('input[type="email"]')).toBeVisible()
    await expect(page.locator('input[type="password"]')).toBeVisible()
  })

  test('unauthenticated /support redirects to login', async ({ page }) => {
    await page.goto('/support')
    await expect(page).toHaveURL(/\/auth\/login/)
  })

  test('unauthenticated /team-lead redirects to login', async ({ page }) => {
    await page.goto('/team-lead')
    await expect(page).toHaveURL(/\/auth\/login/)
  })
})
