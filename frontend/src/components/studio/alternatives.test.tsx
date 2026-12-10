// Studio: "Alternatives considered" panel (reason chips, numbers, nearer tag, redaction, not-proven chip) and
// the optimiser strip (role gate, CP-SAT vs greedy details with an honest "worse" row). Fixtures are trimmed copies
// of real responses from the seed (GET /proposals/{id}, /proposals/solver-stats).
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Proposal, ProposalAlternative, SolverStatsOut, User } from '@/api/types'
import { makeQueryClient, Providers } from '@/app/providers'
import { useAuth } from '@/stores/auth'
import { AlternativesPanel, alternativeFacts } from './AlternativesPanel'
import { SolverStrip } from './SolverStrip'

const fac = (id: number, code: string, name: string, label: string | null = null) => ({
  id,
  code,
  name,
  label,
  lat: 11,
  lon: 79,
})
const med = {
  id: 3,
  code: 'AMX500',
  name: 'Amoxicillin 500 mg',
  display_name: 'Medicine X · Amoxicillin 500 mg',
  label: 'X',
  ved_class: 'V' as const,
  cold_chain: false,
  unit: 'capsule',
}

const proposal = (alternatives: ProposalAlternative[] | undefined, over: Partial<Proposal> = {}): Proposal =>
  ({
    id: 4,
    run_id: 'R1',
    medicine: med,
    from_facility: fac(3, 'CHC-01', 'Kingfisher Bend CHC', 'B'),
    to_facility: fac(2, 'DH-01', 'Jasmine Hill DH', 'A'),
    batch: null,
    qty: 16,
    packs: 1.6,
    status: 'PROPOSED',
    score: 4266.7,
    value_inr: 35.2,
    waste_avoided_inr: 22.59,
    shortfall_covered_units: 16,
    distance_km: 18.4,
    travel_minutes: 36.8,
    constraint_checks: [],
    all_passed: true,
    solver: 'CP-SAT',
    source: 'ENGINE',
    receiver_level: 'CRITICAL',
    requires_admin: false,
    alternatives,
    created_by_name: null,
    approved_by_name: null,
    reason: null,
    created_sim_date: '2026-12-09',
    approved_sim_date: null,
    dispatched_sim_date: null,
    eta_sim_date: null,
    received_sim_date: null,
    received_qty: null,
    mismatch: false,
    allowed_actions: [],
    ...over,
  }) as Proposal

const noSurplus: ProposalAlternative = {
  facility: fac(7, 'PHC-02', 'Mynah Grove PHC'),
  available_units: 0,
  distance_km: 14.0,
  reason_key: 'NO_SURPLUS',
  reason: 'No surplus: its 22 units are needed for its own projected demand and safety stock.',
  details: { on_hand: 22, safety_stock: 6.2, shareable_units: 0, capacity_above_safety_stock: 15 },
  batch_id: null,
  run_id: 'R1',
}
const higherCost: ProposalAlternative = {
  facility: fac(4, 'DH-02', 'Peacock Ridge DH'),
  available_units: 19,
  distance_km: 34.8,
  reason_key: 'HIGHER_COST',
  reason:
    'Feasible, but choosing it would worsen the plan by 932 objective points: trip cost +303 INR vs the chosen donor (its stock already covers 6 units for other receivers).',
  details: {
    method: 'forced re-solve (CP-SAT, y[candidate, receiver] = 1)',
    objective_chosen: 1265,
    objective_if_forced: 2197,
    delta_objective: 932,
    delta_unmet_units: 0,
    delta_waste_units: 0,
    delta_trips: 1,
    delta_trip_cost_inr: 303,
    units_given_to_other_receivers: 6,
    forced_status: 'OPTIMAL',
  },
  batch_id: 9,
  run_id: 'R1',
}

const network: User = {
  id: 1,
  email: 'officer@medrelay.demo',
  name: 'Officer',
  title: '',
  role: 'OFFICER',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: [],
}
const pharmacist: User = {
  ...network,
  id: 3,
  email: 'pharmacist.a@medrelay.demo',
  role: 'PHARMACIST',
  facility_id: 2,
  scope: 'FACILITY',
}

function wrap(ui: React.ReactNode) {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter>{ui}</MemoryRouter>
    </Providers>,
  )
}

beforeEach(() => useAuth.setState({ token: 'tok', user: network }))
afterEach(() => vi.restoreAllMocks())

describe('AlternativesPanel', () => {
  it('shows the chosen donor, each other donor with its binding reason, the nearer tag and the priced numbers', () => {
    const { container } = wrap(<AlternativesPanel proposal={proposal([noSurplus, higherCost])} />)
    expect(container.querySelector('[data-tour="tour-studio-alternatives"]')).not.toBeNull()
    expect(screen.getByRole('heading', { name: 'Alternatives considered' })).toBeInTheDocument()
    expect(screen.getByText('Chosen donor')).toBeInTheDocument()
    const rows = within(screen.getByRole('list', { name: 'Donors not chosen' })).getAllByRole('listitem')
    expect(rows).toHaveLength(2)
    // Nearest first; 14 km is nearer than the chosen 18.4 km.
    expect(within(rows[0]).getByText('No surplus')).toBeInTheDocument()
    expect(within(rows[0]).getByText('Nearer than the chosen donor')).toBeInTheDocument()
    expect(within(rows[0]).getByText('22')).toBeInTheDocument() // on hand
    expect(within(rows[1]).queryByText('Nearer than the chosen donor')).toBeNull()
    expect(within(rows[1]).getByText('Higher cost')).toBeInTheDocument()
    expect(within(rows[1]).getByText('+932 points')).toBeInTheDocument()
    expect(within(rows[1]).getByText('+₹303')).toBeInTheDocument()
    expect(within(rows[1]).getByText('6')).toBeInTheDocument() // already covers other receivers
    expect(screen.getByText(/re-solving the optimiser with that trip forced/)).toBeInTheDocument()
  })

  it('hides the numbers for a pharmacist (redacted rows) and says why', () => {
    useAuth.setState({ token: 'tok', user: pharmacist })
    const redacted = {
      ...higherCost,
      reason: 'Feasible, but the chosen donor gives a better plan overall.',
      details: {},
      batch_id: null,
    }
    wrap(<AlternativesPanel proposal={proposal([redacted])} />)
    expect(screen.getByText('Higher cost')).toBeInTheDocument()
    expect(screen.queryByText(/points/)).toBeNull()
    expect(screen.getByText(/visible to network roles only/)).toBeInTheDocument()
  })

  it('flags a HIGHER_COST row whose forced re-solve found a better plan, and handles loading and empty states', () => {
    const better = { ...higherCost, details: { ...higherCost.details, delta_objective: -40 } }
    const { unmount } = wrap(<AlternativesPanel proposal={proposal([better])} />)
    expect(screen.getByText('Chosen donor not proven best')).toBeInTheDocument()
    expect(screen.getByText('−40 points')).toBeInTheDocument()
    unmount()
    const r2 = wrap(<AlternativesPanel proposal={proposal(undefined)} />)
    expect(screen.getByText('Loading…')).toBeInTheDocument()
    r2.unmount()
    wrap(<AlternativesPanel proposal={proposal([], { source: 'USER' })} />)
    expect(screen.getByText(/did not compare donors/)).toBeInTheDocument()
  })

  it('alternativeFacts reads only the keys the API sent', () => {
    const t = (k: string, o?: Record<string, unknown>) => (o?.n !== undefined ? `${k}:${o.n}` : k)
    expect(alternativeFacts({ ...noSurplus, details: {} }, t)).toEqual([])
    expect(alternativeFacts({ ...higherCost, reason_key: 'DISTANCE', details: { max_transfer_km: 60 } }, t)).toEqual([
      { label: 'wf.alt.f.limit', value: '60 km' },
    ])
  })
})

const stats: SolverStatsOut = {
  run_id: 'R20261209-e2bca3',
  sim_date: '2026-12-09',
  step_status: 'ok',
  step_ms: 812,
  medicines: [],
  totals: {
    medicines: 16,
    cpsat_medicines: 16,
    greedy_medicines: 0,
    no_feasible_pair_medicines: 0,
    optimal: 16,
    variables: 520,
    constraints: 905,
    solve_ms: 73.4,
    max_gap_pct: 0,
    objective_cpsat: 121521,
    objective_greedy: 137297,
    improvement_pct: 11.49,
    medicines_improved: 13,
    medicines_worse: 0,
    unmet_units: { cpsat: 392, greedy: 391 },
    waste_units: { cpsat: 7, greedy: 5 },
    trips: { cpsat: 31, greedy: 48 },
    trip_cost_inr: { cpsat: 25896, greedy: 40407 },
  },
  alternatives: { rows: 165, resolves: 51, estimates: 0 },
  objective: {
    alpha_shortfall_x_ved: 100,
    beta_waste: 10,
    gamma_trip_cost: 1,
    delta_trips: 5,
    time_limit_s: 5,
    ved_weight: { V: 3, E: 2, D: 1 },
  },
}

describe('SolverStrip', () => {
  it('summarises the latest run and shows the honest per-term comparison on demand', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(async () => new Response(JSON.stringify(stats), { status: 200 }))
    wrap(<SolverStrip />)
    const strip = await screen.findByRole('region', { name: /Optimiser transparency/ })
    expect(String(fetchMock.mock.calls[0][0])).toContain('/proposals/solver-stats')
    expect(within(strip).getByText('16 medicines solved')).toBeInTheDocument()
    expect(within(strip).getByText('16 of 16 proven optimal')).toBeInTheDocument()
    expect(within(strip).getByText('11.5% lower objective than greedy')).toBeInTheDocument()
    expect(within(strip).getByRole('link', { name: /How it works/ })).toHaveAttribute('href', '/methodology')
    await userEvent.click(within(strip).getByRole('button', { name: /compare CP-SAT with greedy/ }))
    const unmet = within(strip).getByRole('row', { name: /Need left unmet/ })
    expect(within(unmet).getByText('worse')).toBeInTheDocument() // 392 vs 391: shown, not hidden
    expect(within(within(strip).getByRole('row', { name: /^Trips/ })).getByText('better')).toBeInTheDocument()
    expect(within(strip).getByText(/165 rows, 51 forced re-solves/)).toBeInTheDocument()
  })

  it('is not rendered or fetched for a pharmacist (the API answers 403)', () => {
    useAuth.setState({ token: 'tok', user: pharmacist })
    const fetchMock = vi.spyOn(globalThis, 'fetch')
    wrap(<SolverStrip />)
    expect(screen.queryByRole('region', { name: /Optimiser/ })).toBeNull()
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
