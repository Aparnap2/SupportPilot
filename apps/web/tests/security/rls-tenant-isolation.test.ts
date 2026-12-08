// @vitest-environment node
/**
 * Real-Postgres RLS test — runs as the non-superuser `app_user` role.
 *
 * This is the test the audit (C3) demanded: it proves tenant isolation is
 * enforced by the database itself, not just by application filters.
 *
 * It only runs when RLS_TEST_DATABASE_URL is set (CI security-tenant job).
 * In that job the URL points at `app_user`, whose password is set by the RLS
 * migration. The test FAILS if the connection is a superuser or has
 * BYPASSRLS — because then it would prove nothing.
 *
 * Seed writes use a privileged admin connection (DATABASE_URL); all
 * assertions use the app_user connection with transaction-scoped GUCs.
 */

import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { PrismaClient } from '@prisma/client'

const APP_URL = process.env.RLS_TEST_DATABASE_URL
const ADMIN_URL = process.env.DATABASE_URL

const ORG_A = 'rls-org-a'
const ORG_B = 'rls-org-b'
const USER_A = 'rls-user-a'
const USER_B = 'rls-user-b'

const describeIfRls = APP_URL && ADMIN_URL ? describe : describe.skip

describeIfRls('RLS tenant isolation (app_user)', () => {
  let admin: PrismaClient
  let app: PrismaClient
  let productAId: number
  let productBId: number

  beforeAll(async () => {
    admin = new PrismaClient({ datasources: { db: { url: ADMIN_URL } } })
    app = new PrismaClient({ datasources: { db: { url: APP_URL } } })

    // Clean any prior fixtures (admin bypasses RLS).
    await admin.product.deleteMany({ where: { name: { startsWith: 'RLS-' } } })
    await admin.organization.deleteMany({ where: { id: { in: [ORG_A, ORG_B] } } })

    await admin.organization.createMany({
      data: [
        { id: ORG_A, name: 'RLS Org A', slug: 'rls-org-a' },
        { id: ORG_B, name: 'RLS Org B', slug: 'rls-org-b' },
      ],
    })

    const a = await admin.product.create({
      data: { organizationId: ORG_A, name: 'RLS-Product-A', price: 10, stock: 1 },
    })
    const b = await admin.product.create({
      data: { organizationId: ORG_B, name: 'RLS-Product-B', price: 20, stock: 1 },
    })
    productAId = a.id
    productBId = b.id
  })

  afterAll(async () => {
    if (admin) {
      await admin.product.deleteMany({ where: { name: { startsWith: 'RLS-' } } })
      await admin.organization.deleteMany({ where: { id: { in: [ORG_A, ORG_B] } } })
      await admin.$disconnect()
    }
    if (app) await app.$disconnect()
  })

  it('connects as a non-superuser role without BYPASSRLS', async () => {
    const rows = await app.$queryRaw<
      Array<{ current_user: string; rolsuper: boolean; rolbypassrls: boolean }>
    >`SELECT current_user,
             (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) AS rolsuper,
             (SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user) AS rolbypassrls`

    expect(rows[0].current_user).toBe('app_user')
    expect(rows[0].rolsuper).toBe(false)
    expect(rows[0].rolbypassrls).toBe(false)
  })

  it('tenant A sees only tenant A rows', async () => {
    const seen = await app.$transaction(async (tx) => {
      await tx.$executeRaw`SELECT set_config('app.tenant_id', ${ORG_A}, true)`
      await tx.$executeRaw`SELECT set_config('app.user_id', ${USER_A}, true)`
      return tx.product.findMany({ where: { name: { startsWith: 'RLS-' } } })
    })

    expect(seen.map((p) => p.id)).toEqual([productAId])
    expect(seen.every((p) => p.organizationId === ORG_A)).toBe(true)
  })

  it('tenant A cannot read tenant B row by id', async () => {
    const found = await app.$transaction(async (tx) => {
      await tx.$executeRaw`SELECT set_config('app.tenant_id', ${ORG_A}, true)`
      await tx.$executeRaw`SELECT set_config('app.user_id', ${USER_A}, true)`
      return tx.product.findUnique({ where: { id: productBId } })
    })

    expect(found).toBeNull()
  })

  it('no tenant context fails closed (sees zero rows)', async () => {
    const count = await app.product.count({
      where: { name: { startsWith: 'RLS-' } },
    })
    expect(count).toBe(0)
  })

  it('tenant A cannot insert a row for tenant B (WITH CHECK)', async () => {
    await expect(
      app.$transaction(async (tx) => {
        await tx.$executeRaw`SELECT set_config('app.tenant_id', ${ORG_A}, true)`
        await tx.$executeRaw`SELECT set_config('app.user_id', ${USER_A}, true)`
        return tx.product.create({
          data: { organizationId: ORG_B, name: 'RLS-Evil', price: 1, stock: 1 },
        })
      }),
    ).rejects.toThrow()
  })

  it('tenant B sees only tenant B rows', async () => {
    const seen = await app.$transaction(async (tx) => {
      await tx.$executeRaw`SELECT set_config('app.tenant_id', ${ORG_B}, true)`
      await tx.$executeRaw`SELECT set_config('app.user_id', ${USER_B}, true)`
      return tx.product.findMany({ where: { name: { startsWith: 'RLS-' } } })
    })

    expect(seen.map((p) => p.id)).toEqual([productBId])
  })
})
