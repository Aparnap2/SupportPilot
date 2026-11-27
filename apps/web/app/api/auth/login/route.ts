/**
 * Login API Route
 *
 * Authenticates a user and issues the application JWT.
 */

import { Pool } from 'pg';
import { signToken } from '@/lib/auth/jwt';
import bcrypt from 'bcryptjs';

let pool: Pool | undefined;

function db(): Pool {
  if (!pool) {
    const connectionString = process.env.DATABASE_URL;
    if (!connectionString) {
      throw new Error('DATABASE_URL is required');
    }
    pool = new Pool({ connectionString });
  }
  return pool;
}

export async function POST(req: Request) {
  try {
    const { email, password } = await req.json();

    if (!email || !password) {
      return Response.json({ error: 'Email and password required' }, { status: 400 });
    }

    const result = await db().query(
      'SELECT id, email, "passwordHash", role FROM users WHERE email = $1',
      [email],
    );

    const user = result.rows[0];
    if (!user) {
      return Response.json({ error: 'Invalid credentials' }, { status: 401 });
    }

    const hashFromDb: string = user.passwordHash;
    let passwordValid = await bcrypt.compare(password, hashFromDb);

    // Normalize legacy $2a hashes to $2b for bcryptjs compatibility.
    if (!passwordValid && hashFromDb.startsWith('$2a$')) {
      passwordValid = await bcrypt.compare(password, '$2b$' + hashFromDb.slice(4));
    }

    if (!passwordValid) {
      return Response.json({ error: 'Invalid credentials' }, { status: 401 });
    }

    const role = user.role ?? 'SUPPORT';
    const token = await signToken({
      userId: user.id,
      email: user.email,
      role,
    });

    const res = Response.json({
      token,
      user: { id: user.id, email: user.email, role },
    });

    const secure = process.env.NODE_ENV === 'production' ? '; Secure' : '';
    res.headers.set(
      'Set-Cookie',
      `token=${token}; HttpOnly; SameSite=Lax; Path=/; Max-Age=${7 * 24 * 3600}${secure}`,
    );

    return res;
  } catch {
    return Response.json({ error: 'Internal server error' }, { status: 500 });
  }
}
