/**
 * Demo seed for the critical browser journey.
 *
 * Creates two tenants (org-A / org-B — the same ids the in-process mock
 * support adapter tags its cases/articles with) and the users the Playwright
 * journey logs in as. Idempotent: safe to re-run.
 *
 * Run as the database superuser (RLS is bypassed for seeding only):
 *   MIGRATION_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/smart_commerce \
 *     node scripts/seed-demo.mjs
 *
 * The app itself always connects as app_user (see README).
 */
import bcrypt from 'bcryptjs';
import { PrismaClient } from '@prisma/client';

const url = process.env.MIGRATION_DATABASE_URL || process.env.DATABASE_URL;
if (!url) {
  console.error('MIGRATION_DATABASE_URL (superuser DSN) or DATABASE_URL is required');
  process.exit(1);
}

const prisma = new PrismaClient({
  datasources: { db: { url } },
});

export const DEMO_PASSWORD = 'DemoPass123!';

const ORGS = [
  { id: 'org-A', slug: 'demo-tenant-a', name: 'Demo Tenant A' },
  { id: 'org-B', slug: 'demo-tenant-b', name: 'Demo Tenant B' },
];

/** [id, email, name, appRole, orgId, orgRole] */
const USERS = [
  ['user-agent-a', 'agent@demo.local', 'Demo Agent A', 'SUPPORT', 'org-A', 'SUPPORT_AGENT'],
  ['user-lead-a', 'lead@demo.local', 'Demo Lead A', 'SUPPORT', 'org-A', 'SUPPORT_MANAGER'],
  ['user-admin-a', 'admin@demo.local', 'Demo Admin A', 'ADMIN', 'org-A', 'ADMIN'],
  ['user-revoked-a', 'revoked@demo.local', 'Revocable Lead A', 'SUPPORT', 'org-A', 'SUPPORT_MANAGER'],
  ['user-agent-b', 'agent-b@demo.local', 'Demo Agent B', 'SUPPORT', 'org-B', 'SUPPORT_AGENT'],
  ['user-lead-b', 'lead-b@demo.local', 'Demo Lead B', 'SUPPORT', 'org-B', 'SUPPORT_MANAGER'],
];

async function main() {
  const passwordHash = await bcrypt.hash(DEMO_PASSWORD, 12);

  for (const org of ORGS) {
    await prisma.organization.upsert({
      where: { id: org.id },
      update: { slug: org.slug, name: org.name },
      create: org,
    });
  }

  for (const [id, email, name, role, organizationId, orgRole] of USERS) {
    await prisma.user.upsert({
      where: { id },
      update: { email, name, role, passwordHash, defaultOrgId: organizationId },
      create: { id, email, name, role, passwordHash, defaultOrgId: organizationId },
    });
    await prisma.membership.upsert({
      where: { userId_organizationId: { userId: id, organizationId } },
      update: { role: orgRole },
      create: { id: `membership-${id}`, userId: id, organizationId, role: orgRole },
    });
  }

  console.log('Demo seed complete:');
  for (const [id, email, , , organizationId, orgRole] of USERS) {
    console.log(`  ${email} / ${DEMO_PASSWORD}  (${id}, ${organizationId}, ${orgRole})`);
  }
}

main()
  .then(() => prisma.$disconnect())
  .catch(async (error) => {
    console.error('Seed failed:', error);
    await prisma.$disconnect();
    process.exit(1);
  });
