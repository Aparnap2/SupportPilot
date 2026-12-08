-- Agent run ownership for checkpoint/resume authorization + audit scoping.
-- Mirrors apps/agent-core/migrations/007_add_agent_runs.sql so the Prisma
-- migration path (`prisma migrate deploy`) creates the table the agent-core
-- runtime reads. RLS: a run is visible to its owning user/org only.

CREATE TABLE IF NOT EXISTS "agent_runs" (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id TEXT NOT NULL UNIQUE,
    user_id TEXT NOT NULL,
    organization_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_resumed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS "agent_runs_user_id_idx" ON "agent_runs"("user_id");
CREATE INDEX IF NOT EXISTS "agent_runs_org_id_idx" ON "agent_runs"("organization_id");

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE "agent_runs" TO app_user;

ALTER TABLE "agent_runs" ENABLE ROW LEVEL SECURITY;

CREATE POLICY agent_runs_select_own ON "agent_runs"
    FOR SELECT TO app_user
    USING (
        (current_setting('app.user_id', true) = user_id)
        OR (organization_id IS NOT NULL
            AND current_setting('app.tenant_id', true) = organization_id)
    );

CREATE POLICY agent_runs_insert_own ON "agent_runs"
    FOR INSERT TO app_user
    WITH CHECK (user_id = current_setting('app.user_id', true));

CREATE POLICY agent_runs_update_own ON "agent_runs"
    FOR UPDATE TO app_user
    USING (user_id = current_setting('app.user_id', true))
    WITH CHECK (user_id = current_setting('app.user_id', true));
