// Data & trust page + Audit integrity strip: role gating, chain badge (intact / broken at an id), checkpoint receipt,
// CSV upload -> per-row report -> Apply (success and a calm 409), data quality (trust bars, stale, issues), and EN/TA
// key parity for every dataTrust string. Fixtures follow real responses captured from the backend on a seed copy.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type {
  AuditVerifyOut,
  FacilitySummary,
  QualityIssue,
  QualitySummary,
  UploadOut,
  UploadReport,
  User,
} from '@/api/types'
import i18n from '@/i18n'
import Audit from '@/pages/Audit'
import Data from '@/pages/Data'
import { useToasts } from '@/components/ui/toast'
import { useAuth } from '@/stores/auth'
import './i18n'

const HEAD = '6bdb0041bd4fce3c72518be20f451363180a126718e0441ec34d1810a3e0e2bc'
const MAC = '09eace732ce46d349fc423ee7b8817855cef11589114780de114c62f304ca0a0'

const admin: User = {
  id: 1,
  email: 'admin@medrelay.demo',
  name: 'Dr. Kavya Raman',
  title: 'District admin',
  role: 'ADMIN',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: ['audit:read', 'upload:manage', 'engine:recompute', 'settings:manage'],
}
const pharmacist: User = {
  ...admin,
  id: 3,
  email: 'pharmacist.a@medrelay.demo',
  name: 'Pharmacist A',
  role: 'PHARMACIST',
  facility_id: 6,
  scope: 'FACILITY',
  permissions: ['transfer:receive'],
}

const verifyOk: AuditVerifyOut = {
  ok: true,
  checked: 6,
  audit_rows: 6,
  unchained_tail: 0,
  first_bad_id: null,
  first_bad_kind: null,
  problems: [],
  problems_total: 0,
  head_id: 6,
  head_hash: HEAD,
  algorithm: 'sha256(prev_hash || canonical_json(row))',
  genesis: '0'.repeat(64),
  checkpoints: { count: 1, valid: 1, last_verified_head_id: 5 },
  checkpoint_algorithm: "HMAC-SHA256(key = SHA-256('medrelay-audit-checkpoint|' + JWT_SECRET), 'head_id|head_hash')",
  receipt: null,
  verified_at: '2026-12-09T16:54:03.409475Z',
  duration_ms: 0.42,
  backfilled: 0,
}
const verifyBroken: AuditVerifyOut = {
  ...verifyOk,
  ok: false,
  first_bad_id: 2,
  first_bad_kind: 'ROW_ALTERED',
  problems: [{ audit_id: 2, kind: 'ROW_ALTERED', detail: 'recomputed hash differs from the stored hash' }],
  problems_total: 1,
}

const upload = (over: Partial<UploadOut>): UploadOut => ({
  id: 1,
  kind: 'stock_count',
  filename: 'count.csv',
  status: 'VALIDATED',
  uploaded_by: 1,
  uploaded_by_name: 'Dr. Kavya Raman',
  created_at: '2026-12-09T16:54:02.430409',
  rows_total: 3,
  rows_ok: 2,
  rows_error: 1,
  rows_warning: 1,
  applicable: false,
  sim_date: '2026-12-09',
  summary: {
    rows_total: 3,
    rows_ok: 2,
    rows_warning: 1,
    rows_error: 1,
    net_adjustment_units: 401,
    abs_adjustment_units: 401,
    value_adjustment_inr: 140.35,
    new_batches: 1,
  },
  by_code: { LOT_NOT_FOUND: 1, UNKNOWN_FACILITY: 1 },
  file_errors: [],
  applied: null,
  same_file_as: null,
  ...over,
})

const badReport = {
  ...upload({}),
  file: { bytes: 389, sha256: 'db6c502c1b960461696521be6a45fc57fdcb9155557db6b0412747cb52f7c91e', delimiter: ',' },
  file_warnings: [],
  rows: [
    {
      row: 2,
      status: 'OK',
      raw: {
        facility_code: 'DH-01',
        medicine_code: 'PCM500',
        lot_no: 'PCM5-2610-0318',
        expiry_date: '2028-09-11',
        counted_qty: '401',
        count_date: '2026-12-09',
      },
      errors: [],
      warnings: [],
      effect: {
        action: 'NO_CHANGE',
        system_qty_at_count: 401,
        current_qty: 401,
        variance: 0,
        new_qty: 401,
        value_inr: 0,
      },
    },
    {
      row: 3,
      status: 'ERROR',
      raw: {
        facility_code: 'PHC-99',
        medicine_code: 'PCM500',
        lot_no: 'PCM5-2610-0318',
        expiry_date: '2028-09-11',
        counted_qty: '401',
        count_date: '2026-12-09',
      },
      errors: [{ code: 'UNKNOWN_FACILITY', field: 'facility_code', message: "facility code 'PHC-99' not found" }],
      warnings: [],
      effect: null,
    },
    {
      row: 4,
      status: 'WARNING',
      raw: {
        facility_code: 'DH-01',
        medicine_code: 'PCM500',
        lot_no: 'NEW-LOT-7',
        expiry_date: '2028-09-11',
        counted_qty: '401',
        count_date: '2026-12-09',
      },
      errors: [],
      warnings: [
        {
          code: 'LOT_NOT_FOUND',
          field: 'lot_no',
          message: 'lot NEW-LOT-7 not found at DH-01 for PCM500: a new batch will be created',
        },
      ],
      effect: {
        action: 'NEW_BATCH',
        system_qty_at_count: 0,
        current_qty: 0,
        variance: 401,
        new_qty: 401,
        value_inr: 140.35,
      },
    },
  ],
} as unknown as UploadReport

const goodReport = {
  ...upload({
    id: 2,
    filename: 'tpl.csv',
    rows_total: 1,
    rows_ok: 1,
    rows_error: 0,
    rows_warning: 0,
    applicable: true,
    by_code: {},
  }),
  summary: {
    rows_total: 1,
    rows_ok: 1,
    rows_warning: 0,
    rows_error: 0,
    net_adjustment_units: -51,
    abs_adjustment_units: 51,
    value_adjustment_inr: -17.85,
    new_batches: 0,
  },
  file: {},
  file_warnings: [],
  rows: [
    {
      row: 2,
      status: 'OK',
      raw: {
        facility_code: 'DH-01',
        medicine_code: 'PCM500',
        lot_no: 'PCM5-2610-0318',
        expiry_date: '2028-09-11',
        counted_qty: '350',
        count_date: '2026-12-09',
      },
      errors: [],
      warnings: [],
      effect: {
        action: 'ADJUST',
        system_qty_at_count: 401,
        current_qty: 401,
        variance: -51,
        new_qty: 350,
        value_inr: -17.85,
      },
    },
  ],
} as unknown as UploadReport

const appliedBlock = {
  at: '2026-12-09T16:54:02.469029',
  by: 1,
  sim_date: '2026-12-09',
  ledger_rows: 1,
  net_units: -51,
  new_batches: 0,
  consumption_rows: 0,
  value_inr: -17.85,
  facilities_refreshed: [],
  ledger_check: { batches_checked: 1, mismatches: 0 },
  medicines: ['PCM500'],
}

const fac = (id: number, code: string, name: string, label: string | null) => ({ id, code, name, label })
const summary: QualitySummary = {
  run_id: 'R20261209-e2bca3',
  total: 1,
  by_kind: { LARGE_ADJUSTMENT: 1 },
  by_severity: { MEDIUM: 1 },
  facilities: [
    {
      facility: fac(6, 'PHC-01', 'Lotus Pond Primary Health Centre', 'C'),
      trust_score: 95,
      issues: 1,
      by_severity: { HIGH: 0, MEDIUM: 1, LOW: 0 },
    },
    {
      facility: fac(2, 'DH-01', 'Jasmine Hill District HQ Hospital', 'A'),
      trust_score: 100,
      issues: 0,
      by_severity: { HIGH: 0, MEDIUM: 0, LOW: 0 },
    },
  ],
  trust_formula:
    '100 - sum over issue kinds of min(30, sum of severity weights HIGH 15 / MEDIUM 5 / LOW 1); floored at 0',
}
const issues: QualityIssue[] = [
  {
    id: 1,
    run_id: 'R20261209-e2bca3',
    kind: 'LARGE_ADJUSTMENT',
    severity: 'MEDIUM',
    date: '2026-12-08',
    facility: fac(6, 'PHC-01', 'Lotus Pond Primary Health Centre', 'C'),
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
const facilities = [
  {
    ...fac(2, 'DH-01', 'Jasmine Hill District HQ Hospital', 'A'),
    freshness: 'OK',
    freshness_days: 0,
    last_data_update: '2026-12-09',
  },
  {
    ...fac(10, 'PHC-05', 'Lily Creek Primary Health Centre', null),
    freshness: 'STALE',
    freshness_days: 3,
    last_data_update: '2026-12-06',
  },
] as unknown as FacilitySummary[]

type Reply = [number, unknown]
type Handler = (method: string, path: string) => Reply | undefined

function mockApi(extra: Handler = () => undefined) {
  const base: Handler = (method, path) => {
    if (method === 'GET' && path === '/audit/verify') return [200, verifyOk]
    if (method === 'GET' && path === '/audit') return [200, []]
    if (method === 'GET' && path === '/uploads') return [200, []]
    if (method === 'GET' && path === '/quality/summary') return [200, summary]
    if (method === 'GET' && path === '/quality/issues') return [200, issues]
    if (method === 'GET' && path === '/facilities') return [200, facilities]
    if (method === 'GET' && path === '/settings')
      return [200, { params: { stale_after_days: 2 }, defaults: { stale_after_days: 2 } }]
    return undefined
  }
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = new URL(String(input), 'http://localhost')
    const method = (init?.method ?? 'GET').toUpperCase()
    const path = url.pathname.replace(/^\/api\/v1/, '')
    const [status, body] = extra(method, path) ??
      base(method, path) ?? [404, { detail: `no mock for ${method} ${path}` }]
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
}

function calls(spy: ReturnType<typeof mockApi>) {
  return spy.mock.calls.map(
    ([input, init]) =>
      `${(init?.method ?? 'GET').toUpperCase()} ${new URL(String(input), 'http://localhost').pathname}`,
  )
}

function renderAt(path: string, ui = <Data />) {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
    </Providers>,
  )
}

const createObjectURL = vi.fn(() => 'blob:mock')
beforeEach(() => {
  useAuth.setState({ token: 't', user: admin })
  Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() })
  HTMLAnchorElement.prototype.click = vi.fn()
})
afterEach(() => {
  vi.restoreAllMocks()
  createObjectURL.mockClear()
  useAuth.setState({ token: null, user: null })
})

describe('Data & trust page', () => {
  it('shows an intact chain with its facts and hands out a checkpoint receipt to save', async () => {
    const spy = mockApi((method, path) =>
      method === 'POST' && path === '/audit/checkpoint'
        ? [200, { checkpoint_id: 7, head_id: 6, head_hash: HEAD, mac: MAC, algorithm: 'HMAC-SHA256(…)' }]
        : undefined,
    )
    renderAt('/data?tab=integrity')
    const card = await screen.findByRole('region', { name: 'Audit log integrity' })
    expect(card).toHaveAttribute('data-tour', 'tour-audit-verify')
    expect(await within(card).findByText('Chain intact')).toBeInTheDocument()
    expect(within(card).getByText('6 entries checked')).toBeInTheDocument()
    expect(within(card).getAllByText('6bdb0041…a3e0e2bc').length).toBeGreaterThan(0)
    expect(within(card).getByText('1 of 1 valid · last at entry #5')).toBeInTheDocument()
    expect(within(card).getByText(/Only a receipt kept outside MedRelay catches that/)).toBeInTheDocument()
    // header badge on every tab
    expect(screen.getByRole('button', { name: 'Audit log integrity: Chain intact' })).toBeInTheDocument()

    fireEvent.click(within(card).getByRole('button', { name: 'Create checkpoint' }))
    expect(await within(card).findByText('Receipt for entry #6')).toBeInTheDocument()
    expect(calls(spy)).toContain('POST /api/v1/audit/checkpoint')
    fireEvent.click(within(card).getByRole('button', { name: 'Download receipt (JSON)' }))
    expect(createObjectURL).toHaveBeenCalledTimes(1)
  })

  it('verifies a saved receipt file and rejects a file that is not a receipt', async () => {
    const spy = mockApi((method, path) =>
      method === 'GET' && path === '/audit/verify'
        ? [200, { ...verifyOk, receipt: { head_id: 5, signature_valid: true, matches_chain: true } }]
        : undefined,
    )
    renderAt('/data?tab=integrity')
    const card = await screen.findByRole('region', { name: 'Audit log integrity' })
    const input = within(card).getByLabelText('Choose receipt file') as HTMLInputElement
    const receipt = { checkpoint_id: 6, head_id: 5, head_hash: HEAD, mac: MAC, algorithm: 'HMAC-SHA256(…)' }
    fireEvent.change(input, {
      target: { files: [new File([JSON.stringify(receipt)], 'receipt.json', { type: 'application/json' })] },
    })
    expect(await within(card).findByText('Signature valid: issued by this server')).toBeInTheDocument()
    expect(within(card).getByText('History up to entry #5 matches the receipt')).toBeInTheDocument()
    expect(spy.mock.calls.some(([u]) => String(u).includes(`head_id=5&head_hash=${HEAD}&mac=${MAC}`))).toBe(true)

    fireEvent.change(input, {
      target: { files: [new File(['{"hello":1}'], 'notes.json', { type: 'application/json' })] },
    })
    expect(await within(card).findByText(/This file is not a MedRelay receipt/)).toBeInTheDocument()
  })

  it('accepts a receipt whose hashes were saved in uppercase (the server checks lowercase hex)', async () => {
    const spy = mockApi((method, path) =>
      method === 'GET' && path === '/audit/verify'
        ? [200, { ...verifyOk, receipt: { head_id: 5, signature_valid: true, matches_chain: true } }]
        : undefined,
    )
    renderAt('/data?tab=integrity')
    const card = await screen.findByRole('region', { name: 'Audit log integrity' })
    const input = within(card).getByLabelText('Choose receipt file') as HTMLInputElement
    const receipt = {
      checkpoint_id: 6,
      head_id: 5,
      head_hash: HEAD.toUpperCase(),
      mac: MAC.toUpperCase(),
      algorithm: 'HMAC-SHA256(…)',
    }
    fireEvent.change(input, {
      target: { files: [new File([JSON.stringify(receipt)], 'receipt.json', { type: 'application/json' })] },
    })
    expect(await within(card).findByText('Signature valid: issued by this server')).toBeInTheDocument()
    expect(
      spy.mock.calls.some(([u]) =>
        String(u).includes(`head_id=5&head_hash=${HEAD.toLowerCase()}&mac=${MAC.toLowerCase()}`),
      ),
    ).toBe(true)
  })

  it('checks the file type and the 2 MB limit before sending a file (drops skip the picker filter)', async () => {
    const spy = mockApi()
    renderAt('/data?tab=uploads')
    expect(await screen.findByText('No uploads yet')).toBeInTheDocument()
    const input = screen.getByLabelText(/Choose a Stock count CSV or drop it here/) as HTMLInputElement
    fireEvent.change(input, { target: { files: [new File(['PK'], 'book.xlsx')] } })
    expect(
      await screen.findByText('Only CSV files can be uploaded. Save an Excel sheet as CSV first.'),
    ).toBeInTheDocument()
    const big = new File([new Uint8Array(2 * 1024 * 1024 + 1)], 'count.csv', { type: 'text/csv' })
    fireEvent.change(input, { target: { files: [big] } })
    expect(
      await screen.findByText('The file is larger than 2 MB. Split it into smaller CSV files.'),
    ).toBeInTheDocument()
    expect(calls(spy).some((c) => c.startsWith('POST'))).toBe(false)
    act(() => useToasts.setState({ toasts: [] })) // the toast store is global: leave no alert for later tests
  })

  it('names the first bad entry and the problem when the chain is broken', async () => {
    mockApi((method, path) => (method === 'GET' && path === '/audit/verify' ? [200, verifyBroken] : undefined))
    renderAt('/data?tab=integrity')
    const card = await screen.findByRole('region', { name: 'Audit log integrity' })
    expect(await within(card).findByText('Chain broken at entry #2')).toBeInTheDocument()
    expect(within(card).getAllByText(/Entry altered/).length).toBeGreaterThan(0)
    expect(within(card).getByText('recomputed hash differs from the stored hash')).toBeInTheDocument()
  })

  it('validates a CSV into a per-row report, blocks Apply while rows have errors, and downloads the report', async () => {
    const spy = mockApi((method, path) => {
      if (method === 'POST' && path === '/uploads/stock_count') return [200, badReport]
      if (method === 'GET' && path === '/uploads/1') return [200, badReport]
      return undefined
    })
    renderAt('/data?tab=uploads')
    expect(await screen.findByText('No uploads yet')).toBeInTheDocument()
    const input = screen.getByLabelText(/Choose a Stock count CSV or drop it here/) as HTMLInputElement
    const file = new File(['facility_code,medicine_code\n'], 'count.csv', { type: 'text/csv' })
    fireEvent.change(input, { target: { files: [file] } })

    const report = await screen.findByRole('region', { name: 'Validation report · upload #1' })
    expect(calls(spy)).toContain('POST /api/v1/uploads/stock_count')
    expect(within(report).getByText("facility code 'PHC-99' not found")).toBeInTheDocument()
    expect(within(report).getByText('1 row with errors')).toBeInTheDocument()
    expect(within(report).getByRole('button', { name: 'Apply upload' })).toBeDisabled()
    // filter to errors only
    fireEvent.click(within(report).getByRole('button', { name: /^Errors/ }))
    const table = within(report).getByRole('table')
    expect(within(table).getAllByRole('row')).toHaveLength(2) // header + 1 error row
    fireEvent.click(within(report).getByRole('button', { name: 'Download report (CSV)' }))
    expect(createObjectURL).toHaveBeenCalledTimes(1)
  })

  it('applies a clean upload after confirmation and shows the ledger check', async () => {
    let applied = false
    const spy = mockApi((method, path) => {
      if (method === 'POST' && path === '/uploads/stock_count') return [200, goodReport]
      if (method === 'GET' && path === '/uploads/2')
        return [
          200,
          applied ? { ...goodReport, status: 'APPLIED', applicable: false, applied: appliedBlock } : goodReport,
        ]
      if (method === 'POST' && path === '/uploads/2/apply') {
        applied = true
        return [200, { upload: { ...goodReport, status: 'APPLIED' }, applied: appliedBlock, run: null }]
      }
      return undefined
    })
    renderAt('/data?tab=uploads')
    const input = (await screen.findByLabelText(/Choose a Stock count CSV or drop it here/)) as HTMLInputElement
    fireEvent.change(input, { target: { files: [new File(['x'], 'tpl.csv', { type: 'text/csv' })] } })
    const report = await screen.findByRole('region', { name: 'Validation report · upload #2' })
    expect(within(report).getByText('Ready to apply')).toBeInTheDocument()
    fireEvent.click(within(report).getByRole('button', { name: 'Apply upload' }))
    const dialog = await screen.findByRole('dialog', { name: 'Apply upload #2?' })
    expect(within(dialog).getByText(/net -51 units/)).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Apply upload' }))
    expect(
      await within(report).findByText('Ledger check after posting: 1 batches re-summed, 0 mismatches'),
    ).toBeInTheDocument()
    expect(calls(spy)).toContain('POST /api/v1/uploads/2/apply')
  })

  it('shows a 409 on apply as a calm refreshed status, not an error', async () => {
    mockApi((method, path) => {
      if (method === 'POST' && path === '/uploads/stock_count') return [200, goodReport]
      if (method === 'GET' && path === '/uploads/2') return [200, goodReport]
      if (method === 'POST' && path === '/uploads/2/apply')
        return [409, { detail: 'Upload 2 is already applied or being applied' }]
      return undefined
    })
    renderAt('/data?tab=uploads')
    const input = (await screen.findByLabelText(/Choose a Stock count CSV or drop it here/)) as HTMLInputElement
    fireEvent.change(input, { target: { files: [new File(['x'], 'tpl.csv', { type: 'text/csv' })] } })
    const report = await screen.findByRole('region', { name: 'Validation report · upload #2' })
    fireEvent.click(within(report).getByRole('button', { name: 'Apply upload' }))
    const dialog = await screen.findByRole('dialog', { name: 'Apply upload #2?' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Apply upload' }))
    expect(
      await within(report).findByText(
        'Not applied: Upload 2 is already applied or being applied. The report below shows the refreshed status.',
      ),
    ).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('gives a pharmacist the read-only data-quality view without calling upload or audit endpoints', async () => {
    useAuth.setState({ token: 't', user: pharmacist })
    const spy = mockApi()
    renderAt('/data')
    expect(screen.queryByRole('tablist')).toBeNull()
    expect(
      await screen.findByRole('listitem', {
        name: 'Lotus Pond Primary Health Centre: trust score 95 out of 100, 1 issue',
      }),
    ).toBeInTheDocument()
    const table = await screen.findByRole('table', { name: 'Issues found' })
    expect(within(table).getByText('Large adjustment')).toBeInTheDocument()
    expect(within(table).getByText('Days of demand')).toBeInTheDocument()
    expect(within(table).getByText('3.58')).toBeInTheDocument()
    expect(screen.getByText(/3 days without data/)).toBeInTheDocument()
    expect(screen.getByText(summary.trust_formula)).toBeInTheDocument()
    await waitFor(() => expect(calls(spy)).toContain('GET /api/v1/quality/issues'))
    expect(calls(spy).some((c) => c.includes('/audit') || c.includes('/uploads'))).toBe(false)
  })
})

describe('Audit page integrity strip', () => {
  it('shows the chain status above the log with a link to receipts, and each row’s chain entry on expand', async () => {
    const row = {
      id: 7,
      ts: '2026-12-09T17:10:57.469376',
      sim_date: '2026-12-09',
      user_id: 1,
      user_name: 'Dr. Kavya Raman',
      action: 'proposal.approve',
      entity: 'transfer_proposal',
      entity_id: '16',
      before: { status: 'PROPOSED' },
      after: { status: 'APPROVED' },
      reason: null,
    }
    const spy = mockApi((method, path) => {
      if (method === 'GET' && path === '/audit') return [200, [row]]
      if (method === 'GET' && path === '/audit/chain/7')
        return [
          200,
          {
            audit_id: 7,
            algorithm: 'sha256(prev_hash || canonical_json(row))',
            prev_hash: MAC,
            hash: HEAD,
            canonical_payload: '{"action":"proposal.approve","id":7}',
            recomputed_hash: HEAD,
            matches: true,
          },
        ]
      return undefined
    })
    renderAt('/audit', <Audit />)
    const strip = await screen.findByRole('region', { name: 'Audit log integrity' })
    expect(await within(strip).findByText('Chain intact')).toBeInTheDocument()
    expect(within(strip).getByText('6 entries checked')).toBeInTheDocument()
    expect(within(strip).getByRole('link', { name: 'Checkpoints and receipts' })).toHaveAttribute(
      'href',
      '/data?tab=integrity',
    )
    expect(calls(spy)).not.toContain('GET /api/v1/audit/chain/7')
    fireEvent.click(await screen.findByRole('button', { name: /Show before and after for proposal.approve/ }))
    const entry = await screen.findByRole('region', { name: 'Hash chain entry' })
    expect(
      await within(entry).findByText('The hash recomputed from this entry matches the stored hash.'),
    ).toBeInTheDocument()
    expect(calls(spy)).toContain('GET /api/v1/audit/chain/7')
  })
})

describe('Data & trust in Tamil', () => {
  afterEach(async () => {
    await i18n.changeLanguage('en')
  })
  it('renders every tab without raw keys or untranslated placeholders', async () => {
    await i18n.changeLanguage('ta')
    mockApi((method, path) => (method === 'GET' && path === '/uploads' ? [200, [upload({})]] : undefined))
    for (const tab of ['integrity', 'quality', 'uploads']) {
      const view = renderAt(`/data?tab=${tab}`)
      if (tab === 'integrity') expect(await screen.findAllByText('சங்கிலி முழுமையானது')).not.toHaveLength(0)
      if (tab === 'quality') await screen.findByRole('table', { name: 'கண்டறியப்பட்ட சிக்கல்கள்' })
      if (tab === 'uploads') await screen.findByText('count.csv')
      const text = document.body.textContent ?? ''
      expect(text).not.toContain('{{')
      expect(text).not.toMatch(/dataTrust\./)
      view.unmount()
    }
  })
})

describe('dataTrust strings', () => {
  type Tree = { [k: string]: string | Tree }
  const flatten = (t: Tree, prefix = ''): Record<string, string> =>
    Object.entries(t).reduce<Record<string, string>>((acc, [k, v]) => {
      const key = prefix ? `${prefix}.${k}` : k
      return typeof v === 'string' ? { ...acc, [key]: v } : { ...acc, ...flatten(v, key) }
    }, {})
  it('has a Tamil string with the same placeholders for every English string', () => {
    const en = flatten(i18n.getResourceBundle('en', 'translation').dataTrust as Tree)
    const ta = flatten(i18n.getResourceBundle('ta', 'translation').dataTrust as Tree)
    expect(Object.keys(ta).sort()).toEqual(Object.keys(en).sort())
    const vars = (s: string) => (s.match(/\{\{\w+\}\}/g) ?? []).sort()
    for (const k of Object.keys(en)) expect([k, vars(ta[k])]).toEqual([k, vars(en[k])])
  })
})
