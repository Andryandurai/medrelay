import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { Proposal, RiskRow } from '@/api/types'
import { useAuth } from '@/stores/auth'
import { diffLevels, proposedArcs } from './NetworkPulse'
import { PendingProposals } from './PendingProposals'
import { TopRisksTable } from './TopRisksTable'

const facA = { id: 1, code: 'FA', name: 'Facility A', label: 'A' }
const facB = { id: 2, code: 'FB', name: 'Facility B', label: 'B' }
const medX = {
  id: 7,
  code: 'MX',
  name: 'Amoxicillin 500 mg',
  display_name: 'Medicine X · Amoxicillin 500 mg',
  label: 'X',
  ved_class: 'V' as const,
  cold_chain: false,
  unit: 'tablet',
}

const riskRow: RiskRow = {
  id: 11,
  run_id: 'r1',
  facility: facA,
  medicine: medX,
  on_hand: 40,
  incoming_qty: 0,
  daily_p50: 10,
  days_of_cover: 4,
  lead_time_days: 7,
  p_stockout_7d: 0.9,
  p_stockout_14d: 0.95,
  p_stockout_30d: 0.99,
  days_p10: 3,
  days_p50: 4,
  days_p90: 6,
  stockout_date_p50: '2026-12-13',
  level: 'CRITICAL',
  sort_score: 1,
}

function proposal(id: number, allowed: Proposal['allowed_actions']): Proposal {
  return {
    id,
    run_id: 'r1',
    medicine: medX,
    from_facility: { ...facB, lat: 11, lon: 78 },
    to_facility: { ...facA, lat: 11.1, lon: 78.1 },
    batch: null,
    qty: 120 + id,
    packs: 12,
    status: 'PROPOSED',
    score: 10 - id,
    value_inr: 2400,
    waste_avoided_inr: 900,
    shortfall_covered_units: 100,
    distance_km: 18,
    travel_minutes: 35,
    constraint_checks: [],
    all_passed: true,
    solver: 'CP-SAT',
    source: 'ENGINE',
    receiver_level: 'CRITICAL',
    requires_admin: false,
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
    allowed_actions: allowed,
  }
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

function renderWithProviders(node: React.ReactNode) {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter>{node}</MemoryRouter>
    </Providers>,
  )
}

describe('Command Centre widgets', () => {
  beforeEach(() => {
    useAuth.setState({
      token: 't',
      user: {
        id: 2,
        email: 'officer@medrelay.demo',
        name: 'Officer',
        title: 'District Supply Officer',
        role: 'OFFICER',
        facility_id: null,
        facility_name: null,
        facility_label: null,
        scope: 'NETWORK',
        permissions: ['proposal:approve'],
      },
    })
  })
  afterEach(() => vi.restoreAllMocks())

  it('shows Approve only when allowed_actions includes approve, and approves via the API', async () => {
    const calls: string[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      calls.push(`${init?.method ?? 'GET'} ${url}`)
      if (url.includes('/proposals/1/approve')) return json({ ...proposal(1, []), status: 'APPROVED' })
      if (url.includes('/proposals')) return json([proposal(1, ['approve', 'reject']), proposal(2, [])])
      return json([])
    })
    renderWithProviders(<PendingProposals />)
    const items = await screen.findAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(within(items[0]).getByText('121')).toBeInTheDocument()
    expect(within(items[0]).getByRole('button', { name: /approve/i })).toBeInTheDocument()
    expect(within(items[1]).queryByRole('button', { name: /approve/i })).toBeNull()
    expect(calls.some((c) => c.includes('status=PROPOSED'))).toBe(true)

    // B9/A13: quantities carry a plural unit.
    expect(within(items[0]).getByText('tablets')).toBeInTheDocument()

    await userEvent.click(within(items[0]).getByRole('button', { name: /approve/i }))
    await waitFor(() => expect(calls).toContain('POST /api/v1/proposals/1/approve'))
    expect(await screen.findByText('Transfer approved')).toBeInTheDocument()
    // B7: the toast keeps the transfer note and adds 'Show on map', which scrolls the Network Pulse into view.
    expect(screen.getByRole('button', { name: 'Download transfer note' })).toBeInTheDocument()
    const pulse = document.createElement('section')
    pulse.id = 'network-pulse'
    pulse.scrollIntoView = vi.fn()
    document.body.appendChild(pulse)
    await userEvent.click(screen.getByRole('button', { name: 'Show on map' }))
    expect(pulse.scrollIntoView).toHaveBeenCalledWith(expect.objectContaining({ block: 'center' }))
    pulse.remove()
  })

  it('picks the 3 most urgent proposed arcs (receiver risk, then score) with captions', () => {
    const mk = (id: number, level: Proposal['receiver_level'], score: number): Proposal => ({
      ...proposal(id, []),
      receiver_level: level,
      score,
    })
    const noGeo = { ...mk(9, 'CRITICAL', 99), to_facility: { ...facA, lat: Number.NaN, lon: 78 } }
    const approved = { ...mk(8, 'CRITICAL', 98), status: 'APPROVED' as const }
    const arcs = proposedArcs(
      [mk(1, 'LOW', 50), mk(2, 'CRITICAL', 1), mk(3, 'HIGH', 9), mk(4, 'CRITICAL', 5), noGeo, approved],
      3,
      (p) => `caption ${p.id}`,
    )
    expect(arcs.map((a) => a.id)).toEqual([4, 2, 3])
    expect(arcs.every((a) => a.status === 'PROPOSED')).toBe(true)
    expect(arcs[0].caption).toBe('caption 4')
    expect(arcs[0].from).toEqual({ lat: 11, lon: 78 })
  })

  it('diffs facility levels: worse and better counts, unseen facilities ignored', () => {
    const prev = new Map<number, RiskRow['level'] | null>([
      [1, 'HIGH'],
      [2, 'CRITICAL'],
      [3, 'LOW'],
      [4, null],
    ])
    const d = diffLevels(prev, [
      { id: 1, worst_level: 'CRITICAL' },
      { id: 2, worst_level: 'MEDIUM' },
      { id: 3, worst_level: 'LOW' },
      { id: 4, worst_level: 'HIGH' },
      { id: 5, worst_level: 'CRITICAL' },
    ])
    expect(d.worse).toBe(2)
    expect(d.better).toBe(1)
    expect(d.changed).toEqual([
      { id: 1, level: 'CRITICAL' },
      { id: 2, level: 'MEDIUM' },
      { id: 4, level: 'HIGH' },
    ])
  })

  it('lists top risks with a stockout range and opens the Why panel in a drawer', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('/explanations/risk/11'))
        return json({
          subject_type: 'risk',
          subject_id: 11,
          run_id: 'r1',
          lang: 'en',
          text: 'Demand is up and stock covers 4 days.',
          method: 'TEMPLATE',
          headline: 'Facility A may run out of Medicine X in about 4 days',
          drivers: [{ key: 'trend', label: 'Demand trend', value: '+38%', tone: 'risk' }],
          affected_facilities: [],
          recommended_actions: [],
          facts: {},
        })
      if (url.includes('/risks')) return json([riskRow])
      return json([])
    })
    renderWithProviders(<TopRisksTable />)
    expect(await screen.findByText('3–6 days')).toBeInTheDocument()
    expect(screen.getByText('CRITICAL')).toBeInTheDocument()
    // B9: the VED column uses the shared VedBadge (letter with an accessible name).
    expect(screen.getByRole('img', { name: 'Vital' })).toHaveTextContent('V')
    await userEvent.click(screen.getByRole('button', { name: /why\?/i }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('Facility A may run out of Medicine X in about 4 days')).toBeInTheDocument()
    expect(within(dialog).getByText('+38%')).toBeInTheDocument()
    expect(within(dialog).getByRole('link', { name: /open forecast/i })).toHaveAttribute('href', '/medicine/1/7')
  })
})
