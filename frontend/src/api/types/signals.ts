// Demand signals: spikes, outbreak detection, and the detector comparison.
import type { FacilityRef, MedicineRef } from './common'

export type SignalMethod = 'SCAN' | 'CUSUM' | 'EWMA' | 'RULE'

/** details differ by method: SCAN (observed/expected/llr/p_value...), EWMA/CUSUM (statistic/threshold), RULE, SPIKE. */
export type SignalDetails = {
  method?: SignalMethod | string
  facility_ids?: number[]
  n_facilities?: number
  window_start?: string
  window_end?: string
  radius_km?: number
  // SCAN
  observed?: number
  expected?: number
  relative_risk?: number
  llr?: number
  p_value?: number
  p_value_mc?: number
  n_replications?: number
  p_alarm?: number
  co_elevated_groups?: unknown[]
  centre?: unknown
  // EWMA / CUSUM
  statistic?: number
  threshold?: number
  alarm_days?: number
  last_alarm?: string
  // SPIKE
  days?: number
  last_date?: string
  max_z?: number
  detectors?: string[]
} & Record<string, unknown>

export type SignalRow = {
  id: number
  run_id: string
  kind: 'SPIKE' | 'OUTBREAK'
  date: string
  therapeutic_group: string
  score: number
  method?: SignalMethod | string | null
  facility: FacilityRef | null
  medicine: MedicineRef | null
  facilities?: FacilityRef[]
  details: SignalDetails
}

export type DetectorScore = {
  method: string // scan | cusum | ewma | rule
  precision: number | null
  recall: number | null
  f1: number | null
  detection_lag_days: number | null
  false_alarms_per_30d: number | null
  false_alarms: number
  n_signals: number
  n_events: number
}

export type DetectorEvent = {
  event_id: number
  group: string
  start: string
  detected: boolean
  lag_days: number | null
}

export type SignalsEvalOut = {
  run_id: string | null
  selected: string | null
  n_events: number
  /** What is actually stored as OUTBREAK rows (selected method + non-duplicate rule rows). */
  stored?: (DetectorScore & { methods: string[] }) | null
  eval_start: string | null
  eval_end: string | null
  methods: DetectorScore[]
  events: Record<string, DetectorEvent[]>
  parameters: Record<string, Record<string, unknown>>
}
