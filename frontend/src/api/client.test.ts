import { describe, expect, it, vi } from 'vitest'
import { ApiError, api, buildUrl, setAuthBridge } from './client'

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

describe('buildUrl', () => {
  it('prefixes /api/v1 and keeps paths that already start with /api/', () => {
    expect(buildUrl('/risks')).toBe('/api/v1/risks')
    expect(buildUrl('risks')).toBe('/api/v1/risks')
    expect(buildUrl('/api/v1/procurement/po/3.pdf')).toBe('/api/v1/procurement/po/3.pdf')
  })

  it("drops '', null and undefined values and joins arrays with commas", () => {
    expect(buildUrl('/proposals', { status: ['PROPOSED', 'APPROVED'], facility_id: 2, q: '', x: null, y: undefined })).toBe(
      '/api/v1/proposals?status=PROPOSED%2CAPPROVED&facility_id=2',
    )
    expect(buildUrl('/risks', { level: '' })).toBe('/api/v1/risks')
  })
})

describe('request errors and empty bodies', () => {
  it('joins the messages of a FastAPI 422 detail list', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(422, { detail: [{ msg: 'a' }, { msg: 'b' }] }))
    const err = await api.get('/risks').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status: 422, detail: 'a; b' })
  })

  it('returns undefined for a 204 response', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(null, { status: 204 }))
    await expect(api.post('/alerts/1/read')).resolves.toBeUndefined()
  })

  it('turns a network failure into ApiError with status 0', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    const err = await api.get('/health').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).status).toBe(0)
  })

  it('signs out on a 401 only when a token was sent', async () => {
    const onUnauthorized = vi.fn()
    setAuthBridge({ getToken: () => 'token', onUnauthorized })
    try {
      vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(401, { detail: 'Not authenticated' }))
      await expect(api.get('/auth/me')).rejects.toMatchObject({ status: 401, detail: 'Not authenticated' })
      expect(onUnauthorized).toHaveBeenCalledTimes(1)
    } finally {
      setAuthBridge({ getToken: () => null, onUnauthorized: () => {} })
    }
  })
})
