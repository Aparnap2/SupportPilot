-- Remove the mistaken B2B procurement pivot (Run 2).
-- Preserves migration history: the original procurement migration is retained,
-- this migration removes its tables, enums and user/order columns.

-- DropForeignKey
ALTER TABLE "users" DROP CONSTRAINT "users_departmentId_fkey";

-- DropForeignKey
ALTER TABLE "Order" DROP CONSTRAINT "Order_prId_fkey";

-- DropForeignKey
ALTER TABLE "Order" DROP CONSTRAINT "Order_approvedById_fkey";

-- DropForeignKey
ALTER TABLE "PurchaseRequest" DROP CONSTRAINT "PurchaseRequest_requestorId_fkey";

-- DropForeignKey
ALTER TABLE "PurchaseRequest" DROP CONSTRAINT "PurchaseRequest_departmentId_fkey";

-- DropForeignKey
ALTER TABLE "PRLineItem" DROP CONSTRAINT "PRLineItem_prId_fkey";

-- DropForeignKey
ALTER TABLE "PRLineItem" DROP CONSTRAINT "PRLineItem_catalogItemId_fkey";

-- DropForeignKey
ALTER TABLE "PRApproval" DROP CONSTRAINT "PRApproval_prId_fkey";

-- DropForeignKey
ALTER TABLE "PRAuditEntry" DROP CONSTRAINT "PRAuditEntry_prId_fkey";

-- DropIndex
DROP INDEX "Order_prId_key";

-- AlterTable
ALTER TABLE "users" DROP COLUMN "department",
DROP COLUMN "departmentId",
DROP COLUMN "employeeRole";

-- AlterTable
ALTER TABLE "Order" DROP COLUMN "approvedById",
DROP COLUMN "prId";

-- DropTable
DROP TABLE "Department";

-- DropTable
DROP TABLE "PurchaseRequest";

-- DropTable
DROP TABLE "PRLineItem";

-- DropTable
DROP TABLE "CatalogItem";

-- DropTable
DROP TABLE "PRApproval";

-- DropTable
DROP TABLE "PRAuditEntry";

-- DropEnum
DROP TYPE "EmployeeRole";

-- DropEnum
DROP TYPE "PRStatus";

-- DropEnum
DROP TYPE "PRUrgency";

-- DropEnum
DROP TYPE "ApprovalStatus";

-- DropEnum
DROP TYPE "CatalogCategory";

