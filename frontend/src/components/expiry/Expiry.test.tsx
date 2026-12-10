import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { ExpiryOut, ExpiryRow, User } from '@/api/types'
import Expiry from '@/pages/Expiry'
import { useAuth } from '@/stores/auth'

// Load-tolerant: this page test can take longer than 5 s when the full suite runs next to other jobs (same assertions).
vi.setConfig({ testTimeout: 20_000 })

const user: User = {
  id: 2,
  email: 'officer@medrelay.demo',
  name: 'Demo Officer',
  title: 'District Supply Officer',
  role: 'OFFICER',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: [],
}

const facB = { id: 2, code: 'FB', name: 'Facility Bee CHC', label: 'B' }
const medX = {
  id: 7,
  code: 'MX',
  name: 'Amoxicillin',
  display_name: 'Medicine X · Amoxicillin 500 mg',
  label: 'X',
  ved_class: 'V' as const,
  cold_chain: false,
  unit: 'tablet',
}
const medZ = {
  id: 9,
  code: 'MZ',
  name: 'ORS',
  display_name: 'Medicine Z · ORS sachet',
  label: 'Z',
  ved_class: 'E' as const,
  cold_chain: false,
  unit: 'sachet',
}

const rows: ExpiryRow[] = [
  {
    id: 11,
    batch_id: 101,
    lot_no: 'LX-1',
    facility: facB,
    medicine: medX,
    expiry_date: '2026-12-16',
    days_to_expiry: 7,
    qty_on_hand: 900,
    expected_consumed_before_expiry: 200,
    units_at_risk: 700,
    value_at_risk_inr: 35000,
    action: 'TRANSFER',
    expiry_week: '2026-12-14',
  },
  {
    id: 12,
    batch_id: 102,
    lot_no: 'LZ-1',
    facility: facB,
    medicine: medZ,
    expiry_date: '2027-01-20',
    days_to_expiry: 42,
    qty_on_hand: 300,
    expected_consumed_before_expiry: 100,
    units_at_risk: 200,
    value_at_risk_inr: 4000,
    action: 'WRITE_OFF',
    expiry_week: '2027-01-18',
  },
]
const expiry: ExpiryOut = {
  horizon_days: 90,
  total_units_at_risk: 900,
  total_value_at_risk_inr: 39000,
  value_at_risk_30d_inr: 35000,
  items: rows,
}

function mockApi() {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    const json = (b: unknown) => new Response(JSON.stringify(b), { status: 200 })
    if (url.includes('/sim/state'))
      return json({
        current_sim_date: '2026-12-09',
        seed: 1,
        scenario0_loaded: true,
        active_scenarios: [],
        latest_run_id: null,
        demo_mode: true,
        llm_enabled: false,
        scenarios: [],
      })
    if (url.includes('/explanations/expiry/11'))
      return json({
        subject_type: 'expiry',
        subject_id: 11,
        run_id: 'r',
        lang: 'en',
        text: 'B will not use 700 units in time.',
        method: 'TEMPLATE',
        headline: 'Lot LX-1 at B expires in 7 days',
        drivers: [],
        affected_facilities: [],
        recommended_actions: [],
        facts: {},
      })
    if (url.includes('/api/v1/expiry')) return json(expiry)
    return json([])
  })
}

describe('Expiry Radar page', () => {
  afterEach(() => vi.restoreAllMocks())

  it('shows totals, filters the table by week, links TRANSFER to the Studio and explains a row', async () => {
    useAuth.setState({ token: 't', user })
    mockApi()
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter initialEntries={['/expiry']}>
          <Expiry />
        </MemoryRouter>
      </Providers>,
    )
    const table = await screen.findByRole('table', { name: 'At-risk batches' })
    expect(within(table).getByText('LX-1')).toBeInTheDocument()
    expect(within(table).getByText('LZ-1')).toBeInTheDocument()

    // Opens on the answer: the highest-value batch (LX-1, ₹35,000) is selected and its Why is visible.
    expect(await screen.findByText('Lot LX-1 at B expires in 7 days', undefined, { timeout: 5000 })).toBeInTheDocument()
    expect(within(table).getByText('LX-1').closest('tr')).toHaveAttribute('aria-selected', 'true')
    expect(within(table).getByText('LZ-1').closest('tr')).toHaveAttribute('aria-selected', 'false')

    // TRANSFER badge links to the Studio filtered by the medicine.
    const link = within(table).getByRole('link', { name: /Open the Redistribution Studio for Medicine X/ })
    expect(link).toHaveAttribute('href', '/redistribution?medicine=7')

    // Week of 14 Dec holds only LX-1.
    await userEvent.click(screen.getByRole('button', { name: /Week of 14 Dec: ₹35,000 at risk/ }))
    await waitFor(() =>
      expect(within(screen.getByRole('table', { name: 'At-risk batches' })).queryByText('LZ-1')).toBeNull(),
    )
    expect(screen.getByRole('button', { name: /Clear week filter/ })).toBeInTheDocument()

    // Selecting a row loads the Why panel for subject "expiry".
    await userEvent.click(within(screen.getByRole('table', { name: 'At-risk batches' })).getByText('LX-1'))
    expect(await screen.findByText('Lot LX-1 at B expires in 7 days')).toBeInTheDocument()
  })
})
