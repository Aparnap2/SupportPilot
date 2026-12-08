-- Run 4: Multi-tenancy (Organization + Membership)
-- Forward migration; preserves history.

-- CreateEnum
CREATE TYPE "OrgRole" AS ENUM ('OWNER', 'ADMIN', 'SUPPORT_MANAGER', 'SUPPORT_AGENT', 'VIEWER');

-- AlterTable
ALTER TABLE "users" ADD COLUMN     "default_org_id" TEXT;

-- AlterTable
ALTER TABLE "carts" ADD COLUMN     "organization_id" TEXT;

-- AlterTable
ALTER TABLE "documents" ADD COLUMN     "organization_id" TEXT;

-- AlterTable
ALTER TABLE "document_chunks" ADD COLUMN     "organization_id" TEXT;

-- AlterTable
ALTER TABLE "Customer" ADD COLUMN     "organization_id" TEXT;

-- AlterTable
ALTER TABLE "SupportTicket" ADD COLUMN     "organization_id" TEXT;

-- AlterTable
ALTER TABLE "Order" ADD COLUMN     "organization_id" TEXT;

-- AlterTable
ALTER TABLE "Product" ADD COLUMN     "organization_id" TEXT;

-- CreateTable
CREATE TABLE "organizations" (
    "id" TEXT NOT NULL,
    "name" TEXT NOT NULL,
    "slug" TEXT NOT NULL,
    "created_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updated_at" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "organizations_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "memberships" (
    "id" TEXT NOT NULL,
    "user_id" TEXT NOT NULL,
    "organization_id" TEXT NOT NULL,
    "role" "OrgRole" NOT NULL DEFAULT 'SUPPORT_AGENT',
    "created_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "memberships_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE UNIQUE INDEX "organizations_slug_key" ON "organizations"("slug");

-- CreateIndex
CREATE UNIQUE INDEX "memberships_user_id_organization_id_key" ON "memberships"("user_id", "organization_id");

-- AddForeignKey
ALTER TABLE "memberships" ADD CONSTRAINT "memberships_user_id_fkey" FOREIGN KEY ("user_id") REFERENCES "users"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "memberships" ADD CONSTRAINT "memberships_organization_id_fkey" FOREIGN KEY ("organization_id") REFERENCES "organizations"("id") ON DELETE CASCADE ON UPDATE CASCADE;

