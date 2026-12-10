import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api } from '@/api/client'
import type { User } from '@/api/types'
import { demoShortLabel, hasPermission, initials, useAuth } from './auth'

const officer: User = {
  id: 2,
  email: 'officer@medrelay.demo',
  name: 'Dr. Kavya Raman',
  title: 'District Medicine Officer',
  role: 'OFFICER',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: ['proposal:approve', 'sim:control'],
}

function mockFetch(handler: (url: string, init?: RequestInit) => { status: number; body: unknown }) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const { status, body } = handler(String(input), init)
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
}

describe('auth store', () => {
  beforeEach(() => useAuth.setState({ token: null, user: null }))
  afterEach(() => vi.restoreAllMocks())

  it('logs in, stores the token and sends it as a Bearer header', async () => {
    const calls: { url: string; init?: RequestInit }[] = []
    mockFetch((url, init) => {
      calls.push({ url, init })
      if (url.endsWith('/auth/login'))
        return { status: 200, body: { access_token: 'tok123', token_type: 'bearer', user: officer } }
      return { status: 200, body: officer }
    })
    const u = await useAuth.getState().login(' officer@medrelay.demo ', 'pw')
    expect(u.name).toBe('Dr. Kavya Raman')
    expect(useAuth.getState().token).toBe('tok123')
    expect(JSON.parse(String(calls[0].init?.body))).toEqual({ email: 'officer@medrelay.demo', password: 'pw' })
    await api.get('/auth/me')
    expect((calls[1].init?.headers as Record<string, string>).Authorization).toBe('Bearer tok123')
  })

  it('switches demo account with the shared demo password', async () => {
    const bodies: unknown[] = []
    mockFetch((url, init) => {
      if (url.endsWith('/auth/demo-accounts'))
        return {
          status: 200,
          body: [
            {
              email: 'officer@medrelay.demo',
              name: 'x',
              role: 'OFFICER',
              title: '',
              description: '',
              facility_name: null,
              password: 'demo-pass',
              available: true,
            },
          ],
        }
      bodies.push(JSON.parse(String(init?.body)))
      return { status: 200, body: { access_token: 't2', token_type: 'bearer', user: officer } }
    })
    await useAuth.getState().switchDemoAccount('officer@medrelay.demo')
    expect(bodies[0]).toEqual({ email: 'officer@medrelay.demo', password: 'demo-pass' })
    expect(useAuth.getState().user?.role).toBe('OFFICER')
  })

  it('logs out on a 401 and throws ApiError(status, detail)', async () => {
    useAuth.setState({ token: 'expired', user: officer })
    mockFetch(() => ({ status: 401, body: { detail: 'Token expired' } }))
    await expect(api.get('/risks')).rejects.toMatchObject({ status: 401, detail: 'Token expired' })
    await expect(api.get('/risks')).rejects.toBeInstanceOf(ApiError)
    expect(useAuth.getState().token).toBeNull()
  })

  it('checks permissions and builds labels', () => {
    expect(hasPermission(officer, 'proposal:approve')).toBe(true)
    expect(hasPermission(officer, 'audit:read')).toBe(false)
    expect(hasPermission(null, 'audit:read')).toBe(false)
    expect(initials('Dr. Kavya Raman')).toBe('KR')
    expect(demoShortLabel({ email: 'pharmacist.b@medrelay.demo', role: 'PHARMACIST', name: 'x' })).toBe('Pharmacist B')
  })
})
