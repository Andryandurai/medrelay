// Provenance (/trace): the run, inputs, parameters, and steps behind a number.
import type { FacilityRef, MedicineRef } from './common'
import type { SubjectType } from './insights'
import type { Check } from './proposals'

/** forecast ids are "facility_id:medicine_id" (latest run). */
export type TraceSubjectType = SubjectType | 'forecast'

export type TraceStepRef = { name: string; status: string; ms: number | null }

export type TraceRun = {
  id: string
  sim_date: string
  trigger: string
  status: string
  engine_version: string
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  is_latest: boolean
  steps: TraceStepRef[]
}

export type TraceForecastInputs = {
  model: string
  demand_class: string
  adi: number | null
  cv2: number | null
  classification_rule?: string
  mean_daily: number | null
  sd_daily: number | null
  trend_pct: number | null
  seasonal_factor: number | null
  low_confidence: boolean | null
  backtest: {
    mase: number | null
    wape: number | null
    p90_coverage: number | null
    naive_mase: number | null
    beats_naive: boolean | null
  }
  evaluation?: {
    selected_model: string
    pinball: { p10: number | null; p50: number | null; p90: number | null }
    crps: number | null
    coverage: { p10: number | null; p50: number | null; p90: number | null }
    fva_pct: number | null
    candidates: unknown
  }
}

export type TraceHistory = {
  window: { from: string; to: string; days: number; stats_window_days: number }
  observed_days: number
  missing_days: number
  zero_days: number
  total_issued: number
  total_unmet: number
  stockout_days: number
  first_date: string | null
  last_date: string | null
  last_14_days: { date: string; issued: number; unmet: number }[]
}

export type TraceSeries =
  | { facility: FacilityRef | null; role: 'subject' | 'receiver' | 'donor'; redacted: true; note: string }
  | {
      facility: FacilityRef | null
      role: 'subject' | 'receiver' | 'donor'
      redacted: false
      forecast: TraceForecastInputs | null
      history: TraceHistory
      batches: {
        at_run: {
          batch_id: number
          expiry_date: string
          qty_on_hand: number
          expected_consumed_before_expiry: number | null
          units_at_risk: number | null
          action: string | null
        }[]
        current: { batch_id: number; lot_no: string; expiry_date: string; qty_on_hand: number }[]
        note: string
      }
      incoming_shipments: {
        id: number
        qty: number
        expected_date: string
        source: string
        ref_id: number | string | null
      }[]
      last_data_update: string | null
      rng_stream: string | null
      stock_check: {
        on_hand_at_run: number | null
        incoming_at_run: number | null
        usable_on_hand_now: number
        changed_since_run: boolean | null
      }
    }

export type TraceLineageStep = {
  step: string
  status: string
  ms: number | null
  produced: string
  table: string | null
  summary: Record<string, unknown>
}

export type TraceOut = {
  subject: {
    type: TraceSubjectType
    id: string
    facilities: (FacilityRef | null)[]
    medicine: MedicineRef | null
    values: Record<string, unknown>
  }
  run: TraceRun | null
  inputs: {
    params: Record<string, number | string | boolean | null>
    params_source: string
    params_changed_since_run: string[]
    risk_horizons_days: number[] | null
    series: TraceSeries[]
  }
  lineage: TraceLineageStep[]
  method: { formulas: string[] }
  explanation_method: {
    method: 'TEMPLATE' | 'LLM' | 'NUMERIC' | null
    llm_enabled: boolean
    stored_methods?: string[]
    rule?: string
  }
  /** proposals only; redacted rows have facility_id/available_units/reason null. */
  alternatives_considered?: {
    facility_id: number | null
    available_units: number | null
    distance_km: number | null
    reason_key: string
    reason: string | null
    redacted?: boolean
  }[]
  constraint_checks?: Check[]
}
