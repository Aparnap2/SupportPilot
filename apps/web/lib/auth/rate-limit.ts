/**
 * In-memory login rate limiter (per IP).
 *
 * Limits: 5 attempts per 15-minute window per IP.
 * For multi-instance deployments, replace with Redis-backed limiter.
 */

const WINDOW_MS = 15 * 60 * 1000;
const MAX_ATTEMPTS = 5;

const attempts = new Map<string, { count: number; resetAt: number }>();

export function checkLoginRateLimit(ip: string): boolean {
  const now = Date.now();
  const entry = attempts.get(ip);

  if (!entry || now > entry.resetAt) {
    attempts.set(ip, { count: 1, resetAt: now + WINDOW_MS });
    return true;
  }

  if (entry.count >= MAX_ATTEMPTS) {
    return false;
  }

  entry.count += 1;
  return true;
}

export function resetLoginRateLimit(ip: string): void {
  attempts.delete(ip);
}
