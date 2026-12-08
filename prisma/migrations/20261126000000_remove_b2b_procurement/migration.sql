-- Remove the mistaken B2B procurement pivot (Run 2).
-- Preserves migration history: the original procurement migration is retained,
-- this migration removes its tables, enums and user/order columns.
--
-- All drops use IF EXISTS so the migration is safe to apply on databases where
-- the procurement schema was only partially created (the original add
-- migration added `users.departmentId` without the FK constraint that an
-- earlier hand-written draft assumed).

-- DropForeignKey
ALTER TABLE "users" DROP CONSTRAINT IF EXISTS "users_departmentId_fkey";

-- DropForeignKey
ALTER TABLE "Order" DROP CONSTRAINT IF EXISTS "Order_prId_fkey";

-- DropForeignKey
ALTER TABLE "Order" DROP CONSTRAINT IF EXISTS "Order_approvedById_fkey";

-- DropForeignKey
ALTER TABLE "PurchaseRequest" DROP CONSTRAINT IF EXISTS "PurchaseRequest_requestorId_fkey";

-- DropForeignKey
ALTER TABLE "PurchaseRequest" DROP CONSTRAINT IF EXISTS "PurchaseRequest_departmentId_fkey";

-- DropForeignKey
ALTER TABLE "PRLineItem" DROP CONSTRAINT IF EXISTS "PRLineItem_prId_fkey";

-- DropForeignKey
ALTER TABLE "PRLineItem" DROP CONSTRAINT IF EXISTS "PRLineItem_catalogItemId_fkey";

-- DropForeignKey
ALTER TABLE "PRApproval" DROP CONSTRAINT IF EXISTS "PRApproval_prId_fkey";

-- DropForeignKey
ALTER TABLE "PRAuditEntry" DROP CONSTRAINT IF EXISTS "PRAuditEntry_prId_fkey";

-- DropIndex
DROP INDEX IF EXISTS "Order_prId_key";

-- AlterTable
ALTER TABLE "users"
    DROP COLUMN IF EXISTS "department",
    DROP COLUMN IF EXISTS "departmentId",
    DROP COLUMN IF EXISTS "employeeRole";

-- AlterTable
ALTER TABLE "Order"
    DROP COLUMN IF EXISTS "approvedById",
    DROP COLUMN IF EXISTS "prId";

-- DropTable
DROP TABLE IF EXISTS "Department";

-- DropTable
DROP TABLE IF EXISTS "PurchaseRequest";

-- DropTable
DROP TABLE IF EXISTS "PRLineItem";

-- DropTable
DROP TABLE IF EXISTS "CatalogItem";

-- DropTable
DROP TABLE IF EXISTS "PRApproval";

-- DropTable
DROP TABLE IF EXISTS "PRAuditEntry";

-- DropEnum
DROP TYPE IF EXISTS "EmployeeRole";

-- DropEnum
DROP TYPE IF EXISTS "PRStatus";

-- DropEnum
DROP TYPE IF EXISTS "PRUrgency";

-- DropEnum
DROP TYPE IF EXISTS "ApprovalStatus";

-- DropEnum
DROP TYPE IF EXISTS "CatalogCategory";
