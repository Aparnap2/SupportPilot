/**
 * Short-lived HS256 JWT minted by the web proxy for agent-core.
 *
 * NextAuth session tokens are encrypted JWEs that Python cannot easily
 * verify, so the proxy mints a separate, short-lived, HS256-signed token
 * using a shared secret (AGENT_CORE_SECRET, falling back to AUTH_SECRET).
 * agent-core verifies this token with the same secret.
 */

import { SignJWT } from 'jose';

function getSecret(): Uint8Array {
  const secret =
    process.env.AGENT_CORE_SECRET ||
    process.env.AUTH_SECRET ||
    process.env.NEXTAUTH_SECRET;
  if (!secret) {
    throw new Error('AGENT_CORE_SECRET (or AUTH_SECRET) is required');
  }
  return new TextEncoder().encode(secret);
}

export interface AgentTokenPayload {
  userId: string;
  role: string;
  organizationId?: string;
  orgRole?: string;
}

export async function signAgentToken(payload: AgentTokenPayload): Promise<string> {
  return new SignJWT(payload as unknown as Record<string, unknown>)
    .setProtectedHeader({ alg: 'HS256' })
    .setIssuer('supportpilot-web')
    .setAudience('supportpilot-agent-core')
    .setIssuedAt()
    .setExpirationTime('10m')
    .sign(getSecret());
}
