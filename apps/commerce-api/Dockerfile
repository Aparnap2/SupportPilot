# syntax=docker/dockerfile:1
FROM node:22-alpine AS base
RUN apk add --no-cache libc6-compat openssl
WORKDIR /app

# ── deps ──────────────────────────────────────────────────────
FROM base AS deps
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY packages/errors/package.json ./packages/errors/
COPY packages/types/package.json ./packages/types/
COPY apps/commerce-api/package.json ./apps/commerce-api/
RUN corepack enable pnpm && pnpm install --frozen-lockfile

# ── builder ───────────────────────────────────────────────────
FROM base AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY packages ./packages
COPY apps/commerce-api ./apps/commerce-api
COPY prisma ./prisma
RUN corepack enable pnpm && \
    pnpm --filter @smart-commerce/commerce-api exec prisma generate --schema /app/prisma/schema.prisma 2>/dev/null || \
    (cd /app && npx prisma generate --schema /app/prisma/schema.prisma)

# ── runner ────────────────────────────────────────────────────
FROM base AS runner
WORKDIR /app

ENV NODE_ENV=production

RUN addgroup --system --gid 1001 nodejs && \
    adduser --system --uid 1001 commerce

COPY --from=builder --chown=commerce:nodejs /app/node_modules ./node_modules
COPY --from=builder --chown=commerce:nodejs /app/packages ./packages
COPY --from=builder --chown=commerce:nodejs /app/apps/commerce-api ./apps/commerce-api
COPY --from=builder --chown=commerce:nodejs /app/prisma ./prisma

USER commerce
EXPOSE 3001
ENV PORT=3001

HEALTHCHECK --interval=15s --timeout=5s --retries=5 \
  CMD wget -qO- http://localhost:3001/health || exit 1

CMD ["npx", "tsx", "apps/commerce-api/src/index.ts"]