/**
 * Signup API Route
 *
 * Creates a new user + their first organization (tenant) + OWNER membership
 * atomically via a SECURITY DEFINER function. The runtime DB role is
 * `app_user`, which cannot write to `users`/`organizations`/`memberships`
 * directly under RLS — see lib/auth/user-store.ts.
 */

import { registerUser } from '@/lib/auth/user-store';
import bcrypt from 'bcryptjs';

/** Postgres unique-violation SQLSTATE, surfaced through Prisma raw queries. */
function isUniqueViolation(error: unknown): boolean {
  if (typeof error !== 'object' || error === null) return false;
  const meta = (error as { meta?: { code?: unknown } }).meta;
  if (meta && typeof meta.code === 'string' && meta.code === '23505') return true;
  const message = error instanceof Error ? error.message : '';
  return message.includes('23505') || message.includes('duplicate key value');
}

export async function POST(req: Request) {
  try {
    const body: unknown = await req.json();
    const { email, password, name } = (body ?? {}) as {
      email?: unknown;
      password?: unknown;
      name?: unknown;
    };

    if (typeof email !== 'string' || typeof password !== 'string') {
      return Response.json(
        { error: 'Email and password required' },
        { status: 400 }
      );
    }

    if (password.length < 8) {
      return Response.json(
        { error: 'Password must be at least 8 characters' },
        { status: 400 }
      );
    }

    const displayName = typeof name === 'string' && name.trim() ? name.trim() : null;

    const passwordHash = await bcrypt.hash(password, 12);

    const user = await registerUser({
      email,
      passwordHash,
      name: displayName,
    });

    return Response.json(
      {
        user: {
          id: user.id,
          email: user.email,
          role: user.role,
          organizationId: user.organizationId,
          orgRole: user.orgRole,
        },
      },
      { status: 201 }
    );
  } catch (error) {
    if (isUniqueViolation(error)) {
      return Response.json({ error: 'Email already taken' }, { status: 409 });
    }
    console.error('Signup error:', error);
    return Response.json(
      { error: 'Internal server error' },
      { status: 500 }
    );
  }
}
