-- Run 10: reconcile schema drift.
--
-- The Prisma schema declares `version` on Product and Cart (optimistic
-- concurrency), but no migration ever added the columns, so a freshly
-- migrated database did not match the generated client. This adds them.
ALTER TABLE "Product" ADD COLUMN IF NOT EXISTS "version" INTEGER NOT NULL DEFAULT 1;
ALTER TABLE "carts"   ADD COLUMN IF NOT EXISTS "version" INTEGER NOT NULL DEFAULT 1;
