import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { FacilitySummary, User } from '@/api/types'
import { useAuth } from '@/stores/auth'
import CommandCentre from '@/pages/CommandCentre'

// Leaflet does not run in jsdom: replace the map with a stub that exposes markers as buttons.
vi.mock('@/components/NetworkMap', () => ({
  default: ({ facilities, arcs, onSelect }: { facilities: FacilitySummary[]; arcs: unknown[]; onSelect?: (id: number) => void }) => (
    <div data-testid="map">
      <span>{`${arcs.length} arcs`}</span>
      {facilities.map((f) => (
        <button key={f.id} type="button" onClick={() => onSelect?.(f.id)}>
          {`marker ${f.name}`}
        </button>
      ))}
    </div>
  ),
}))

const admin: User = {
  id: 1,
  email: 'admin@medrelay.demo',
  name: 'Admin',
  title: 'District Drug Officer',
  role: 'ADMIN',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: ['briefing:read', 'proposal:approve', 'proposal:approve_any', 'sim:control'],
}

const facA: FacilitySummary = {
  id: 1,
  code: 'FA',
  name: 'Facility A',
  label: 'A',
  type: 'DISTRICT_HOSPITAL',
  block: null,
  lat: 11,
  lon: 78,
  has_cold_chain: true,
  fridge_online: true,
  last_data_update: '2026-12-09',
  freshness_days: 0,
  freshness: 'OK',
  risk_counts: { CRITICAL: 1, HIGH: 0, MEDIUM: 0, LOW: 3 },
  worst_level: 'CRITICAL',
  value_at_risk_inr: 1000,
}

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 })

const simState = {
  current_sim_date: '2026-12-09',
  seed: 1,
  scenario0_loaded: true,
  active_scenarios: [],
  latest_run_id: 'r1',
  demo_mode: true,
  llm_enabled: false,
  scenarios: [],
}

describe('CommandCentre page', () => {
  afterEach(() => vi.restoreAllMocks())

  it('shows API KPIs, the briefing, the map with a facility drawer, and empty states', async () => {
    useAuth.setState({ token: 't', user: admin })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('/dashboard/summary'))
        return json({
          sim_date: '2026-12-09',
          run_id: 'r1',
          kpis: {
            facilities_at_risk: 3,
            critical_medicines: 2,
            expiry_value_30d_inr: 123456,
            pending_approvals: 4,
            units_at_risk_30d: 50,
            in_transit: 1,
          },
          activity: [{ ts: '2026-12-09T10:00:00Z', sim_date: '2026-12-09', kind: 'ENGINE', text: 'Engine run OK' }],
        })
      if (url.includes('/sim/state'))
        return json({
          current_sim_date: '2026-12-09',
          seed: 1,
          scenario0_loaded: true,
          active_scenarios: [],
          latest_run_id: 'r1',
          demo_mode: true,
          llm_enabled: false,
          scenarios: [],
        })
      if (url.includes('/briefing'))
        return json({
          sim_date: '2026-12-09',
          run_id: 'r1',
          lang: 'en',
          method: 'TEMPLATE',
          headline: 'Two critical stockouts today',
          items: [
            {
              rank: 1,
              severity: 'CRITICAL',
              title: 'Facility A: Medicine X',
              text: 'About 4 days of cover left.',
              facility: null,
              medicine: null,
              action: { type: 'OPEN_PROPOSAL', id: '9', label: 'Review transfer B → A' },
            },
          ],
        })
      if (url.includes('/facilities')) return json([facA])
      return json([])
    })
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter>
          <CommandCentre />
        </MemoryRouter>
      </Providers>,
    )
    expect(await screen.findByText('₹1.2 L')).toBeInTheDocument()
    expect(screen.getByText('Two critical stockouts today')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Review transfer B → A/ })).toBeInTheDocument()
    expect(await screen.findByText('Engine run OK')).toBeInTheDocument()
    expect(await screen.findByText('No proposals are waiting for approval.')).toBeInTheDocument()
    expect(await screen.findByText('No stockout risks right now.')).toBeInTheDocument()

    // The map is lazy-loaded: under a busy parallel run the chunk can take longer than the 1 s default.
    await userEvent.click(await screen.findByRole('button', { name: 'marker Facility A' }, { timeout: 5000 }))
    const drawer = await screen.findByRole('dialog')
    expect(within(drawer).getByText('District hospital')).toBeInTheDocument()
    expect(within(drawer).getByRole('link', { name: /open facility page/i })).toHaveAttribute('href', '/facilities/1')
  })

  it('gives a pharmacist their facility focus and their alerts instead of the briefing', async () => {
    useAuth.setState({
      token: 't',
      user: {
        ...admin,
        role: 'PHARMACIST',
        scope: 'FACILITY',
        facility_id: 1,
        facility_name: 'Facility A',
        facility_label: 'A',
        permissions: ['proposal:create', 'transfer:dispatch', 'transfer:receive'],
      },
    })
    const urls: string[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      urls.push(url)
      if (url.includes('/alerts'))
        return json([
          {
            id: 5,
            type: 'RISK',
            severity: 'CRITICAL',
            facility: null,
            medicine: null,
            message: 'Medicine X is critical at Facility A',
            subject_type: null,
            subject_id: null,
            created_sim_date: '2026-12-09',
            read: false,
          },
        ])
      if (url.includes('/facilities')) return json([facA])
      if (url.includes('/sim/state')) return json(simState)
      return json([])
    })
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter>
          <CommandCentre />
        </MemoryRouter>
      </Providers>,
    )
    expect(screen.getByRole('link', { name: /your facility focus/i })).toHaveAttribute('href', '/facilities/1')
    expect(await screen.findByText('Your alerts')).toBeInTheDocument()
    expect(await screen.findByText('Medicine X is critical at Facility A')).toBeInTheDocument()
    expect(screen.queryByText('AI briefing')).toBeNull()
    expect(urls.some((u) => u.includes('/briefing'))).toBe(false)
  })
})
