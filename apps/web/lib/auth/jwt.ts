/**
 * JWT Authentication Module
 *
 * Custom JWT implementation replacing Supabase Auth.
 * Uses jose for sign/verify operations.
 *
 * Application roles: SHOPPER/MERCHANT/SUPPORT/ADMIN.
 * Support workspace roles (SUPPORT_AGENT/TEAM_LEAD/SUPPORT_OPS) are
 * defined in ./rbac. Canonical auth is consolidated in Run 3.
 */

import { SignJWT, jwtVerify } from 'jose';

function getSecret(): Uint8Array {
  const secret = process.env.JWT_SECRET;
  if (!secret) {
    throw new Error('JWT_SECRET is required — refusing to use an implicit secret');
  }
  return new TextEncoder().encode(secret);
}

/** Application roles */
export type Role = 'SHOPPER' | 'MERCHANT' | 'SUPPORT' | 'ADMIN';

/** Union of all application roles */
export type AppRole = Role;

export interface TokenPayload {
  userId: string;
  email: string;
  role: AppRole;
  /** SupportPilot org identifier for multi-tenant routing */
  orgId?: string;
  /** Salesforce org mapping for cross-org data access */
  sfOrgMapping?: string;
}

/**
 * Sign a JWT token with user payload
 */
export async function signToken(payload: TokenPayload): Promise<string> {
  return new SignJWT(payload as unknown as Record<string, unknown>)
    .setProtectedHeader({ alg: 'HS256' })
    .setIssuedAt()
    .setExpirationTime('7d')
    .sign(getSecret());
}

/**
 * Verify a JWT token and return payload
 */
export async function verifyToken(token: string): Promise<TokenPayload> {
  const { payload } = await jwtVerify(token, getSecret(), {
    algorithms: ['HS256'],
  });
  return payload as unknown as TokenPayload;
}
