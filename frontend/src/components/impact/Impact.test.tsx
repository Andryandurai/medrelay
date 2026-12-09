import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { ImpactOut, User } from '@/api/types'
import Impact from '@/pages/Impact'
import { useAuth } from '@/stores/auth'

const admin: User = {
  id: 1,
  email: 'admin@medrelay.demo',
  name: 'Demo Admin',
  title: 'District Drug Officer',
  role: 'ADMIN',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: ['impact:run'],
}

const kpis = (s: number) => ({ stockout_days: s, unmet_units: s * 10, units_expired: 5, value_wasted_inr: 1000, transfers: 0, transport_cost_inr: 0, service_level: 0.9 })
const result: ImpactOut = {
  days: 90,
  seed: 42,
  label: 'Simulated outcome on simulated data',
  policies: [
    { key: 'REACTIVE', name: 'Reactive', kpis: kpis(40) },
    { key: 'STATIC_MAXMIN', name: 'Static max-min', kpis: kpis(20) },
    { key: 'MEDRELAY', name: 'MedRelay', kpis: { ...kpis(4), transfers: 12, service_level: 0.99 } },
  ],
}

function renderPage() {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter>
        <Impact />
      </MemoryRouter>
    </Providers>,
  )
}

describe('Impact page', () => {
  afterEach(() => vi.restoreAllMocks())

  it('shows a friendly state when the simulator is not deployed (404)', async () => {
    useAuth.setState({ token: 't', user: admin })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(JSON.stringify({ detail: 'Not Found' }), { status: 404 }))
    renderPage()
    expect(await screen.findByText('Impact simulator not available yet')).toBeInTheDocument()
    expect(screen.getByText('Simulated outcome on simulated data')).toBeInTheDocument()
  })

  it('auto-runs 90 days and shows the labelled comparison table', async () => {
    useAuth.setState({ token: 't', user: admin })
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(JSON.stringify(result), { status: 200 }))
    renderPage()
    const table = await screen.findByRole('table', { name: 'Outcome table' })
    expect(String(fetchMock.mock.calls[0][0])).toContain('/sim/impact?days=90')
    expect(table).toHaveTextContent('Stock-out days')
    expect(table).toHaveTextContent('MedRelay')
    expect(table).toHaveTextContent('99%')
    expect(screen.getAllByText('Simulated outcome on simulated data').length).toBeGreaterThan(0)
  })
})
