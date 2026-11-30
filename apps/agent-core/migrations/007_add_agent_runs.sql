-- Run 9: Agent run ownership for checkpoint/resume authorization.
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
