/**
 * Tenant context for RLS enforcement.
 *
 * Sets transaction-scoped GUCs (app.tenant_id, app.user_id) that the
 * Postgres RLS policies (see migration 20261128000000_rls_tenant_isolation)
 * consume. Must be called inside a transaction before any tenant-owned query.
 *
 * Usage:
 *   await withTenantContext(prisma, orgId, userId, async (tx) => {
 *     return tx.order.findMany()
 *   })
 */

import { PrismaClient } from '@prisma/client'

export async function withTenantContext<T>(
  prisma: PrismaClient,
  orgId: string,
  userId: string,
  fn: (tx: PrismaClient) => Promise<T>,
): Promise<T> {
  return prisma.$transaction(async (tx) => {
    await tx.$executeRawUnsafe(`SET LOCAL app.tenant_id = '${orgId.replace(/'/g, "''")}'`)
    await tx.$executeRawUnsafe(`SET LOCAL app.user_id = '${userId.replace(/'/g, "''")}'`)
    return fn(tx as unknown as PrismaClient)
  })
}
