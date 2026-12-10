// Impact replay (policies, replications, attribution, sensitivity) and the what-if risk view.
import type { FacilityRef, Level, MedicineRef } from './common'
import type { BandPoint } from './forecast'

export type ImpactPolicyKey = 'REACTIVE' | 'STATIC_MAXMIN' | 'MEDRELAY'

export type ImpactKpis = {
  stockout_days: number
  unmet_units: number
  units_expired: number
  value_wasted_inr: number
  transfers: number
  transport_cost_inr: number
  service_level: number
}

export type ImpactPolicy = {
  key: ImpactPolicyKey
  name: string
  kpis: ImpactKpis
  details?: { demand_units?: number; units_transferred?: number; trips?: number } & Record<string, unknown>
  series?: { date: string; stockout_series_count: number; stock_value_inr: number }[]
}

export type ImpactOut = {
  days: number
  seed: number
  label: string // "Simulated outcome on simulated data"
  policies: ImpactPolicy[]
  start_date?: string
  end_date?: string
  notes?: string[]
  // uncertainty and attribution (docs/engines/impact.md section 5): all optional; replication 0 = `policies`
  replications?: ImpactReplications
  uncertainty?: Partial<Record<ImpactPolicyKey, Partial<Record<ImpactKpiKey, UncertaintyStats>>>>
  /** keys "MEDRELAY_vs_REACTIVE", "MEDRELAY_vs_STATIC_MAXMIN" */
  paired?: Record<string, Partial<Record<ImpactKpiKey, PairedStats>>>
  cost_effectiveness?: Record<string, CostEffectiveness>
  attribution?: ImpactAttribution
  runtime?: { main_s?: number; sensitivity_s?: number; workers?: number } & Record<string, unknown>
  sensitivity?: ImpactSensitivity
}

export type ImpactKpiKey = keyof ImpactKpis

export type ImpactRunParams = {
  /** 7..180 (default 90). */
  days?: number
  /** 1..50. Pass it explicitly: 1 is a fast first view (~1 s); 20 takes ~7-45 s on the first call, then cached. */
  replications: number
  /** Adds the tornado (sensitivity) rows: ~20-40 s. */
  sensitivity?: boolean
}

export type UncertaintyStats = {
  mean: number
  std: number
  p05: number
  p50: number
  p95: number
  min: number
  max: number
  mean_ci95_low: number
  mean_ci95_high: number
}

export type PairedStats = {
  diff_mean: number
  diff_std: number
  ci95_low: number
  ci95_high: number
  p05: number
  p95: number
  win_share: number
  tie_share: number
  loss_share: number
  sign_test_p: number | null
  crn_variance_reduction?: number | null
}

export type ImpactReplications = {
  count: number
  method: string
  values: Partial<Record<ImpactPolicyKey, Partial<Record<ImpactKpiKey, number[]>>>>
}

export type RatioEstimate = { estimate: number | null; ci95_low: number | null; ci95_high: number | null }

export type CostEffectiveness = {
  stockout_days_avoided?: Partial<UncertaintyStats> & Record<string, number>
  unmet_units_avoided?: Partial<UncertaintyStats> & Record<string, number>
  incremental_transport_inr?: Partial<UncertaintyStats> & Record<string, number>
  waste_inr_avoided?: Partial<UncertaintyStats> & Record<string, number>
  net_cost_inr?: Partial<UncertaintyStats> & Record<string, number>
  inr_per_stockout_day_avoided?: RatioEstimate
  net_inr_per_stockout_day_avoided?: RatioEstimate
  inr_per_unmet_unit_avoided?: RatioEstimate
  method?: string
}

export type AttributionKpi = {
  total?: Partial<PairedStats>
  forecasting?: Partial<PairedStats>
  transfers?: Partial<PairedStats>
  share_forecasting?: number | null
  share_transfers?: number | null
}

export type ImpactAttribution = {
  method: string
  ablation_policy: { key: string; name: string; uncertainty?: Partial<Record<ImpactKpiKey, Partial<UncertaintyStats>>> }
  stockout_days?: AttributionKpi
  unmet_units?: AttributionKpi
  units_expired?: AttributionKpi
  value_wasted_inr?: AttributionKpi
}

export type SensitivityEnd = {
  value: number
  medrelay_stockout_days: number
  reactive_stockout_days: number
  gap_stockout_days: number
  delta_medrelay_stockout_days: number
  delta_gap_stockout_days: number
  medrelay_service_level?: number
  medrelay_transport_cost_inr?: number
}

export type SensitivityRow = {
  parameter: string
  label: string
  unit: string
  baseline_value: number
  low: SensitivityEnd
  high: SensitivityEnd
  swing_medrelay_stockout_days: number
  swing_gap_stockout_days: number
}

export type ImpactSensitivity = {
  replications: number
  method: string
  baseline: { medrelay_stockout_days: number; reactive_stockout_days: number; gap_stockout_days: number }
  rows: SensitivityRow[]
  ranking_medrelay: string[]
  ranking_gap: string[]
}

export type WhatIfParams = {
  facility_id: number
  medicine_id: number
  /** 0..5 (default 1). */
  demand_mult?: number
  /** (0, 180]; default = the engine's lead time for the series. */
  lead_time_days?: number
  on_hand_delta?: number
  incoming_delta?: number
}

export type WhatIfState = {
  on_hand: number
  incoming_qty: number
  daily_p50: number
  days_of_cover: number | null
  lead_time_days?: number
  p_stockout_7d: number
  p_stockout_14d: number
  p_stockout_30d: number
  days_p10: number | null
  days_p50: number | null
  days_p90: number | null
  stockout_date_p50?: string | null
  level: Level
  sort_score: number
  projected_stock?: BandPoint[]
}

export type WhatIfOut = {
  label: string // "What-if on simulated data (stock planning support, not a prediction and not clinical advice)"
  run_id: string
  sim_date: string
  facility: FacilityRef
  medicine: MedicineRef
  inputs: {
    demand_mult: number
    lead_time_days: number
    baseline_lead_time_days: number
    on_hand_delta: number
    incoming_delta: number
    incoming_delta_date: string | null
    paths: number
    horizon_days: number
  }
  baseline: WhatIfState
  scenario: WhatIfState
  delta: Record<string, number | string>
  units_for_target: { target: string; baseline_extra_units: number | null; scenario_extra_units: number | null }
  stored: Partial<WhatIfState> | null
  method: string
}
