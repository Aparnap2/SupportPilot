/**
 * Auth user store — the ONLY place the application touches `users`,
 * `organizations` and `memberships` outside a tenant transaction.
 *
 * Those three tables are protected by RLS (see
 * prisma/migrations/20261128000000_rls_tenant_isolation). The runtime role
 * (`app_user`) cannot read them before tenant context exists, which is exactly
 * the situation during login and signup. Rather than weaken RLS, the database
 * exposes narrow SECURITY DEFINER functions (migration
 * 20261201000000_auth_security_definer) that this module calls.
 *
 * Every call here is parameterized — no string interpolation.
 */

import { randomUUID } from 'node:crypto';
import type { PrismaClient } from '@prisma/client';
import { prisma as defaultClient } from '@/lib/prisma/client';

export interface LoginUser {
  id: string;
  email: string;
  passwordHash: string;
  role: string;
  name: string | null;
  defaultOrgId: string | null;
}

export interface PrimaryMembership {
  organizationId: string;
  role: string;
}

export interface RegisteredUser {
  id: string;
  email: string;
  role: string;
  organizationId: string;
  orgRole: string;
}

interface UserRow {
  id: string;
  email: string;
  password_hash: string;
  role: string;
  name: string | null;
  default_org_id: string | null;
}

interface MembershipRow {
  organization_id: string;
  role: string;
}

/**
 * Look up a user by email for the Credentials provider.
 * Returns null when no user exists — callers must respond generically.
 *
 * `client` is injectable so tests can run the exact query as `app_user`.
 */
export async function findUserForLogin(
  email: string,
  client: PrismaClient = defaultClient,
): Promise<LoginUser | null> {
  const rows = await client.$queryRaw<UserRow[]>`
    SELECT id, email, password_hash, role, name, default_org_id
    FROM auth_find_user_by_email(${email})
  `;
  const row = rows[0];
  if (!row) return null;
  return {
    id: row.id,
    email: row.email,
    passwordHash: row.password_hash,
    role: row.role,
    name: row.name,
    defaultOrgId: row.default_org_id,
  };
}

/** Return the user's oldest membership, or null if they belong to no org. */
export async function findPrimaryMembership(
  userId: string,
  client: PrismaClient = defaultClient,
): Promise<PrimaryMembership | null> {
  const rows = await client.$queryRaw<MembershipRow[]>`
    SELECT organization_id, role
    FROM auth_find_primary_membership(${userId})
  `;
  const row = rows[0];
  if (!row) return null;
  return { organizationId: row.organization_id, role: row.role };
}

/**
 * Atomically create a new tenant (organization), user, and OWNER membership.
 *
 * Throws on duplicate email (Postgres unique violation) — callers translate
 * that into a 409 without revealing whether the address was already in use
 * beyond what the signup endpoint already exposes.
 */
export async function registerUser(params: {
  email: string;
  passwordHash: string;
  name: string | null;
  client?: PrismaClient;
}): Promise<RegisteredUser> {
  const client = params.client ?? defaultClient;
  const userId = randomUUID();
  const orgId = randomUUID();
  const membershipId = randomUUID();

  const rows = await client.$queryRaw<
    Array<{
      id: string;
      email: string;
      role: string;
      organization_id: string;
      org_role: string;
    }>
  >`
    SELECT id, email, role, organization_id, org_role
    FROM auth_register_user(
      ${userId}, ${orgId}, ${membershipId},
      ${params.email}, ${params.passwordHash}, ${params.name}
    )
  `;

  const row = rows[0];
  return {
    id: row.id,
    email: row.email,
    role: row.role,
    organizationId: row.organization_id,
    orgRole: row.org_role,
  };
}
