import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { DemoAccount, Proposal, User } from '@/api/types'
import { makeQueryClient, Providers } from '@/app/providers'
import { useAuth } from '@/stores/auth'
import { groupItems } from '@/components/procurement/SuggestionTable'
import { RelayTrack } from '@/components/transfers/RelayTrack'
import { TransferCard } from '@/components/transfers/TransferCard'
import { ProposalActions } from './ProposalActions'

const fac = (id: number, label: string) => ({
  id,
  code: `F${id}`,
  name: `Facility ${label}`,
  label,
  lat: 11 + id / 10,
  lon: 78,
})

function proposal(over: Partial<Proposal> = {}): Proposal {
  return {
    id: 7,
    run_id: 'r1',
    medicine: {
      id: 1,
      code: 'M1',
      name: 'Amoxicillin 500 mg',
      display_name: 'Medicine X · Amoxicillin 500 mg',
      label: 'X',
      ved_class: 'V',
      cold_chain: false,
      unit: 'capsule',
    },
    from_facility: fac(2, 'B'),
    to_facility: fac(1, 'A'),
    batch: null,
    qty: 120,
    packs: 12,
    status: 'PROPOSED',
    score: 0.91,
    value_inr: 2400,
    waste_avoided_inr: 1800,
    shortfall_covered_units: 120,
    distance_km: 18,
    travel_minutes: 35,
    constraint_checks: [
      { key: 'donor_safety', label: 'Donor keeps its safety stock', passed: true, detail: 'ok', values: {} },
      { key: 'shelf_life', label: 'Arrives with enough shelf life', passed: true, detail: 'ok', values: {} },
    ],
    all_passed: true,
    solver: 'CP-SAT',
    source: 'ENGINE',
    receiver_level: 'CRITICAL',
    requires_admin: false,
    created_by_name: null,
    approved_by_name: null,
    reason: null,
    created_sim_date: '2026-12-01',
    approved_sim_date: null,
    dispatched_sim_date: null,
    eta_sim_date: null,
    received_sim_date: null,
    received_qty: null,
    mismatch: false,
    allowed_actions: ['approve', 'reject', 'edit'],
    ...over,
  }
}

type Call = { url: string; method: string; body: unknown }

function mockApi(handler: (url: string, method: string) => unknown) {
  const calls: Call[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined })
    const out = handler(url, method)
    if (out instanceof Response) return out
    if (out === undefined) return new Response(JSON.stringify({ detail: 'not found' }), { status: 404 })
    return new Response(JSON.stringify(out), { status: 200 })
  })
  return calls
}

function renderUi(node: React.ReactNode) {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter>{node}</MemoryRouter>
    </Providers>,
  )
}

describe('ProposalActions (Redistribution Studio)', () => {
  beforeEach(() => useAuth.setState({ token: 'tok', user: null }))
  afterEach(() => vi.restoreAllMocks())

  it('shows the checks and only the actions the API allows, with the DDO hint', () => {
    mockApi(() => undefined)
    const { unmount } = renderUi(<ProposalActions proposal={proposal()} />)
    expect(screen.getByText('Donor keeps its safety stock')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Approve/ })).toBeEnabled()
    expect(screen.getByRole('button', { name: /Reject/ })).toBeInTheDocument()
    unmount()

    renderUi(<ProposalActions proposal={proposal({ requires_admin: true, allowed_actions: ['edit'] })} />)
    expect(screen.queryByRole('button', { name: /^Approve/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Reject/ })).toBeNull()
    expect(screen.getByText(/needs the District Drug Officer/)).toBeInTheDocument()
  })

  it('re-checks an edited quantity live (debounced) and blocks saving when a check fails', async () => {
    const calls = mockApi((url) => {
      if (url.includes('/proposals/7/check')) {
        return {
          all_passed: false,
          checks: [
            {
              key: 'donor_safety',
              label: 'Donor keeps its safety stock',
              passed: false,
              detail: 'Donor would drop below safety stock',
              values: {},
            },
            { key: 'shelf_life', label: 'Arrives with enough shelf life', passed: true, detail: 'ok', values: {} },
          ],
        }
      }
      return undefined
    })
    renderUi(<ProposalActions proposal={proposal()} />)
    const input = screen.getByLabelText(/Quantity/)
    await userEvent.clear(input)
    await userEvent.type(input, '900')
    await waitFor(() => expect(screen.getByText('Donor would drop below safety stock')).toBeInTheDocument())
    const checkCalls = calls.filter((c) => c.url.includes('/check'))
    expect(checkCalls.at(-1)?.url).toContain('qty=900')
    // Debounced: not one request per keystroke.
    expect(checkCalls.length).toBeLessThanOrEqual(2)
    expect(screen.getByRole('button', { name: /Save quantity/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: /Save and approve/ })).toBeDisabled()
  })

  it('approves, shows the success state and downloads the transfer note', async () => {
    const createUrl = vi.fn(() => 'blob:note')
    Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: vi.fn() })
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const calls = mockApi((url, method) => {
      if (url.endsWith('/proposals/7/approve') && method === 'POST')
        return proposal({ status: 'APPROVED', allowed_actions: [], approved_by_name: 'Officer' })
      if (url.endsWith('/transfers/7/note.pdf')) return new Response(new Blob(['%PDF']), { status: 200 })
      return undefined
    })
    renderUi(<ProposalActions proposal={proposal()} />)
    await userEvent.click(screen.getByRole('button', { name: /^Approve$/ }))
    expect(await screen.findByText('Transfer approved')).toBeInTheDocument()
    expect(screen.getByText('Approved')).toBeInTheDocument()
    // C1: the overlay says what moves and who acts next (from the API response).
    expect(screen.getByText('120 capsules · B → A')).toBeInTheDocument()
    expect(screen.getByText('Next: B dispatches.')).toBeInTheDocument()
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/transfers/7/note.pdf'))).toBe(true))
    await waitFor(() => expect(createUrl).toHaveBeenCalled())
  })

  it('rejects only with a reason and sends it to the API', async () => {
    const calls = mockApi((url, method) => {
      if (url.endsWith('/proposals/7/reject') && method === 'POST')
        return proposal({ status: 'REJECTED', allowed_actions: [] })
      return undefined
    })
    renderUi(<ProposalActions proposal={proposal()} />)
    await userEvent.click(screen.getByRole('button', { name: /Reject/ }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Reject' }))
    expect(within(dialog).getByText('A reason is required.')).toBeInTheDocument()
    expect(calls.some((c) => c.url.includes('/reject'))).toBe(false)
    await userEvent.type(within(dialog).getByRole('textbox'), 'Receiver already restocked')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Reject' }))
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/proposals/7/reject'))).toBe(true))
    expect(calls.find((c) => c.url.endsWith('/reject'))?.body).toEqual({ reason: 'Receiver already restocked' })
  })
})

describe('RelayTrack (who acts next)', () => {
  const original = useAuth.getState().switchDemoAccount
  beforeEach(() => useAuth.setState({ token: 'tok', user: null }))
  afterEach(() => {
    useAuth.setState({ switchDemoAccount: original })
    vi.restoreAllMocks()
  })

  it('after approval: Approved is done, Dispatched is next, and the donor pharmacist can take over', async () => {
    const accounts: DemoAccount[] = [
      {
        email: 'pharmacist.b@medrelay.demo',
        name: 'Ravi K.',
        role: 'PHARMACIST',
        title: 'Pharmacist',
        description: 'Dispatches stock',
        facility_name: 'Facility B',
        password: 'x',
        available: true,
      },
    ]
    mockApi((url) => (url.endsWith('/auth/demo-accounts') ? accounts : undefined))
    const switchDemoAccount = vi.fn(async () => ({ name: 'Ravi K.' }) as User)
    useAuth.setState({ switchDemoAccount })
    const p = proposal({
      status: 'APPROVED',
      allowed_actions: [],
      approved_by_name: 'Dr. Kavya Raman',
      approved_sim_date: '2026-12-09',
    })
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter initialEntries={['/redistribution']}>
          <Routes>
            <Route path="/redistribution" element={<RelayTrack proposal={p} />} />
            <Route path="/transfers" element={<p>Transfers board</p>} />
          </Routes>
        </MemoryRouter>
      </Providers>,
    )
    const steps = within(screen.getByRole('list', { name: 'Transfer progress' })).getAllByRole('listitem')
    expect(steps).toHaveLength(4)
    // A step completed since this proposal was last shown fills in (shortly after the first paint).
    await waitFor(() => expect(steps[2]).toHaveAttribute('aria-current', 'step'))
    expect(steps[1]).toHaveTextContent(/Approved.*done.*Dr\. Kavya Raman · 9 Dec 2026/)
    expect(steps[2]).toHaveTextContent('Waiting for B')
    expect(screen.getByText('Next: Facility B dispatches the stock.')).toBeInTheDocument()
    await userEvent.click(await screen.findByRole('button', { name: 'Continue as Ravi K.' }))
    expect(switchDemoAccount).toHaveBeenCalledWith('pharmacist.b@medrelay.demo')
    expect(await screen.findByText('Transfers board')).toBeInTheDocument()
  })

  it('offers the real action when the user may take it, and renders nothing while proposed or rejected', () => {
    mockApi(() => undefined)
    const { unmount } = renderUi(
      <RelayTrack
        proposal={proposal({ status: 'IN_TRANSIT', allowed_actions: ['receive'], eta_sim_date: '2026-12-12' })}
      />,
    )
    expect(screen.getByText('Next: Facility A confirms receipt (ETA 12 Dec 2026).')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Confirm receipt' })).toBeInTheDocument()
    unmount()
    for (const status of ['PROPOSED', 'REJECTED'] as const) {
      const { unmount: u } = renderUi(<RelayTrack proposal={proposal({ status })} />)
      expect(screen.queryByRole('list', { name: 'Transfer progress' })).toBeNull()
      expect(screen.queryByText(/^Next:/)).toBeNull()
      u()
    }
  })
})

describe('TransferCard', () => {
  afterEach(() => vi.restoreAllMocks())
  it('shows Dispatch / Receive only when allowed', async () => {
    const onDispatch = vi.fn()
    const onReceive = vi.fn()
    const { unmount } = renderUi(
      <TransferCard
        transfer={proposal({ status: 'APPROVED', allowed_actions: ['dispatch'] })}
        onDispatch={onDispatch}
        onReceive={onReceive}
      />,
    )
    expect(screen.queryByRole('button', { name: /Receive/ })).toBeNull()
    // C2/C3: the compact relay replaces the status badge; the quantity reads in plural units.
    const relay = screen.getByRole('list', { name: 'Transfer progress' })
    expect(within(relay).getAllByRole('listitem')[2]).toHaveAttribute('aria-current', 'step')
    expect(screen.getByText('120 capsules')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Dispatch/ }))
    expect(onDispatch).toHaveBeenCalledTimes(1)
    unmount()
    renderUi(
      <TransferCard
        transfer={proposal({ status: 'IN_TRANSIT', allowed_actions: ['receive'] })}
        onDispatch={onDispatch}
        onReceive={onReceive}
      />,
    )
    expect(screen.queryByRole('button', { name: /Dispatch/ })).toBeNull()
    expect(screen.getByText('In transit')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Receive/ }))
    expect(onReceive).toHaveBeenCalledTimes(1)
  })
})

describe('groupItems (Procurement Planner)', () => {
  it('groups suggestions by VED in V, E, D order', () => {
    const item = (id: number, ved: 'V' | 'E' | 'D', abc: string) =>
      ({ id, abc_class: abc, medicine: { ved_class: ved } }) as unknown as Parameters<typeof groupItems>[0][number]
    const groups = groupItems([item(1, 'D', 'A'), item(2, 'V', 'C'), item(3, 'E', 'B'), item(4, 'V', 'A')], 'ved')
    expect(groups.map((g) => g.key)).toEqual(['V', 'E', 'D'])
    expect(groups[0].items.map((i) => i.id)).toEqual([2, 4])
    expect(groupItems([item(1, 'D', 'C'), item(2, 'V', 'A')], 'abc').map((g) => g.key)).toEqual(['A', 'C'])
  })
})
