// API hooks: impact passes replications explicitly (number arg = fast first view, replications=1), uploads go
// as multipart, what-if waits for ids, and applying an upload invalidates every query.
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import { useApplyUpload, useImpact, useRunImpact, useUploadFile, useWhatIfRisk } from './hooks'

function wrapper(client = makeQueryClient()) {
  return ({ children }: { children: ReactNode }) => <Providers client={client}>{children}</Providers>
}

const ok = (body: unknown) => async () => new Response(JSON.stringify(body), { status: 200 })

describe('impact, what-if and upload hooks', () => {
  afterEach(() => vi.restoreAllMocks())

  it('useRunImpact: mutate(90) asks for 1 replication; params pass through', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(ok({ days: 90, seed: 1, label: 'x', policies: [] }))
    const { result } = renderHook(() => useRunImpact(), { wrapper: wrapper() })
    await act(() => result.current.mutateAsync(90))
    expect(String(fetchMock.mock.calls[0][0])).toBe('/api/v1/sim/impact?days=90&replications=1')
    await act(() => result.current.mutateAsync({ days: 30, replications: 20, sensitivity: true }))
    expect(String(fetchMock.mock.calls[1][0])).toBe('/api/v1/sim/impact?days=30&replications=20&sensitivity=true')
  })

  it('useImpact is a POST query keyed by replications', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(ok({ days: 90, seed: 1, label: 'x', policies: [] }))
    const { result } = renderHook(() => useImpact({ days: 90, replications: 20 }), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    const [url, init] = fetchMock.mock.calls[0]
    expect(String(url)).toBe('/api/v1/sim/impact?days=90&replications=20')
    expect((init as RequestInit).method).toBe('POST')
  })

  it('useWhatIfRisk stays idle until both ids are known', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(ok({}))
    const { rerender } = renderHook(
      (p: { f?: number }) => useWhatIfRisk(p.f ? { facility_id: p.f, medicine_id: 3, demand_mult: 1.2 } : undefined),
      {
        wrapper: wrapper(),
        initialProps: {},
      },
    )
    expect(fetchMock).not.toHaveBeenCalled()
    rerender({ f: 2 })
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(String(fetchMock.mock.calls[0][0])).toBe('/api/v1/whatif/risk?facility_id=2&medicine_id=3&demand_mult=1.2')
  })

  it('useUploadFile posts multipart without a JSON content type', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(ok({ id: 5, rows: [] }))
    const { result } = renderHook(() => useUploadFile(), { wrapper: wrapper() })
    const file = new File(['facility_code,medicine_code\n'], 'count.csv', { type: 'text/csv' })
    await act(() => result.current.mutateAsync({ kind: 'stock_count', file }))
    const [url, init] = fetchMock.mock.calls[0]
    expect(String(url)).toBe('/api/v1/uploads/stock_count')
    expect((init as RequestInit).body).toBeInstanceOf(FormData)
    expect(((init as RequestInit).headers as Record<string, string>)['Content-Type']).toBeUndefined()
  })

  it('useApplyUpload invalidates everything on success', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(ok({ upload: { id: 5 }, applied: {}, run: null }))
    const client = makeQueryClient()
    const spy = vi.spyOn(client, 'invalidateQueries')
    const { result } = renderHook(() => useApplyUpload(), { wrapper: wrapper(client) })
    await act(() => result.current.mutateAsync({ id: 5, recompute: true }))
    expect(spy).toHaveBeenCalledWith()
  })
})
