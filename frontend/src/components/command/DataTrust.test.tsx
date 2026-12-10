import type { ReactNode } from 'react'
import { configure, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { QualityIssue, QualitySummary } from '@/api/types'
import { useAuth } from '@/stores/auth'
import { DataTrustIndicator, districtTrust, FacilityDataTrust, trustRows } from './DataTrust'

// Load-tolerant timings: the full suite runs many files in parallel next to other jobs (pages render slower).
vi.setConfig({ testTimeout: 20_000 })
configure({ asyncUtilTimeout: 8_000 })

const fac = (id: number, code: string, label: string | null) => ({ id, code, name: `Facility ${code}`, label })
const zero = { HIGH: 0, MEDIUM: 0, LOW: 0 }
const summary: QualitySummary = {
  run_id: 'r1',
  total: 1,
  by_kind: { LARGE_ADJUSTMENT: 1 },
  by_severity: { MEDIUM: 1 },
  facilities: [
    { facility: fac(6, 'PHC-01', 'C'), trust_score: 95, issues: 1, by_severity: { HIGH: 0, MEDIUM: 1, LOW: 0 } },
    { facility: fac(1, 'WH-01', null), trust_score: 100, issues: 0, by_severity: zero },
    { facility: fac(2, 'DH-01', 'A'), trust_score: 100, issues: 0, by_severity: zero },
  ],
  trust_formula:
    '100 - sum over issue kinds of min(30, sum of severity weights HIGH 15 / MEDIUM 5 / LOW 1); floored at 0',
}
const issues: QualityIssue[] = [
  {
    id: 1,
    run_id: 'r1',
    kind: 'LARGE_ADJUSTMENT',
    severity: 'MEDIUM',
    date: '2026-12-08',
    facility: fac(6, 'PHC-01', 'C'),
    medicine: {
      id: 10,
      code: 'AML5',
      name: 'Amlodipine 5 mg',
      display_name: 'Medicine Z · Amlodipine 5 mg',
      label: 'Z',
      ved_class: 'E',
      cold_chain: false,
      unit: 'tablet',
    },
    details: { qty: 120, days_of_demand: 120, robust_z: 3.58, ledger_id: 51112 },
  },
]

const seen: string[] = []
function mockApi(s: unknown, list: unknown = issues) {
  seen.length = 0
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    seen.push(url)
    if (url.includes('/quality/summary')) return new Response(JSON.stringify(s), { status: 200 })
    if (url.includes('/quality/issues')) return new Response(JSON.stringify(list), { status: 200 })
    return new Response('[]', { status: 200 })
  })
}

function renderIt(node: ReactNode) {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter>{node}</MemoryRouter>
    </Providers>,
  )
}

describe('Data trust', () => {
  afterEach(() => vi.restoreAllMocks())

  it('district indicator: mean of the API facility scores, issue count and the lowest facility; links to /data', async () => {
    mockApi(summary)
    renderIt(<DataTrustIndicator />)
    const link = await screen.findByRole('link', { name: /Data trust 98\.3 out of 100 \(mean of 3 facilities\)/ })
    expect(link).toHaveAttribute('href', '/data')
    expect(link).toHaveAccessibleName(expect.stringContaining('1 data issue'))
    expect(link).toHaveTextContent('lowest 95 · PHC-01 (C)')
  })

  it('a facility-scoped user sees their own facility, not a district mean', async () => {
    mockApi({ ...summary, total: 0, facilities: [summary.facilities[2]] })
    renderIt(<DataTrustIndicator />)
    const link = await screen.findByRole('link', {
      name: /Data trust 100 out of 100 \(your facility\); no data issues/,
    })
    expect(link).not.toHaveTextContent('lowest')
  })

  it('facility card: score, severity counts, explained issue with its details, the formula and the honest note', async () => {
    mockApi(summary)
    renderIt(<FacilityDataTrust facilityId={6} />)
    expect(await screen.findByText('Unusually large adjustment')).toBeInTheDocument()
    expect(screen.getByText('95')).toBeInTheDocument()
    expect(
      screen.getByText('Quantity: 120 · Days of demand: 120 · Robust z: 3.58 · Ledger row: #51112'),
    ).toBeInTheDocument()
    expect(screen.getByText(/HIGH 15 \/ MEDIUM 5 \/ LOW 1/)).toBeInTheDocument()
    expect(screen.getByText(/The simulator writes consistent ledgers/)).toBeInTheDocument()
    expect(seen.some((u) => u.includes('/quality/issues') && u.includes('facility_id=6'))).toBe(true)
  })

  it('facility card: calm empty state when the run found nothing', async () => {
    mockApi(summary, [])
    renderIt(<FacilityDataTrust facilityId={2} />)
    expect(await screen.findByText('No data-quality issues for this facility in the latest run.')).toBeInTheDocument()
    expect(screen.getByText('100')).toBeInTheDocument()
  })

  it('facility card: a pharmacist on another facility gets a calm scope note and no quality requests', async () => {
    useAuth.setState({
      token: 't',
      user: {
        id: 9,
        email: 'pharmacist.a@medrelay.demo',
        name: 'Pharmacist A',
        title: 'Pharmacist',
        role: 'PHARMACIST',
        facility_id: 2,
        facility_name: 'Facility DH-01',
        facility_label: 'A',
        scope: 'FACILITY',
        permissions: [],
      },
    })
    mockApi(summary)
    renderIt(<FacilityDataTrust facilityId={6} />)
    expect(
      await screen.findByText('Data trust for other facilities is visible to network roles only.'),
    ).toBeInTheDocument()
    expect(seen.some((u) => u.includes('/quality/'))).toBe(false)
    useAuth.setState({ token: null, user: null })
  })

  it('helpers tolerate odd payloads', () => {
    expect(trustRows(undefined)).toEqual([])
    expect(trustRows([] as unknown as QualitySummary)).toEqual([])
    expect(districtTrust([])).toBeNull()
    expect(districtTrust(trustRows(summary))?.lowest.trust_score).toBe(95)
  })
})
