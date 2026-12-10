// Methodology: engine cards and data volumes.
import type { TraceRun } from './trace'

export type MethodologyEngine = {
  key: string // forecasting | risk | expiry | optimisation | procurement | signals | explanations | impact | governance
  name: string
  technique: string
  formulas: string[]
  assumptions: string[]
  validation: string[]
  live: Record<string, unknown>
}

export type MethodologyOut = {
  sim_date: string
  label: string
  run: (Omit<TraceRun, 'is_latest' | 'finished_at'> & { finished_at?: string | null }) | null
  data: {
    facilities: number
    facilities_by_type: Record<string, number>
    medicines: number
    medicines_by_ved: Record<string, number>
    cold_chain_medicines: number
    routes: number
    batches: number
    batches_with_stock: number
    units_on_hand: number
    ledger_rows: number
    consumption_rows: number
    consumption_from: string | null
    consumption_to: string | null
  } & Record<string, unknown>
  engines: MethodologyEngine[]
  references: { group: string; items: { title: string; url: string }[] }[]
  references_source: string
}
