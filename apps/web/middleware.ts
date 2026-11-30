/**
 * Security Middleware — Route Protection & Header Injection
 *
 * Enforces:
 *  1. Authentication — redirects to /auth/login if no valid JWT cookie
 *  2. Role-based access — route rules per ROUTE_RULES in lib/auth/rbac
 *  3. SupportPilot role-based access — check via checkSupportRouteAccess
 *  4. Header injection — x-role, x-user-id, x-org-id, x-sf-org
 *     for API routes to validate (forwarding is hardened in Run 3)
 *
 * SupportPilot route rules:
 *  /support    → SUPPORT_AGENT, TEAM_LEAD, SUPPORT_OPS, ADMIN
 *  /team-lead  → TEAM_LEAD, ADMIN
 *  /support-ops→ SUPPORT_OPS, ADMIN
 *  /admin      → ADMIN
 *  /auth/*     → public (no auth required)
 *  /           → redirects to /support (auth'd) or /auth/login (not auth'd)
 */

import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';
import { getToken } from 'next-auth/jwt';
import { checkRouteAccess, checkSupportRouteAccess, SUPPORT_ROUTES } from '@/lib/auth/rbac';
import type { AppRole } from '@/lib/auth/jwt';

/**
 * Public paths that bypass all checks.
 * These must NOT appear in the `config.matcher` to avoid running
 * middleware at all, but we list them here as a safety net.
 */
const PUBLIC_PATH_PREFIXES = [
  '/auth/login',
  '/auth/signup',
  '/auth/forgot-password',
  '/api/auth',
  '/_next',
  '/favicon.ico',
];

/**
 * Extract and verify the JWT token from the request cookie.
 * Returns { role, userId, orgId, sfOrgMapping } or null if invalid/missing.
 */
async function parseSession(
  req: NextRequest,
): Promise<{ role: AppRole; userId: string; organizationId?: string; orgRole?: string; sfOrgMapping?: string } | null> {
  try {
    const token = await getToken({
      req,
      secret: process.env.AUTH_SECRET || process.env.NEXTAUTH_SECRET,
    });
    if (!token) return null;
    return {
      role: (token.role as AppRole) ?? 'SUPPORT',
      userId: (token.id as string) ?? (token.sub as string),
      organizationId: token.organizationId as string | undefined,
      orgRole: token.orgRole as string | undefined,
      sfOrgMapping: token.sfOrgMapping as string | undefined,
    };
  } catch {
    return null;
  }
}

export async function middleware(req: NextRequest) {
  const path = req.nextUrl.pathname;

  // ── Safety net for public paths (even though matcher excludes them) ─
  // This handles edge cases where Next.js processes the middleware anyway
  if (PUBLIC_PATH_PREFIXES.some(p => path.startsWith(p))) {
    return NextResponse.next();
  }

  // ── Parse session ──────────────────────────────────────────────────
  const session = await parseSession(req);

  // ── Check route access ─────────────────────────────────────────────
  const { allowed, redirectTo } = checkRouteAccess(path, session?.role ?? null);

  if (!allowed) {
    // Log access denial for observability
    console.log(
      `[Auth] Blocked ${path} for ${session?.userId ?? 'anonymous'} (role: ${session?.role ?? 'none'}) → ${redirectTo}`,
    );
    return NextResponse.redirect(new URL(redirectTo, req.url));
  }

  // ── Inherited redirect (root / → /chat for authenticated users) ────
  if (redirectTo && path === '/') {
    return NextResponse.redirect(new URL(redirectTo, req.url));
  }

  // ── Support route check ────────────────────────────────────────────
  const supportRouteMatch = Object.keys(SUPPORT_ROUTES).some(route =>
    path === route || path.startsWith(route + '/'),
  );

  if (supportRouteMatch) {
    const hasAccess = checkSupportRouteAccess(session?.role ?? '', path);
    if (!hasAccess) {
      console.log(
        `[Auth] Support route blocked ${path} for ${session?.userId ?? 'anonymous'} (role: ${session?.role ?? 'none'})`,
      );
      return NextResponse.redirect(new URL('/chat', req.url));
    }
  }

  // ── Forward identity as REQUEST headers (authoritative) ─────────────
  // Overwrite any client-supplied identity headers with values derived
  // from the verified JWT. Route handlers must read these request headers.
  const requestHeaders = new Headers(req.headers)
  // Strip inbound identity headers first
  for (const h of ['x-user-id', 'x-role', 'x-org-id', 'x-org-role', 'x-sf-org', 'x-test-mode']) {
    requestHeaders.delete(h)
  }
  if (session) {
    requestHeaders.set('x-user-id', session.userId)
    requestHeaders.set('x-role', session.role)
    if (session.organizationId) requestHeaders.set('x-org-id', session.organizationId)
    if (session.orgRole) requestHeaders.set('x-org-role', session.orgRole)
    if (session.sfOrgMapping) requestHeaders.set('x-sf-org', session.sfOrgMapping)
  }

  // Identity travels ONLY on the internal request headers. Do not mirror it
  // onto the response (avoids leaking role/identity to the browser).
  return NextResponse.next({ request: { headers: requestHeaders } })
}

/**
 * Middleware matcher — only trigger on these paths for performance.
 *
 * Critical: Public paths (/auth/*, /api/auth/*, /_next/*) are excluded
 * so the middleware never runs on them, avoiding unnecessary JWT parsing.
 */
export const config = {
  matcher: [
    '/',
    '/chat/:path*',
    '/admin/:path*',
    '/api/agent/:path*',
    '/support/:path*',
    '/team-lead/:path*',
    '/support-ops/:path*',
  ],
};
