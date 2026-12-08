import { prisma } from '@/lib/db/client'
import { Prisma } from '@prisma/client'
import { embedText, buildProductText, arrayToPgVector } from './embed'
import type { Product } from '@prisma/client'
import { withTenantContext, type TenantContext } from '@/lib/db/tenant-context'

export interface SemanticSearchOptions {
  limit?: number
  offset?: number
  minPrice?: number
  maxPrice?: number
  category?: string
  brand?: string
  inStock?: boolean
}

export interface ProductSearchResult {
  id: number
  name: string
  description: string | null
  price: number
  stock: number
  image: string | null
  category: string | null
  brand: string | null
  sku: string | null
  _score?: number
}

/**
 * Semantic product search.
 *
 * `Product` is under RLS, so every read runs inside a tenant-scoped
 * transaction. `ctx` is required: there is no "search everything" mode on the
 * request path — that would leak other tenants' catalogues.
 */
export async function semanticSearch(
  query: string,
  ctx: TenantContext,
  options: SemanticSearchOptions = {}
): Promise<ProductSearchResult[]> {
  const embedding = await embedText(query)
  if (!embedding) {
    console.warn('[semantic] No embedding generated, falling back to keyword search')
    return keywordSearch(query, ctx, options)
  }

  const limit = options.limit ?? 10
  const offset = options.offset ?? 0

  const vectorStr = arrayToPgVector(embedding)

  // Build filter fragments with Prisma.sql (parameterized — no string interpolation).
  const filterFrags: Prisma.Sql[] = []
  if (options.minPrice !== undefined) filterFrags.push(Prisma.sql`price >= ${options.minPrice}`)
  if (options.maxPrice !== undefined) filterFrags.push(Prisma.sql`price <= ${options.maxPrice}`)
  if (options.category) filterFrags.push(Prisma.sql`category = ${options.category}`)
  if (options.brand) filterFrags.push(Prisma.sql`brand = ${options.brand}`)
  if (options.inStock) filterFrags.push(Prisma.sql`stock > 0`)

  const whereSql = filterFrags.length > 0
    ? Prisma.sql`WHERE ${Prisma.join(filterFrags, ' AND ')}`
    : Prisma.sql``

  try {
    const results = await withTenantContext(prisma, ctx, (tx) =>
      tx.$queryRaw<Product[]>`
        SELECT id, name, description, price, stock, image, category, brand, sku,
               1 - (embedding <=> ${vectorStr}::vector) as similarity
        FROM "Product"
        ${whereSql}
        ORDER BY embedding <=> ${vectorStr}::vector
        LIMIT ${limit} OFFSET ${offset}
      `,
    )

    return results.map(p => ({
      id: p.id,
      name: p.name,
      description: p.description,
      price: p.price,
      stock: p.stock,
      image: p.image,
      category: p.category,
      brand: p.brand,
      sku: p.sku,
      _score: Number((p as { similarity?: unknown }).similarity ?? 0),
    }))
  } catch (error) {
    console.error('[semantic] Search failed:', error)
    return keywordSearch(query, ctx, options)
  }
}

/** Keyword (FTS-free) fallback search, tenant-scoped. */
export async function keywordSearch(
  query: string,
  ctx: TenantContext,
  options: SemanticSearchOptions = {}
): Promise<ProductSearchResult[]> {
  const limit = options.limit ?? 10
  const offset = options.offset ?? 0

  const where: Prisma.ProductWhereInput = {
    OR: [
      { name: { contains: query, mode: 'insensitive' } },
      { description: { contains: query, mode: 'insensitive' } },
      { category: { contains: query, mode: 'insensitive' } },
      { brand: { contains: query, mode: 'insensitive' } },
    ],
  }

  if (options.minPrice !== undefined || options.maxPrice !== undefined) {
    where.price = {
      ...(options.minPrice !== undefined ? { gte: options.minPrice } : {}),
      ...(options.maxPrice !== undefined ? { lte: options.maxPrice } : {}),
    }
  }
  if (options.category) where.category = options.category
  if (options.brand) where.brand = options.brand
  if (options.inStock) where.stock = { gt: 0 }

  const products = await withTenantContext(prisma, ctx, (tx) =>
    tx.product.findMany({
      where,
      take: limit,
      skip: offset,
      orderBy: { name: 'asc' },
    }),
  )

  return products.map(p => ({
    id: p.id,
    name: p.name,
    description: p.description,
    price: p.price,
    stock: p.stock,
    image: p.image,
    category: p.category,
    brand: p.brand,
    sku: p.sku,
  }))
}

/** Hybrid: semantic results first, then keyword-only results. Tenant-scoped. */
export async function hybridSearch(
  query: string,
  ctx: TenantContext,
  options: SemanticSearchOptions = {}
): Promise<ProductSearchResult[]> {
  const semanticResults = await semanticSearch(query, ctx, {
    ...options,
    limit: options.limit ?? 20,
  })

  if (semanticResults.length === 0) {
    return keywordSearch(query, ctx, options)
  }

  const semanticIds = new Set(semanticResults.map(r => r.id))
  const keywordResults = await keywordSearch(query, ctx, { ...options, limit: 50 })

  const keywordOnly = keywordResults.filter(r => !semanticIds.has(r.id))
  const combined = [...semanticResults, ...keywordOnly]

  return combined.slice(0, options.limit ?? 10)
}

/** Generate and store an embedding for one product, tenant-scoped. */
export async function ensureProductEmbedding(
  productId: number,
  ctx: TenantContext,
): Promise<boolean> {
  const rows = await withTenantContext(prisma, ctx, (tx) =>
    tx.$queryRaw<
      Array<Pick<Product, 'name' | 'description' | 'category' | 'brand' | 'sku'> & {
        has_embedding: boolean
      }>
    >`
      SELECT name, description, category, brand, sku,
             (embedding IS NOT NULL) AS has_embedding
      FROM "Product"
      WHERE id = ${productId}
    `,
  )

  const product = rows[0]
  if (!product) return false
  if (product.has_embedding) return true

  const text = buildProductText(product)
  const embedding = await embedText(text)
  if (!embedding) return false

  try {
    const vectorStr = arrayToPgVector(embedding)
    await withTenantContext(prisma, ctx, (tx) =>
      tx.$executeRaw`UPDATE "Product" SET embedding = ${vectorStr}::vector WHERE id = ${productId}`,
    )
    return true
  } catch (error) {
    console.error('[semantic] Failed to store embedding:', error)
    return false
  }
}

/**
 * Backfill embeddings for every product missing one.
 *
 * MAINTENANCE JOB — cross-tenant by design. It must run with the privileged
 * `MIGRATION_DATABASE_URL` role (see scripts/embed-products.ts); under the
 * runtime `app_user` role with no tenant context, RLS makes this a no-op.
 */
export async function embedAllProducts(): Promise<{ success: number; failed: number }> {
  const products = await prisma.$queryRaw<Pick<Product, 'id' | 'name' | 'description' | 'category' | 'brand' | 'sku'>[]>`
    SELECT id, name, description, category, brand, sku FROM "Product" WHERE embedding IS NULL
  `

  let success = 0
  let failed = 0

  for (const product of products) {
    const text = buildProductText(product)
    const embedding = await embedText(text)

    if (!embedding) {
      failed++
      continue
    }

    try {
      const vectorStr = arrayToPgVector(embedding)
      await prisma.$executeRaw`UPDATE "Product" SET embedding = ${vectorStr}::vector WHERE id = ${product.id}`
      success++
    } catch (error) {
      console.error(`[embed] Failed to embed product ${product.id}:`, error)
      failed++
    }
  }

  return { success, failed }
}
