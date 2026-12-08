/**
 * Auth.js (NextAuth) configuration — Credentials provider (email/password).
 *
 * Strategy: JWT sessions (required by Credentials provider).
 * Passwords: bcrypt (cost 12). Argon2id preferred; swap in when available.
 *
 * Security notes:
 *  - Generic error messages (no user enumeration).
 *  - Login rate-limited per IP (in-memory; use Redis for multi-instance).
 *  - AUTH_SECRET / NEXTAUTH_SECRET from env (never hardcoded).
 *  - Session claims kept minimal (id, email, role).
 */

import type { NextAuthOptions } from 'next-auth';
import CredentialsProvider from 'next-auth/providers/credentials';
import { z } from 'zod';
import bcrypt from 'bcryptjs';
import { findUserForLogin, findPrimaryMembership } from '@/lib/auth/user-store';
import { checkLoginRateLimit } from '@/lib/auth/rate-limit';
import { supportRoleFor } from '@/lib/auth/rbac';

const credentialsSchema = z.object({
  email: z.string().email(),
  password: z.string().min(8).max(128),
});

export const authOptions: NextAuthOptions = {
  secret: process.env.AUTH_SECRET || process.env.NEXTAUTH_SECRET,
  session: {
    strategy: 'jwt',
    maxAge: 7 * 24 * 60 * 60, // 7 days
  },
  pages: {
    signIn: '/auth/login',
  },
  providers: [
    CredentialsProvider({
      name: 'Credentials',
      credentials: {
        email: { label: 'Email', type: 'email' },
        password: { label: 'Password', type: 'password' },
      },
      async authorize(credentials, req) {
        // Rate limit by IP
        const ip =
          (req?.headers?.['x-forwarded-for'] as string | undefined)?.split(',')[0]?.trim() ||
          (req?.headers?.['x-real-ip'] as string | undefined) ||
          'unknown';

        if (!checkLoginRateLimit(ip)) {
          return null;
        }

        const parsed = credentialsSchema.safeParse(credentials);
        if (!parsed.success) {
          return null;
        }

        const { email, password } = parsed.data;

        // `users` is under RLS; login runs before tenant context exists, so it
        // goes through the SECURITY DEFINER lookup in user-store.ts.
        const user = await findUserForLogin(email);
        if (!user || !user.passwordHash) {
          return null;
        }

        const valid = await bcrypt.compare(password, user.passwordHash);
        if (!valid) {
          return null;
        }

        const membership = await findPrimaryMembership(user.id);
        const organizationId =
          membership?.organizationId ?? user.defaultOrgId ?? undefined;
        const orgRole = membership?.role ?? undefined;
        return {
          id: user.id,
          email: user.email,
          name: user.name ?? undefined,
          role: user.role,
          organizationId,
          orgRole,
          // Canonical support-workspace role (SUPPORT_AGENT/TEAM_LEAD/…).
          // Derived from the authoritative membership role at login time.
          supportRole: supportRoleFor(orgRole, user.role),
        };
      },
    }),
  ],
  callbacks: {
    async jwt({ token, user }) {
      if (user) {
        token.id = user.id;
        token.role = (user as { role?: string }).role ?? 'SUPPORT';
        token.organizationId = (user as { organizationId?: string }).organizationId;
        token.orgRole = (user as { orgRole?: string }).orgRole;
        token.supportRole =
          (user as { supportRole?: string }).supportRole ??
          supportRoleFor(
            (user as { orgRole?: string }).orgRole,
            (user as { role?: string }).role,
          );
      }
      return token;
    },
    async session({ session, token }) {
      if (session.user) {
        session.user.id = token.id as string;
        (session.user as { role?: string }).role = token.role as string;
        (session.user as { organizationId?: string }).organizationId = token.organizationId as string | undefined;
        (session.user as { orgRole?: string }).orgRole = token.orgRole as string | undefined;
        (session.user as { supportRole?: string }).supportRole = token.supportRole as string | undefined;
      }
      return session;
    },
  },
};
