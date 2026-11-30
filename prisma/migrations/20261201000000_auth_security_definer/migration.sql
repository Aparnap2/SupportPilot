-- Run 10 (C3): runtime activation of the non-superuser `app_user` role.
--
-- Login and signup are inherently cross-tenant:
--   * login must find a user by email *before* any tenant context exists;
--   * signup must create a user (and their first org) *before* that user
--     belongs to a tenant.
--
-- Granting `app_user` broad access to `users` / `organizations` /
-- `memberships` would defeat the RLS policies, so instead we expose a small
-- set of SECURITY DEFINER functions owned by the migration role (postgres).
-- Each function:
--   * has a fixed signature and returns only the columns the auth flow needs,
--   * pins `search_path` to prevent search_path hijacking,
--   * is executable by `app_user` and nobody else.
--
-- The application's normal request path continues to use transaction-scoped
-- `app.tenant_id` / `app.user_id` GUCs (see lib/db/tenant-context.ts).

-- ---------------------------------------------------------------------------
-- 1. Login: find a user by email (case-insensitive).
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION auth_find_user_by_email(p_email TEXT)
RETURNS TABLE (
    id             TEXT,
    email          TEXT,
    password_hash  TEXT,
    role           TEXT,
    name           TEXT,
    default_org_id TEXT
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    SELECT u.id,
           u.email,
           u."passwordHash",
           u.role::text,
           u.name,
           u.default_org_id
    FROM users u
    WHERE lower(u.email) = lower(p_email)
    LIMIT 1;
$$;

-- ---------------------------------------------------------------------------
-- 2. Login: resolve the user's primary membership (oldest membership wins).
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION auth_find_primary_membership(p_user_id TEXT)
RETURNS TABLE (
    organization_id TEXT,
    role            TEXT
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    SELECT m.organization_id, m.role::text
    FROM memberships m
    WHERE m.user_id = p_user_id
    ORDER BY m.created_at ASC
    LIMIT 1;
$$;

-- ---------------------------------------------------------------------------
-- 3. Signup: atomically create org + user + OWNER membership.
--
-- Doing this in one function keeps signup atomic and cross-tenant-safe: the
-- caller supplies only the id/password hash/name, never an organization id it
-- could use to attach itself to someone else's tenant.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION auth_register_user(
    p_user_id       TEXT,
    p_org_id        TEXT,
    p_membership_id TEXT,
    p_email         TEXT,
    p_password_hash TEXT,
    p_name          TEXT
)
RETURNS TABLE (
    id              TEXT,
    email           TEXT,
    role            TEXT,
    organization_id TEXT,
    org_role        TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_slug TEXT;
BEGIN
    -- Deterministic-ish slug: email local part + short id suffix.
    v_slug := lower(regexp_replace(split_part(p_email, '@', 1), '[^a-zA-Z0-9]+', '-', 'g'))
              || '-' || substr(p_org_id, 1, 8);

    INSERT INTO organizations (id, name, slug, created_at, updated_at)
    VALUES (p_org_id, split_part(p_email, '@', 1) || '''s workspace', v_slug, NOW(), NOW());

    INSERT INTO users (id, email, "passwordHash", role, name, default_org_id, created_at, updated_at)
    VALUES (p_user_id, p_email, p_password_hash, 'SHOPPER'::"Role", p_name, p_org_id, NOW(), NOW());

    INSERT INTO memberships (id, user_id, organization_id, role, created_at)
    VALUES (p_membership_id, p_user_id, p_org_id, 'OWNER'::"OrgRole", NOW());

    RETURN QUERY
        SELECT p_user_id, p_email, 'SHOPPER'::text, p_org_id, 'OWNER'::text;
END;
$$;

-- ---------------------------------------------------------------------------
-- 4. Lock down execution: app_user only, never PUBLIC.
-- ---------------------------------------------------------------------------
REVOKE ALL ON FUNCTION auth_find_user_by_email(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION auth_find_primary_membership(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION auth_register_user(TEXT, TEXT, TEXT, TEXT, TEXT, TEXT) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION auth_find_user_by_email(TEXT) TO app_user;
GRANT EXECUTE ON FUNCTION auth_find_primary_membership(TEXT) TO app_user;
GRANT EXECUTE ON FUNCTION auth_register_user(TEXT, TEXT, TEXT, TEXT, TEXT, TEXT) TO app_user;

COMMENT ON FUNCTION auth_find_user_by_email(TEXT) IS
    'SECURITY DEFINER login lookup. app_user only.';
COMMENT ON FUNCTION auth_find_primary_membership(TEXT) IS
    'SECURITY DEFINER membership lookup. app_user only.';
COMMENT ON FUNCTION auth_register_user(TEXT, TEXT, TEXT, TEXT, TEXT, TEXT) IS
    'SECURITY DEFINER atomic signup (org + user + OWNER membership). app_user only.';
