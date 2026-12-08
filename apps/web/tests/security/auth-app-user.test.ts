// @vitest-environment node
/**
 * Auth under the real non-superuser `app_user` role (audit C3).
 *
 * Login and signup are the two flows that must work *before* tenant context
 * exists, while `users` / `organizations` / `memberships` are protected by RLS.
 * They go through SECURITY DEFINER functions (migration
 * 20261201000000_auth_security_definer). These tests prove:
 *
 *   - the runtime role is genuinely unprivileged (no superuser, no BYPASSRLS);
 *   - signup creates org + user + OWNER membership atomically as app_user;
 *   - login lookup and membership lookup work as app_user;
 *   - app_user still cannot read those tables directly without context.
 *
 * Skipped unless RLS_TEST_DATABASE_URL and DATABASE_URL are set.
 */

import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { PrismaClient } from '@prisma/client'
import {
  findUserForLogin,
  findPrimaryMembership,
  registerUser,
} from '@/lib/auth/user-store'

const APP_URL = process.env.RLS_TEST_DATABASE_URL
const ADMIN_URL = process.env.DATABASE_URL

const describeIfRls = APP_URL && ADMIN_URL ? describe : describe.skip

describeIfRls('auth as app_user (RLS active)', () => {
  let admin: PrismaClient
  let app: PrismaClient
  let email: string
  let createdUserId: string | undefined
  let createdOrgId: string | undefined

  beforeAll(() => {
    admin = new PrismaClient({ datasources: { db: { url: ADMIN_URL } } })
    app = new PrismaClient({ datasources: { db: { url: APP_URL } } })
    email = `rls-auth-${Date.now()}@example.test`
  })

  afterAll(async () => {
    if (admin) {
      if (createdUserId) {
        await admin.user.deleteMany({ where: { id: createdUserId } })
      }
      if (createdOrgId) {
        await admin.organization.deleteMany({ where: { id: createdOrgId } })
      }
      await admin.$disconnect()
    }
    if (app) await app.$disconnect()
  })

  it('runtime role is app_user without superuser or BYPASSRLS', async () => {
    const rows = await app.$queryRaw<
      Array<{ current_user: string; rolsuper: boolean; rolbypassrls: boolean }>
    >`SELECT current_user,
             (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) AS rolsuper,
             (SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user) AS rolbypassrls`

    expect(rows[0].current_user).toBe('app_user')
    expect(rows[0].rolsuper).toBe(false)
    expect(rows[0].rolbypassrls).toBe(false)
  })

  it('signup creates org + user + OWNER membership as app_user', async () => {
    const user = await registerUser({
      email,
      passwordHash: 'bcrypt-hash-placeholder',
      name: 'RLS Auth User',
      client: app,
    })

    createdUserId = user.id
    createdOrgId = user.organizationId

    expect(user.email).toBe(email)
    expect(user.orgRole).toBe('OWNER')

    // Verify through the privileged connection (bypasses RLS) that all three
    // rows exist and are linked.
    const org = await admin.organization.findUnique({
      where: { id: user.organizationId },
    })
    const membership = await admin.membership.findFirst({
      where: { userId: user.id, organizationId: user.organizationId },
    })
    const dbUser = await admin.user.findUnique({ where: { id: user.id } })

    expect(org).not.toBeNull()
    expect(dbUser?.defaultOrgId).toBe(user.organizationId)
    expect(membership?.role).toBe('OWNER')
  })

  it('login lookup works as app_user', async () => {
    const user = await findUserForLogin(email, app)
    expect(user).not.toBeNull()
    expect(user?.email).toBe(email)
    expect(user?.id).toBe(createdUserId)
  })

  it('login lookup is case-insensitive', async () => {
    const user = await findUserForLogin(email.toUpperCase(), app)
    expect(user?.id).toBe(createdUserId)
  })

  it('primary membership lookup works as app_user', async () => {
    const membership = await findPrimaryMembership(createdUserId as string, app)
    expect(membership).toEqual({
      organizationId: createdOrgId,
      role: 'OWNER',
    })
  })

  it('unknown email returns null', async () => {
    const user = await findUserForLogin('nobody-here@example.test', app)
    expect(user).toBeNull()
  })

  it('duplicate signup is rejected (unique violation)', async () => {
    await expect(
      registerUser({
        email,
        passwordHash: 'another-hash',
        name: 'Duplicate',
        client: app,
      }),
    ).rejects.toThrow()
  })

  it('app_user cannot read users/orgs/memberships directly without context', async () => {
    // No app.tenant_id / app.user_id set → RLS hides everything.
    expect(await app.user.count()).toBe(0)
    expect(await app.organization.count()).toBe(0)
    expect(await app.membership.count()).toBe(0)
  })

  it('app_user cannot escalate by inserting a membership directly', async () => {
    // Even with a tenant context, the memberships table has no INSERT policy,
    // so a runtime role cannot grant itself a role.
    await expect(
      app.$transaction(async (tx) => {
        await tx.$executeRaw`SELECT set_config('app.tenant_id', ${createdOrgId}, true)`
        await tx.$executeRaw`SELECT set_config('app.user_id', ${createdUserId}, true)`
        return tx.membership.create({
          data: {
            id: `evil-${Date.now()}`,
            userId: createdUserId as string,
            organizationId: createdOrgId as string,
            role: 'OWNER',
          },
        })
      }),
    ).rejects.toThrow()
  })
})
