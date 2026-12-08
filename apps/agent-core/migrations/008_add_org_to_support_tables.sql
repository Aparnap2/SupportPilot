-- Run 9 remediation: tenant scoping for agent-core support tables.
-- Adds organization_id so retrieval/notification paths can be tenant-filtered.
ALTER TABLE "SupportConversation" ADD COLUMN IF NOT EXISTS "organization_id" TEXT;
ALTER TABLE "CaseReference"       ADD COLUMN IF NOT EXISTS "organization_id" TEXT;
ALTER TABLE "EscalationRequest"   ADD COLUMN IF NOT EXISTS "organization_id" TEXT;
ALTER TABLE "KnowledgeArticle"    ADD COLUMN IF NOT EXISTS "organization_id" TEXT;
ALTER TABLE "agent_notifications" ADD COLUMN IF NOT EXISTS "organization_id" TEXT;

CREATE INDEX IF NOT EXISTS "SupportConversation_org_idx" ON "SupportConversation"("organization_id");
CREATE INDEX IF NOT EXISTS "KnowledgeArticle_org_idx"    ON "KnowledgeArticle"("organization_id");
CREATE INDEX IF NOT EXISTS "EscalationRequest_org_idx"   ON "EscalationRequest"("organization_id");
CREATE INDEX IF NOT EXISTS "agent_notifications_org_idx" ON "agent_notifications"("organization_id");
