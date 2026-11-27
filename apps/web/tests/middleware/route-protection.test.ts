/**
 * Route Protection Tests
 *
 * Tests for middleware route access control logic.
 * The core logic lives in lib/auth/rbac.ts (checkRouteAccess)
 * which is a pure function — no I/O, no Next.js dependencies.
 *
 * These tests cover:
 * - Unauthenticated access
 * - Authenticated access (any role)
 * - Role-specific route restrictions
 * - Root path redirects
 * - Public path access
 * - SupportPilot workspace routes (checkSupportRouteAccess)
 */

import { describe, it, expect } from 'vitest';
import {
  checkRouteAccess,
  checkSupportRouteAccess,
  type RouteAccessResult,
} from '@/lib/auth/rbac';
import type { AppRole } from '@/lib/auth/jwt';

// ── Helpers ─────────────────────────────────────────────────────────────────

function assertAllowed(result: RouteAccessResult, redirectTo: string = ''): void {
  expect(result.allowed).toBe(true);
  expect(result.redirectTo).toBe(redirectTo);
}

function assertBlocked(result: RouteAccessResult, redirectTo: string): void {
  expect(result.allowed).toBe(false);
  expect(result.redirectTo).toBe(redirectTo);
}

/** Every application role. */
const ALL_ROLES: AppRole[] = ['SHOPPER', 'MERCHANT', 'SUPPORT', 'ADMIN'];

// ── Tests ───────────────────────────────────────────────────────────────────

describe('Route Protection — Unauthenticated', () => {
  it('redirects unauthenticated users to /auth/login', () => {
    assertBlocked(checkRouteAccess('/chat', null), '/auth/login');
  });

  it('redirects unauthenticated root to /auth/login', () => {
    assertBlocked(checkRouteAccess('/', null), '/auth/login');
  });

  it('blocks unauthenticated from /admin', () => {
    assertBlocked(checkRouteAccess('/admin', null), '/auth/login');
  });

  it('blocks unauthenticated from /support', () => {
    assertBlocked(checkRouteAccess('/support', null), '/auth/login');
  });
});

describe('Route Protection — Public paths', () => {
  it('allows unauthenticated access to /auth/login', () => {
    assertAllowed(checkRouteAccess('/auth/login', null));
  });

  it('allows unauthenticated access to /auth/signup', () => {
    assertAllowed(checkRouteAccess('/auth/signup', null));
  });

  it('allows unauthenticated access to /auth/forgot-password', () => {
    assertAllowed(checkRouteAccess('/auth/forgot-password', null));
  });

  it('allows access to /api/auth routes', () => {
    assertAllowed(checkRouteAccess('/api/auth/login', null));
  });

  it('allows access to /_next static assets', () => {
    assertAllowed(checkRouteAccess('/_next/static/chunk.js', null));
  });
});

describe('Route Protection — Authenticated (any role)', () => {
  for (const role of ALL_ROLES) {
    it(`allows ${role} to access /chat`, () => {
      assertAllowed(checkRouteAccess('/chat', role));
    });

    it(`allows ${role} to access /api/agent`, () => {
      assertAllowed(checkRouteAccess('/api/agent', role));
    });

    it(`redirects ${role} from root to /chat`, () => {
      assertAllowed(checkRouteAccess('/', role), '/chat');
    });
  }
});

describe('Route Protection — /admin access', () => {
  for (const role of ALL_ROLES.filter(r => r !== 'ADMIN')) {
    it(`blocks ${role} from accessing /admin`, () => {
      assertBlocked(checkRouteAccess('/admin', role), '/chat');
    });
  }

  it('allows ADMIN to access /admin', () => {
    assertAllowed(checkRouteAccess('/admin', 'ADMIN'));
  });

  it('protects /admin sub-routes', () => {
    assertBlocked(checkRouteAccess('/admin/users', 'SUPPORT'), '/chat');
    assertAllowed(checkRouteAccess('/admin/users', 'ADMIN'));
  });
});

describe('Route Protection — procurement routes are gone', () => {
  it.each(['/manager', '/finance'])(
    'does not define a role rule for %s',
    (path) => {
      // Procurement surfaces were removed; they must not be guarded by a
      // stale rule that implies the page still exists.
      expect(checkSupportRouteAccess('ADMIN', path)).toBe(false);
    },
  );
});

describe('Support routes — checkSupportRouteAccess', () => {
  it('allows every support role into /support', () => {
    for (const role of ['SUPPORT_AGENT', 'TEAM_LEAD', 'SUPPORT_OPS', 'ADMIN']) {
      expect(checkSupportRouteAccess(role, '/support')).toBe(true);
    }
  });

  it('restricts /team-lead to TEAM_LEAD and ADMIN', () => {
    expect(checkSupportRouteAccess('TEAM_LEAD', '/team-lead')).toBe(true);
    expect(checkSupportRouteAccess('ADMIN', '/team-lead')).toBe(true);
    expect(checkSupportRouteAccess('SUPPORT_AGENT', '/team-lead')).toBe(false);
    expect(checkSupportRouteAccess('SUPPORT_OPS', '/team-lead')).toBe(false);
  });

  it('restricts /support-ops to SUPPORT_OPS and ADMIN', () => {
    expect(checkSupportRouteAccess('SUPPORT_OPS', '/support-ops')).toBe(true);
    expect(checkSupportRouteAccess('ADMIN', '/support-ops')).toBe(true);
    expect(checkSupportRouteAccess('SUPPORT_AGENT', '/support-ops')).toBe(false);
    expect(checkSupportRouteAccess('TEAM_LEAD', '/support-ops')).toBe(false);
  });

  it('protects sub-routes of support workspaces', () => {
    expect(checkSupportRouteAccess('TEAM_LEAD', '/team-lead/queue/42')).toBe(true);
    expect(checkSupportRouteAccess('SUPPORT_AGENT', '/team-lead/queue/42')).toBe(false);
  });

  it('denies unknown roles on support routes', () => {
    expect(checkSupportRouteAccess('SHOPPER', '/support')).toBe(false);
    expect(checkSupportRouteAccess('', '/support')).toBe(false);
  });
});
