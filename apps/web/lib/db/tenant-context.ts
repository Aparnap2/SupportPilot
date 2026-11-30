/**
 * Tenant context for RLS enforcement.
 *
 * Sets transaction-scoped GUCs (app.tenant_id, app.user_id) that the
 * Postgres RLS policies (see prisma/migrations/*_rls_* ) consume.
 *
 * MUST be called inside a transaction, and every tenant-owned query in the
 * callback must go through `tx` — never the outer client — otherwise the
 * query runs on a different pooled connection without the GUCs set.
 *
 * `set_config(name, value, is_local => true)` is parameterized and scoped to
 * the current transaction, so it cannot leak across pooled connections.
 *
 * Usage:
 *   await withTenantContext(prisma, { organizationId, userId }, async (tx) => {
 *     return tx.order.findMany()
 *   })
 */

import { Prisma, PrismaClient } from '@prisma/client'

export interface TenantContext {
  organizationId: string
  userId: string
}

/**
 * Run `fn` with tenant GUCs set for the duration of one transaction.
 *
 * @throws if organizationId/userId are empty — fail closed rather than
 *         running tenant queries with no context (RLS would hide all rows,
 *         which is safe but silently wrong; an explicit error is better).
 */
export async function withTenantContext<T>(
  prisma: PrismaClient,
  ctx: TenantContext,
  fn: (tx: Prisma.TransactionClient) => Promise<T>,
): Promise<T> {
  if (!ctx.organizationId) {
    throw new Error('withTenantContext: organizationId is required')
  }
  if (!ctx.userId) {
    throw new Error('withTenantContext: userId is required')
  }

  return prisma.$transaction(async (tx) => {
    // Parameterized; `true` = transaction-local (equivalent to SET LOCAL).
    await tx.$executeRaw`SELECT set_config('app.tenant_id', ${ctx.organizationId}, true)`
    await tx.$executeRaw`SELECT set_config('app.user_id', ${ctx.userId}, true)`
    return fn(tx)
  })
}

/**
 * Run `fn` with only `app.user_id` set — for self-scoped reads (e.g. the
 * current user's own profile) that do not need an organization context.
 *
 * The `users` RLS policy is `id = current_setting('app.user_id')`, so this is
 * sufficient and does not widen visibility to other users.
 */
export async function withUserContext<T>(
  prisma: PrismaClient,
  userId: string,
  fn: (tx: Prisma.TransactionClient) => Promise<T>,
): Promise<T> {
  if (!userId) {
    throw new Error('withUserContext: userId is required')
  }
  return prisma.$transaction(async (tx) => {
    await tx.$executeRaw`SELECT set_config('app.user_id', ${userId}, true)`
    return fn(tx)
  })
}

/**
 * Convenience wrapper for queries that should run without tenant context
 * (e.g. health checks). Kept explicit so call sites are auditable.
 */
export async function withoutTenantContext<T>(
  prisma: PrismaClient,
  fn: (tx: Prisma.TransactionClient) => Promise<T>,
): Promise<T> {
  return prisma.$transaction(async (tx) => fn(tx))
}

/**
 * Return the current transaction's tenant GUCs (for diagnostics/tests).
 * Returns nulls when no context has been set.
 */
export async function currentTenantContext(
  tx: Prisma.TransactionClient,
): Promise<{ tenantId: string | null; userId: string | null }> {
  const rows = await tx.$queryRaw<
    Array<{ tenant_id: string | null; user_id: string | null }>
  >`SELECT current_setting('app.tenant_id', true) AS tenant_id,
           current_setting('app.user_id', true) AS user_id`
  const row = rows[0]
  return { tenantId: row?.tenant_id ?? null, userId: row?.user_id ?? null }
}
