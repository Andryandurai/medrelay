// Forecasts and model quality: bands, model metrics, backtests, calibration, and nested model selection.
import type { FacilityRef, MedicineRef } from './common'
import type { ExpiryAction, RiskRow } from './risk'
import type { Batch } from './simulation'

export type BandPoint = { date: string; p10: number; p50: number; p90: number }

export type ForecastModel = {
  name: string
  demand_class: string
  adi: number
  cv2: number
  mase: number
  wape: number
  p90_coverage: number
  beats_naive: boolean
  trend_pct: number
  seasonal_factor: number
  low_confidence: boolean
}

// The backend sends null for these three when the batch has no FEFO projection (e.g. it expires
// beyond the expiry horizon), so they are nullable here even though docs/API.md omits it.
export type ForecastBatch = Batch & {
  expected_consumed_before_expiry: number | null
  units_at_risk: number | null
  action: ExpiryAction | null
}

export type ForecastOut = {
  facility: FacilityRef
  medicine: MedicineRef
  run_id: string
  sim_date: string
  history: { date: string; qty_issued: number; demand_recorded: number; stockout: boolean }[]
  forecast: BandPoint[] // next 60 days
  projected_stock: BandPoint[] // stock level paths (P50 line + band)
  incoming: { date: string; qty: number; source: string }[]
  risk: RiskRow | null
  model: ForecastModel | null
  batches: ForecastBatch[]
}

export type ModelSeries = {
  facility: FacilityRef
  medicine: MedicineRef
  demand_class: string
  model: string
  mase: number
  wape: number
  p90_coverage: number
  beats_naive: boolean
  // forecast evaluation fields (additive; absent on old runs)
  pinball_mean?: number | null
  crps?: number | null
  fva_pct?: number | null
}

export type ModelSignal = {
  kind: 'SPIKE' | 'OUTBREAK'
  facility: FacilityRef | null
  medicine: MedicineRef | null
  therapeutic_group: string
  date: string
  score: number
  details: unknown
}

export type ModelsOut = {
  run_id: string
  n_series: number
  share_beating_naive: number
  median_mase: number
  mean_wape: number
  mean_p90_coverage: number
  by_class: Record<string, { n: number; median_mase: number; share_beating_naive: number }>
  series: ModelSeries[]
  /** Passes through every key of the spikes step summary (f1, detection_lag_days, method, methods, ...). */
  spike_eval:
    | ({ precision: number | null; recall: number | null; n_events: number; n_signals: number } & Record<
        string,
        unknown
      >)
    | null
  signals: ModelSignal[]
  // forecast evaluation (docs/engines/forecast.md section 5); optional so older payloads still type-check
  mean_pinball?: number | null
  mean_pinball_before?: number | null
  mean_scaled_pinball?: number | null
  mean_crps?: number | null
  fva?: FvaSummary | null
  model_selection?: Record<string, number>
  selection_eval?: SelectionEval | null
  calibration?: CalibrationOut | null
}

export type FvaSummary = {
  median: number | null
  share_positive: number | null
  n: number
  share_significant: number | null
  share_naive_significant: number | null
}

/** The five nested-evaluation policies (lower scaled pinball is better). */
export type SelectionPolicy =
  'class_gated' | 'class_gated_no_margin' | 'unconstrained' | 'class_rule_v1' | 'seasonal_naive'

export type SelectionEval = {
  nested_scaled_pinball: Partial<Record<SelectionPolicy, number>> & Record<string, number>
  share_unconstrained_best_differs: number | null
  n_series: number
}

/** observed_* = share of actuals <= Pq; mid_* = randomised-PIT coverage (ties count half). */
export type CalibrationPoint = {
  q: number
  nominal: number
  adjusted: boolean
  observed_before: number | null
  observed_after: number | null
  mid_before?: number | null
  mid_after?: number | null
}

export type CalibrationOut = {
  overall: CalibrationPoint[]
  by_class: Record<string, CalibrationPoint[]> // SMOOTH | INTERMITTENT | ERRATIC | LUMPY
  by_lead: { lead: number; p10: number | null; p90: number | null }[] // lead days 1..14
}

export type BacktestMetrics = {
  pinball_p10: number | null
  pinball_p50: number | null
  pinball_p90: number | null
  pinball_mean: number | null
  scaled_pinball: number | null
  crps: number | null
  coverage_p10: number | null
  coverage_p50: number | null
  coverage_p90: number | null
  mase: number | null
  wape: number | null
  fva_pct: number | null
  naive_pinball: number | null
}

export type BacktestCandidate = {
  model: string // ets | ses | ma | naive | croston | tsb
  name: string
  eligible: boolean
  selected: boolean
  rank: number
  pinball_mean: number | null
  crps: number | null
  mase: number | null
  coverage_p10: number | null
  coverage_p90: number | null
}

/** One rolling-origin fold: calibrated bands of the selected model + the seasonal-naive point forecast. */
export type BacktestFold = {
  origin: string
  dates: string[]
  actual: number[]
  p10: number[]
  p50: number[]
  p90: number[]
  naive: number[]
}

/** One item of GET /models/eval (= backtest without folds). */
export type SeriesEval = {
  facility: FacilityRef
  medicine: MedicineRef
  run_id: string
  demand_class: string
  selected_model: string
  selected_model_name: string
  metrics: BacktestMetrics
  before_calibration: Partial<BacktestMetrics>
  mid_coverage: { p10: number | null; p50: number | null; p90: number | null }
  best_unconstrained: string | null
  /** Diebold-Mariano test vs seasonal naive; indicative (roughly a 10 % test). */
  dm_vs_naive: { stat: number | null; p_value: number | null } | null
  nested_scaled_pinball: Partial<Record<SelectionPolicy, number>> & Record<string, number>
  band_offsets: { base_p10: number; base_p90: number; conformal_p10: number; conformal_p90: number } & Record<
    string,
    number
  >
  candidates: BacktestCandidate[]
}

export type BacktestOut = SeriesEval & {
  folds: BacktestFold[]
  horizon_days: number
  n_points: number
  calibration_class: string
}

export type ModelsEvalOut = { run_id: string | null; total: number; items: SeriesEval[] }
