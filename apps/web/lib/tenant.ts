/**
 * Tenant (organization) context helpers.
 *
 * Tenant identity MUST come from the verified server-side session, never
 * from client-controlled request bodies. Middleware forwards the org id as
 * the `x-org-id` header (derived from the NextAuth JWT).
 */

export function getOrgIdFromHeaders(headers: Headers): string | null {
  return headers.get('x-org-id');
}

export function requireOrgId(headers: Headers): string {
  const orgId = headers.get('x-org-id');
  if (!orgId) {
    throw new Error('Missing organization context (x-org-id)');
  }
  return orgId;
}
