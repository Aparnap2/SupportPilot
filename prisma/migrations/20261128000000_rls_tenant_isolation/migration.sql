-- Run 9: Row-Level Security for tenant isolation (defense-in-depth).
-- Creates a non-superuser application role (app_user) and enables RLS
-- on tenant-owned tables with transaction-scoped tenant context.
--
-- Application must set: SET LOCAL app.tenant_id = '<org_id>' inside each
-- transaction before querying. Use lib/tenant.ts helpers.
--
-- NOTE: The default 'postgres' superuser bypasses RLS. Production
-- DATABASE_URL must use app_user for RLS to be effective.

-- 1. Create application role (idempotent)
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_user') THEN
        -- Password MUST be overridden via secrets management before staging.
        -- Default placeholder is intentionally weak and must not be used in production.
        CREATE ROLE app_user WITH LOGIN PASSWORD 'CHANGE_ME_BEFORE_STAGING' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
END
$$;

-- 2. Grant schema/table access
GRANT USAGE ON SCHEMA public TO app_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_user;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO app_user;

-- 3. Enable RLS + FORCE on tenant-owned tables
DO $$
DECLARE
    t text;
BEGIN
    FOR t IN SELECT unnest(ARRAY[
        'users','organizations','memberships','carts','Customer','SupportTicket',
        'Order','Product','documents','document_chunks'
    ]) LOOP
        IF EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name=t) THEN
            EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
            EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        END IF;
    END LOOP;
END
$$;

-- 4. Policies: tenant isolation via current_setting('app.tenant_id', true)
-- For tables with organization_id column. Users table is special: a user can
-- read their own row plus rows in their org (handled by service layer; RLS
-- here restricts to own row for safety).
DO $$
DECLARE
    t text;
BEGIN
    FOR t IN SELECT unnest(ARRAY[
        'carts','Customer','SupportTicket','Order','Product','documents','document_chunks'
    ]) LOOP
        IF EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_schema='public' AND table_name=t AND column_name='organization_id'
        ) THEN
            EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
            EXECUTE format(
                'CREATE POLICY tenant_isolation ON %I '
                'USING (organization_id = current_setting(''app.tenant_id'', true)) '
                'WITH CHECK (organization_id = current_setting(''app.tenant_id'', true))',
                t
            );
        END IF;
    END LOOP;
END
$$;

-- organizations/memberships: restrict to own memberships
DROP POLICY IF EXISTS org_membership_read ON memberships;
CREATE POLICY org_membership_read ON memberships
    FOR SELECT USING (
        user_id = current_setting('app.user_id', true)
        OR organization_id = current_setting('app.tenant_id', true)
    );

DROP POLICY IF EXISTS org_self_read ON organizations;
CREATE POLICY org_self_read ON organizations
    FOR SELECT USING (
        id = current_setting('app.tenant_id', true)
    );

-- users: a user can read their own row
DROP POLICY IF EXISTS user_self_read ON users;
CREATE POLICY user_self_read ON users
    FOR SELECT USING (id = current_setting('app.user_id', true));

-- 5. Document tenant context usage
COMMENT ON SCHEMA public IS 'app.tenant_id / app.user_id are transaction-scoped (SET LOCAL) and consumed by RLS policies.';
