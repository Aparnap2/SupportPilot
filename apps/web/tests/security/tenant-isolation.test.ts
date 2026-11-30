import { describe, it, expect } from 'vitest'
import { getOrgIdFromHeaders, requireOrgId } from '@/lib/tenant'

describe('Tenant isolation helpers', () => {
  it('reads x-org-id from headers', () => {
    const h = new Headers({ 'x-org-id': 'org-123' })
    expect(getOrgIdFromHeaders(h)).toBe('org-123')
  })

  it('returns null when missing', () => {
    expect(getOrgIdFromHeaders(new Headers())).toBeNull()
  })

  it('requireOrgId throws when missing', () => {
    expect(() => requireOrgId(new Headers())).toThrow()
  })

  it('requireOrgId returns the org id when present', () => {
    const h = new Headers({ 'x-org-id': 'org-xyz' })
    expect(requireOrgId(h)).toBe('org-xyz')
  })
})
