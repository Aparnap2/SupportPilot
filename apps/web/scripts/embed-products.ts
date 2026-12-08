#!/usr/bin/env node

/**
 * Backfill product embeddings.
 *
 * MAINTENANCE JOB — cross-tenant by design. It must connect with a privileged
 * role (MIGRATION_DATABASE_URL), not the runtime `app_user`, because RLS hides
 * other tenants' products from `app_user` without a tenant context.
 *
 * Usage:
 *   DATABASE_URL="$MIGRATION_DATABASE_URL" pnpm tsx scripts/embed-products.ts
 */

import { prisma } from '../lib/prisma/client'
import { embedAllProducts } from '../lib/search/semantic'

async function main() {
  console.log('[embed-products] Starting bulk embedding...')

  try {
    const role = await prisma.$queryRaw<
      Array<{ current_user: string; rolsuper: boolean; rolbypassrls: boolean }>
    >`SELECT current_user,
             (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) AS rolsuper,
             (SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user) AS rolbypassrls`

    const r = role[0]
    if (!r || (!r.rolsuper && !r.rolbypassrls)) {
      console.error(
        `[embed-products] Refusing to run as '${r?.current_user}': RLS hides ` +
          `other tenants' products. Set DATABASE_URL="$MIGRATION_DATABASE_URL".`,
      )
      process.exit(1)
    }

    const result = await embedAllProducts()
    console.log(`[embed-products] Done! Success: ${result.success}, Failed: ${result.failed}`)

    const total = await prisma.product.count()
    const embeddedResult = await prisma.$queryRaw<[{ count: bigint }]>`
      SELECT COUNT(*) as count FROM "Product" WHERE embedding IS NOT NULL
    `
    const embedded = Number(embeddedResult[0]?.count ?? 0)
    console.log(`[embed-products] Total products: ${total}, Embedded: ${embedded}`)

    process.exit(result.failed > 0 ? 1 : 0)
  } catch (error) {
    console.error('[embed-products] Fatal error:', error)
    process.exit(1)
  } finally {
    await prisma.$disconnect()
  }
}

main()
