import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { EngineRun, SimStateOut, User } from '@/api/types'
import ScenarioLab from '@/pages/ScenarioLab'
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
  permissions: ['sim:control', 'engine:recompute'],
}

const run: EngineRun = {
  id: 'run-1',
  sim_date: '2026-12-10',
  trigger: 'SIM_ADVANCE',
  status: 'OK',
  started_at: '2026-12-09T07:00:00Z',
  finished_at: '2026-12-09T07:00:01Z',
  duration_ms: 1234,
  engine_version: '1.0.0',
  steps: [
    { name: 'forecast', status: 'ok', ms: 800, summary: {}, error: null },
    { name: 'risk', status: 'ok', ms: 300, summary: {}, error: null },
  ],
}

function state(date: string, active: string[] = []): SimStateOut {
  return {
    current_sim_date: date,
    seed: 42,
    scenario0_loaded: true,
    active_scenarios: active,
    latest_run_id: 'run-1',
    demo_mode: true,
    llm_enabled: false,
    scenarios: [
      { key: 'fever_outbreak', name: 'Fever outbreak', description: 'More fever cases', active: active.includes('fever_outbreak') },
      { key: 'flood', name: 'Flood', description: 'Roads cut', active: false },
    ],
  }
}

function mockApi() {
  const calls: string[] = []
  let date = '2026-12-09'
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    calls.push(`${method} ${url}`)
    const json = (b: unknown) => new Response(JSON.stringify(b), { status: 200 })
    if (method === 'POST' && url.includes('/sim/advance')) {
      date = '2026-12-10'
      return json({ state: state(date), run, events: [{ date, type: 'STOCKOUT', message: 'Facility C ran out of Medicine Y' }] })
    }
    if (method === 'POST' && url.includes('/sim/scenarios/fever_outbreak')) return json({ state: state(date, ['fever_outbreak']), run })
    if (url.includes('/sim/state')) return json(state(date))
    if (url.includes('/engine/runs')) return json([run])
    if (url.includes('/dashboard/summary'))
      return json({
        sim_date: date,
        run_id: 'run-1',
        kpis: { facilities_at_risk: 3, critical_medicines: 2, expiry_value_30d_inr: 0, pending_approvals: 0, units_at_risk_30d: 0, in_transit: 0 },
        activity: [],
      })
    if (url.includes('/risks')) return json([{ level: 'CRITICAL' }, { level: 'CRITICAL' }, { level: 'HIGH' }])
    return json([])
  })
  return calls
}

function renderPage() {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter>
        <ScenarioLab />
      </MemoryRouter>
    </Providers>,
  )
}

describe('Scenario Lab', () => {
  afterEach(() => vi.restoreAllMocks())

  it('advances a day, shows the events feed, toggles a scenario and shows step timings', async () => {
    useAuth.setState({ token: 't', user: admin })
    const calls = mockApi()
    renderPage()
    expect(await screen.findByText('9 Dec 2026')).toBeInTheDocument()
    expect(await screen.findByText('forecast')).toBeInTheDocument() // latest run steps

    await userEvent.click(screen.getByRole('button', { name: /\+1 day/ }))
    await waitFor(() => expect(calls.some((c) => c.startsWith('POST') && c.includes('/sim/advance?days=1'))).toBe(true))
    expect(await screen.findByText('Facility C ran out of Medicine Y')).toBeInTheDocument()
    expect(screen.getAllByText('10 Dec 2026').length).toBeGreaterThan(0)

    const sw = screen.getByRole('switch', { name: 'Fever outbreak' })
    expect(sw).toHaveAttribute('aria-checked', 'false')
    await userEvent.click(sw)
    await waitFor(() =>
      expect(calls.some((c) => c.startsWith('POST') && c.includes('/sim/scenarios/fever_outbreak?active=true'))).toBe(true),
    )

    // Live risk counter: 2 critical pairs from /risks.
    const counter = screen.getByRole('region', { name: 'Live risk counter' })
    await waitFor(() => expect(within(counter).getAllByText('2').length).toBeGreaterThan(0))
  })

  it('disables every control without sim:control', async () => {
    useAuth.setState({ token: 't', user: { ...admin, role: 'AUDITOR', permissions: [] } })
    mockApi()
    renderPage()
    expect(await screen.findByText('9 Dec 2026')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /\+1 day/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: /Play/ })).toBeDisabled()
    expect(await screen.findByRole('switch', { name: 'Flood' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: /Reset demo/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Recompute/ })).toBeNull()
  })
})
