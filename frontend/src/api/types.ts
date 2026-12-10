// Types mirroring docs/API.md (the /api/v1 contract). Keep in sync with that file; do not invent fields.
// Dates are ISO `YYYY-MM-DD` SIMULATED dates; money is INR (simulated).

export type Level = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW'
export const LEVELS: Level[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW']

export type Role = 'ADMIN' | 'OFFICER' | 'PHARMACIST' | 'WAREHOUSE' | 'AUDITOR'

export type Permission =
  | 'proposal:approve'
  | 'proposal:approve_any'
  | 'proposal:reject'
  | 'proposal:edit'
  | 'proposal:create'
  | 'transfer:dispatch'
  | 'transfer:receive'
  | 'procurement:manage'
  | 'engine:recompute'
  | 'sim:control'
  | 'impact:run'
  | 'audit:read'
  | 'settings:manage'
  | 'briefing:read'
  | 'medicine:edit'
  | 'upload:manage'

export type FacilityRef = { id: number; code: string; name: string; label: string | null } // label "A"/"B"/"C"

export type MedicineRef = {
  id: number
  code: string
  name: string
  display_name: string // e.g. "Medicine X · Amoxicillin 500 mg"
  label: string | null
  ved_class: 'V' | 'E' | 'D'
  cold_chain: boolean
  unit: string
}

// ----------------------------- Foundation -----------------------------
export type HealthOut = {
  status: 'ok'
  version: string
  sim_date: string
  demo_mode: boolean
  llm_enabled: boolean
  routers: string[]
  routers_failed: Record<string, string>
}

export type User = {
  id: number
  email: string
  name: string
  title: string
  role: Role
  facility_id: number | null
  facility_name: string | null
  facility_label: string | null
  scope: 'NETWORK' | 'FACILITY'
  permissions: string[]
}

export type LoginIn = { email: string; password: string }
export type LoginOut = { access_token: string; token_type: 'bearer'; user: User }

export type DemoAccount = {
  email: string
  name: string
  role: Role
  title: string
  description: string
  facility_name: string | null
  password: string
  available: boolean
}

export type EngineStep = {
  name: string
  status: 'ok' | 'error' | 'skipped'
  ms: number
  summary: Record<string, unknown>
  error: string | null
}

export type EngineRun = {
  id: string
  sim_date: string
  trigger: string
  status: 'RUNNING' | 'OK' | 'PARTIAL' | 'FAILED'
  started_at: string
  finished_at: string | null
  duration_ms: number | null
  engine_version: string
  steps: EngineStep[]
}

export type SettingsOut = { params: Record<string, number>; defaults: Record<string, number> }
export type SettingsIn = Partial<Record<string, number>>

// ----------------------------- Simulation -----------------------------
export type FacilityType = 'WAREHOUSE' | 'DISTRICT_HOSPITAL' | 'CHC' | 'PHC'

export type FacilitySummary = FacilityRef & {
  type: FacilityType
  block: string | null
  lat: number
  lon: number
  has_cold_chain: boolean
  fridge_online: boolean
  last_data_update: string | null
  freshness_days: number | null
  freshness: 'OK' | 'STALE'
  risk_counts: Record<Level, number>
  worst_level: Level | null
  value_at_risk_inr: number
}

export type Batch = { id: number; lot_no: string; expiry_date: string; qty_on_hand: number; days_to_expiry: number }

export type InventoryRow = {
  facility: FacilityRef
  medicine: MedicineRef
  on_hand: number
  batches: Batch[]
  daily_p50: number | null
  days_of_cover: number | null
  lead_time_days: number
  risk_level: Level | null
  idle: boolean
}

export type FacilityDetail = FacilitySummary & { inventory: InventoryRow[] }

export type Medicine = MedicineRef & {
  generic_name: string
  strength: string
  dosage_form: string
  nlem_section: string
  level: string
  abc_class: string
  unit_cost_inr: number
  pack_size: number
  min_remaining_shelf_days: number
  therapeutic_group: string
}

export type MedicinePatch = { ved_class: 'V' | 'E' | 'D' }

export type AvailabilityRow = {
  facility: FacilityRef
  shareable_units: number
  on_hand: number
  distance_km: number
  travel_minutes: number
  earliest_expiry: string | null
  cold_chain_ok: boolean
}

export type ScenarioKey = 'fever_outbreak' | 'supplier_delay' | 'flood' | 'cold_chain_failure' | 'data_gap'

export type Scenario = { key: ScenarioKey | string; name: string; description: string; active: boolean }

export type SimStateOut = {
  current_sim_date: string
  seed: number
  scenario0_loaded: boolean
  active_scenarios: string[]
  latest_run_id: string | null
  demo_mode: boolean
  llm_enabled: boolean
  scenarios: Scenario[]
}

export type SimEvent = { date: string; type: string; message: string } // STOCKOUT, RECEIPT, EXPIRY_WRITEOFF, TRANSFER_RECEIVED, ...

export type SimAdvanceOut = { state: SimStateOut; run: EngineRun; events: SimEvent[] }
export type SimScenarioOut = { state: SimStateOut; run: EngineRun }

// ------------------------------ Engines I ------------------------------
export type RiskRow = {
  id: number
  run_id: string
  facility: FacilityRef
  medicine: MedicineRef
  on_hand: number
  incoming_qty: number
  daily_p50: number
  days_of_cover: number | null
  lead_time_days: number
  p_stockout_7d: number
  p_stockout_14d: number
  p_stockout_30d: number
  days_p10: number | null // null = no stockout within 60 days
  days_p50: number | null
  days_p90: number | null
  stockout_date_p50: string | null
  level: Level
  sort_score: number
}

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

export type ExpiryAction = 'NONE' | 'USE_FIRST' | 'TRANSFER' | 'RETURN' | 'WRITE_OFF'

export type ExpiryRow = {
  id: number
  batch_id: number
  lot_no: string
  facility: FacilityRef
  medicine: MedicineRef
  expiry_date: string
  days_to_expiry: number
  qty_on_hand: number
  expected_consumed_before_expiry: number
  units_at_risk: number
  value_at_risk_inr: number
  action: ExpiryAction
  expiry_week: string // ISO Monday of expiry week
}

export type ExpiryOut = {
  horizon_days: number
  total_units_at_risk: number
  total_value_at_risk_inr: number
  value_at_risk_30d_inr: number
  items: ExpiryRow[]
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
  // depth/forecast (additive; absent on old runs)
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
    | ({ precision: number | null; recall: number | null; n_events: number; n_signals: number } & Record<string, unknown>)
    | null
  signals: ModelSignal[]
  // depth/forecast (docs/depth/forecast.md section 5); optional so older payloads still type-check
  mean_pinball?: number | null
  mean_pinball_before?: number | null
  mean_scaled_pinball?: number | null
  mean_crps?: number | null
  fva?: FvaSummary | null
  model_selection?: Record<string, number>
  selection_eval?: SelectionEval | null
  calibration?: CalibrationOut | null
}

// ------------------------------ Engines II ------------------------------
export type Check = {
  key: string
  label: string
  passed: boolean
  detail: string
  values: Record<string, number | string | boolean>
}

export type CheckOut = { checks: Check[]; all_passed: boolean }

export type ProposalStatus =
  | 'PROPOSED'
  | 'APPROVED'
  | 'DISPATCHED'
  | 'IN_TRANSIT'
  | 'RECEIVED'
  | 'CLOSED'
  | 'REJECTED'
  | 'CANCELLED'
  | 'EXPIRED_PROPOSAL'
  | 'SUPERSEDED'

export type ProposalAction = 'approve' | 'reject' | 'edit' | 'dispatch' | 'receive'

export type GeoFacilityRef = FacilityRef & { lat: number; lon: number }

export type Proposal = {
  id: number
  run_id: string | null
  medicine: MedicineRef
  from_facility: GeoFacilityRef
  to_facility: GeoFacilityRef
  batch: { id: number; lot_no: string; expiry_date: string; days_to_expiry: number } | null
  qty: number
  packs: number
  status: ProposalStatus
  score: number
  value_inr: number
  waste_avoided_inr: number
  shortfall_covered_units: number
  distance_km: number
  travel_minutes: number
  constraint_checks: Check[]
  all_passed: boolean
  solver: 'CP-SAT' | 'GREEDY' | 'USER' | null
  source: 'ENGINE' | 'USER'
  receiver_level: Level | null
  requires_admin: boolean // value_inr > officer threshold
  /** depth/optim: present on GET /proposals/{id} (not on list rows). */
  alternatives?: ProposalAlternative[]
  created_by_name: string | null
  approved_by_name: string | null
  reason: string | null
  created_sim_date: string | null
  approved_sim_date: string | null
  dispatched_sim_date: string | null
  eta_sim_date: string | null
  received_sim_date: string | null
  received_qty: number | null
  mismatch: boolean
  allowed_actions: ProposalAction[] // for the CURRENT user
}

export type ProposalCreateIn = { medicine_id: number; from_facility_id: number; to_facility_id: number; qty: number }

export type ProcurementItem = {
  id: number
  facility: FacilityRef
  medicine: MedicineRef
  qty: number
  packs: number
  reorder_point: number
  max_level: number
  safety_stock: number
  projected_position: number
  mean_daily: number
  lead_time_days: number
  value_inr: number
  priority: number
  abc_class: string
  risk_level: Level | null
  transfer_covered_qty: number
  budget_ok: boolean
  status: 'SUGGESTED' | 'IN_PO'
}

export type ProcurementOut = {
  budget_inr: number
  total_required_inr: number
  funded_inr: number
  unfunded_inr: number
  items: ProcurementItem[]
}

export type PurchaseOrderIn = { suggestion_ids: number[]; budget_inr?: number }

export type PurchaseOrderOut = {
  id: number
  po_number: string
  status: string
  created_sim_date: string
  created_by_name: string | null
  budget_inr: number
  total_inr: number
  lines: { facility: FacilityRef; medicine: MedicineRef; qty: number; packs: number; value_inr: number }[]
  pdf_url: string
}

// ------------------------------- Insights -------------------------------
export type Lang = 'en' | 'ta' | 'hi'
export type SubjectType = 'risk' | 'proposal' | 'expiry' | 'suggestion'

export type ExplanationOut = {
  subject_type: SubjectType
  subject_id: string | number
  run_id: string
  lang: Lang
  text: string
  method: 'TEMPLATE' | 'LLM'
  headline: string
  drivers: { key: string; label: string; value: string; tone: 'risk' | 'good' | 'neutral' }[]
  affected_facilities: FacilityRef[]
  recommended_actions: { type: string; label: string; target_id: string | null }[]
  facts: Record<string, unknown> // raw facts, shown by the "facts" toggle
}

export type BriefingActionType = 'OPEN_PROPOSAL' | 'OPEN_RISK' | 'OPEN_EXPIRY' | 'OPEN_PROCUREMENT'

export type BriefingItem = {
  rank: number
  severity: Level
  title: string
  text: string
  facility: FacilityRef | null
  medicine: MedicineRef | null
  action: { type: BriefingActionType; id: string | null; label: string }
}

export type BriefingOut = {
  sim_date: string
  run_id: string
  lang: Lang
  method: 'TEMPLATE' | 'LLM'
  headline: string
  items: BriefingItem[]
}

export type AlertOut = {
  id: number
  type: string
  severity: Level | string
  facility: FacilityRef | null
  medicine: MedicineRef | null
  message: string
  subject_type: SubjectType | string | null
  subject_id: string | number | null
  created_sim_date: string
  read: boolean
}

export type DashboardKpis = {
  facilities_at_risk: number
  critical_medicines: number
  expiry_value_30d_inr: number
  pending_approvals: number
  units_at_risk_30d: number
  in_transit: number
}

export type DashboardOut = {
  sim_date: string
  run_id: string
  kpis: DashboardKpis
  activity: { ts: string; sim_date: string; kind: 'ENGINE' | 'AUDIT'; text: string }[]
}

export type AuditOut = {
  id: number
  ts: string
  sim_date: string | null
  user_id: number | null
  user_name: string | null
  action: string
  entity: string
  entity_id: string | number | null
  before: unknown
  after: unknown
  reason: string | null
}

// --------------------------- Later (integration) ---------------------------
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
  // depth/impact (docs/depth/impact.md section 5): all optional; replication 0 = `policies`
  replications?: ImpactReplications
  uncertainty?: Partial<Record<ImpactPolicyKey, Partial<Record<ImpactKpiKey, UncertaintyStats>>>>
  /** keys "MEDRELAY_vs_REACTIVE", "MEDRELAY_vs_STATIC_MAXMIN" */
  paired?: Record<string, Partial<Record<ImpactKpiKey, PairedStats>>>
  cost_effectiveness?: Record<string, CostEffectiveness>
  attribution?: ImpactAttribution
  runtime?: { main_s?: number; sensitivity_s?: number; workers?: number } & Record<string, unknown>
  sensitivity?: ImpactSensitivity
}

// ------------------------------ Query params ------------------------------
export type RiskFilters = { level?: Level | ''; facility_id?: number; medicine_id?: number; limit?: number }
export type ExpiryFilters = { horizon?: number; facility_id?: number; medicine_id?: number }
export type InventoryFilters = { facility_id?: number; medicine_id?: number }
export type AvailabilityFilters = { medicine_id?: number; near_facility_id?: number }
export type ProposalFilters = { status?: ProposalStatus | ProposalStatus[] | string; medicine_id?: number; facility_id?: number }
export type ProcurementFilters = { budget_inr?: number; facility_id?: number }
export type AlertFilters = { unread_only?: boolean; limit?: number }
export type AuditFilters = { entity?: string; entity_id?: string | number; user_id?: number; limit?: number }
export type UploadsFilters = { limit?: number; kind?: UploadKind }

// =============================================================================================================
// Depth wave (9 Dec): types for docs/depth/{forecast,signals,optim,copilot,impact,trust}.md. Shapes follow the
// documented responses; loosely structured parts (step summaries, details objects) stay Record<string, unknown>.
// =============================================================================================================

// ------------------------------ forecast ------------------------------
export type FvaSummary = {
  median: number | null
  share_positive: number | null
  n: number
  share_significant: number | null
  share_naive_significant: number | null
}

/** The five nested-evaluation policies (lower scaled pinball is better). */
export type SelectionPolicy = 'class_gated' | 'class_gated_no_margin' | 'unconstrained' | 'class_rule_v1' | 'seasonal_naive'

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
  band_offsets: { base_p10: number; base_p90: number; conformal_p10: number; conformal_p90: number } & Record<string, number>
  candidates: BacktestCandidate[]
}

export type BacktestOut = SeriesEval & {
  folds: BacktestFold[]
  horizon_days: number
  n_points: number
  calibration_class: string
}

export type ModelsEvalOut = { run_id: string | null; total: number; items: SeriesEval[] }
export type ModelsEvalFilters = { facility_id?: number; medicine_id?: number; limit?: number }

// ------------------------------ signals + quality ------------------------------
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

export type SignalsFilters = { kind?: 'SPIKE' | 'OUTBREAK'; since?: string; limit?: number }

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

export type DetectorEvent = { event_id: number; group: string; start: string; detected: boolean; lag_days: number | null }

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

export type QualitySeverity = 'HIGH' | 'MEDIUM' | 'LOW'

export type QualityIssue = {
  id: number
  run_id: string
  kind: string // LARGE_ADJUSTMENT | NEGATIVE_BALANCE | ...
  severity: QualitySeverity
  date: string
  facility: FacilityRef | null
  medicine: MedicineRef | null
  details: Record<string, unknown> // min_balance, issued, balance_before, robust_z, days_of_demand, days_since_update...
}

export type QualityFilters = { severity?: string; facility_id?: number; kind?: string; limit?: number }

export type QualitySummary = {
  run_id: string | null
  total: number
  by_kind: Record<string, number>
  by_severity: Record<string, number>
  facilities: { facility: FacilityRef; trust_score: number; issues: number; by_severity: Record<QualitySeverity, number> }[]
  trust_formula: string
}

// ------------------------------ optim ------------------------------
export type AlternativeReasonKey =
  | 'OWN_RISK'
  | 'SAFETY_STOCK'
  | 'NO_SURPLUS'
  | 'ROUTE_CLOSED'
  | 'DISTANCE'
  | 'COLD_CHAIN'
  | 'SHELF_LIFE'
  | 'USABLE_BEFORE_EXPIRY'
  | 'HIGHER_COST'

/**
 * A donor the optimiser did not choose, and why. Pharmacists get redacted rows (facility/units/reason null,
 * redacted true). HIGHER_COST details: delta_objective, delta_unmet_units, units_given_to_other_receivers, ...
 * A HIGHER_COST row with delta_objective < 0 means "chosen donor not proven best" (show a warning chip).
 */
export type ProposalAlternative = {
  facility: GeoFacilityRef | null
  available_units: number | null
  distance_km: number | null
  reason_key: AlternativeReasonKey | string
  reason: string | null
  details?: Record<string, unknown> | null
  batch_id?: number | null
  run_id?: string | null
  redacted?: boolean
}

export type ObjectiveTerms = {
  total: number
  shortfall: number
  waste: number
  trip_cost: number
  trips: number
  unmet_units: number
  waste_units: number
  trip_count: number
  trip_cost_inr: number
}

export type SolverMedicineStats = {
  medicine_id: number
  medicine: MedicineRef
  ved_class: 'V' | 'E' | 'D'
  cold_chain: boolean
  solver: 'CP-SAT' | 'GREEDY' | string
  status: string // OPTIMAL | FEASIBLE | ...
  solve_ms: number
  variables: number
  constraints: number
  branches?: number
  conflicts?: number
  best_bound?: number
  gap_pct: number | null
  donors: number
  receivers: number
  batches: number
  feasible_pairs: number
  allocations: number
  objective: ObjectiveTerms
  greedy: ObjectiveTerms | null
  improvement_pct: number | null
}

type CpsatVsGreedy = { cpsat: number; greedy: number }

export type SolverStatsOut = {
  run_id: string | null
  sim_date: string | null
  step_status: string | null
  step_ms: number | null
  medicines: SolverMedicineStats[]
  totals: {
    medicines: number
    cpsat_medicines: number
    greedy_medicines: number
    no_feasible_pair_medicines: number
    optimal: number
    variables: number
    constraints: number
    solve_ms: number
    max_gap_pct: number | null
    objective_cpsat: number
    objective_greedy: number
    improvement_pct: number | null
    medicines_improved: number
    medicines_worse: number
    unmet_units: CpsatVsGreedy
    waste_units: CpsatVsGreedy
    trips: CpsatVsGreedy
    trip_cost_inr: CpsatVsGreedy
  } & Record<string, unknown>
  greedy_baseline?: Record<string, unknown>
  alternatives?: { rows: number; resolves: number; estimates: number }
  objective: {
    alpha_shortfall_x_ved: number
    beta_waste: number
    gamma_trip_cost: number
    delta_trips: number
    time_limit_s: number
    ved_weight: Record<'V' | 'E' | 'D', number>
  } & Record<string, unknown>
}

export type RouteFacility = FacilityRef & { lat: number; lon: number } & Record<string, unknown>

export type RouteStopMedicine = {
  transfer_id: number
  medicine: MedicineRef
  qty: number
  cold_chain: boolean
  status: string
}

export type RouteStop = {
  seq: number
  facility: RouteFacility
  action: 'PICKUP' | 'DELIVERY'
  transfer_ids: number[]
  medicines?: RouteStopMedicine[]
  arrive_minute: number
  load_after: number
}

export type RouteVehicle = {
  id: number
  code: string
  cold_chain: boolean
  capacity_units: number
  base: RouteFacility
}

export type VehicleRoute = {
  vehicle: RouteVehicle
  stops: RouteStop[]
  transfers: number
  distance_km: number
  duration_min: number
  cost_inr: number
  max_load: number
  utilisation_pct: number
  shift_used_pct: number
}

export type UnassignedTransfer = {
  transfer_id: number
  reason_key: string
  reason: string
  status: string
  qty: number
  medicine: MedicineRef
  from_facility: FacilityRef
  to_facility: FacilityRef
}

export type RoutingPlanOut = {
  sim_date: string
  include_proposed: boolean
  transfers_considered: number
  vehicles: VehicleRoute[]
  idle_vehicles: (Partial<RouteVehicle> & { code: string })[]
  unassigned: UnassignedTransfer[]
  totals: { vehicles_used: number; transfers: number; distance_km: number; duration_min: number; cost_inr: number }
  /** Savings are against this baseline: one dedicated round trip per transfer (baseline.method says so). */
  baseline: {
    trips: number
    distance_km: number
    duration_min: number
    cost_inr: number
    served_only_by_bundling: number
    method: string
  }
  savings: { km: number; km_pct: number; minutes: number; inr: number; inr_pct: number; trips: number }
  /** status PARTIAL_SUCCESS_LOCAL_OPTIMUM_NOT_REACHED = time cap reached; proved_optimal only up to 4 transfers;
   * heuristic_skipped = true above 40 transfers in auto mode (heuristic_* then absent). */
  solver: {
    status: string
    method: string
    ms: number
    total_ms: number
    proved_optimal?: boolean
    heuristic_skipped?: boolean
    heuristic_cost_inr?: number
    heuristic_dropped?: number
    ortools_cost_inr?: number
    exact_cost_inr?: number
    plan_cost_inr?: number
  } & Record<string, unknown>
  cost_model: { fixed_inr: number; per_km_inr: number; r2: number; fitted_on_routes: number; method: string }
  params: Record<string, number | string>
}

// ------------------------------ copilot ------------------------------
export type CopilotLang = 'en' | 'ta'
export type CopilotAskIn = { question: string; lang: CopilotLang }

export type CopilotCardType = 'risk' | 'proposal' | 'availability' | 'expiry' | 'procurement' | 'briefing'

export type CopilotCard = {
  type: CopilotCardType | string
  title: string
  fields: { label: string; value: string }[]
  /** In-app route, e.g. /medicine/2/3, /redistribution?proposal=3, /availability?medicine=3&near=2 */
  link: string | null
}

export type CopilotToolCall = {
  name: string
  args: Record<string, unknown>
  n_results: number
  ms: number
  denied?: 'scope' | 'permission' | string
}

export type CopilotEntityMatch = {
  id: number
  code: string
  name: string
  label: string | null
  match: string
  score: number
  role?: string | null
}

export type CopilotEntities = {
  facilities: CopilotEntityMatch[]
  medicines: CopilotEntityMatch[]
  ambiguous: unknown[]
  level: string | null
  horizon_days: number | null
  budget_inr: number | null
  statuses: string[] | null
  ids: Record<string, unknown>
  own_facility: boolean
}

export type CopilotAnswer = {
  question: string
  lang: CopilotLang
  intent: string
  confidence: number
  alternatives: { intent: string; confidence?: number; score?: number }[] | unknown[]
  entities: CopilotEntities
  method: 'RULES' | 'LLM'
  text: string
  cards: CopilotCard[]
  tools_used: CopilotToolCall[]
  suggestions: string[]
  guard: { ok: boolean; numbers: string[]; unknown: string[] }
  /** error 'clinical' = AI answer withheld (clinical content); rules answer shown. */
  llm: { attempted: boolean; error?: string | null } & Record<string, unknown>
  sim_date: string
  run_id: string | null
  data: 'SIMULATED' | string
  ms: number
}

export type CopilotExamples = {
  role: Role
  lang: CopilotLang
  examples: string[]
  from_your_data: string[]
  by_role: Partial<Record<Role, string[]>>
}

// ------------------------------ impact + what-if ------------------------------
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

// ------------------------------ trust: audit chain ------------------------------
export type AuditProblem = { id?: number; kind: string; message?: string; range?: [number, number] } & Record<string, unknown>

export type AuditReceipt = { head_id: number; head_hash: string; mac: string }

export type AuditVerifyOut = {
  ok: boolean
  checked: number
  audit_rows: number
  unchained_tail: number
  first_bad_id: number | null
  /** ROW_ALTERED | ROW_DELETED | CHECKPOINT_FORGED | CHECKPOINT_MISMATCH | RECEIPT_MISMATCH | RECEIPT_FORGED ... */
  first_bad_kind: string | null
  problems: AuditProblem[]
  problems_total: number
  head_id: number | null
  head_hash: string | null
  algorithm: string
  genesis: string
  verified_at: string
  duration_ms: number
  backfilled: number
  checkpoints?: { count: number; valid: number; last_verified_head_id: number | null }
  checkpoint_algorithm?: string
  receipt: { head_id: number; signature_valid: boolean; matches_chain: boolean } | null
}

export type AuditChainEntry = {
  audit_id: number
  algorithm: string
  prev_hash: string
  hash: string
  canonical_payload: string
  recomputed_hash: string
  matches: boolean
}

/** POST /audit/checkpoint: keep it OUTSIDE MedRelay as a receipt. */
export type AuditCheckpointOut = AuditReceipt & { checkpoint_id: number; algorithm: string }

// ------------------------------ trust: uploads ------------------------------
export type UploadKind = 'stock_count' | 'consumption'
export type UploadStatus = 'VALIDATED' | 'REJECTED' | 'APPLYING' | 'APPLIED'

export type UploadIssue = { code: string; field?: string; message: string }

export type UploadOut = {
  id: number
  kind: UploadKind
  filename: string
  status: UploadStatus | string
  uploaded_by: number | null
  uploaded_by_name: string | null
  created_at: string | null
  rows_total: number
  rows_ok: number
  rows_error: number
  rows_warning: number
  applicable: boolean
  sim_date: string | null
  summary: Record<string, unknown>
  by_code: Record<string, number>
  file_errors: UploadIssue[]
  applied: Record<string, unknown> | null
  same_file_as: { id: number; status: string } | null
}

export type UploadRowEffect = {
  action: string // ADJUST | NEW_BATCH | CONSUMPTION ...
  batch_ids?: number[]
  allocation?: { batch_id: number; delta: number }[]
  system_qty_at_count?: number
  current_qty?: number
  earlier_counts_posted_since?: number
  variance?: number
  new_qty?: number
  value_inr?: number
} & Record<string, unknown>

export type UploadRow = {
  row: number
  status: 'OK' | 'WARNING' | 'ERROR'
  errors?: UploadIssue[]
  warnings?: UploadIssue[]
  effect: UploadRowEffect | null
}

/** POST /uploads/{kind} and GET /uploads/{id}: the full validation report (dry run). */
export type UploadReport = UploadOut & { file: Record<string, unknown>; file_warnings: UploadIssue[]; rows: UploadRow[] }

export type UploadApplyOut = {
  upload: UploadOut
  applied: Record<string, unknown>
  run: { id: string; status: string; duration_ms: number | null } | null
}

export type UploadEvaluation = {
  sim_date: string
  rng_stream: string
  stock_count: {
    clean_rows: number
    clean_rows_with_error: number
    clean_rows_with_warning: number
    false_error_rate: number | null
    false_warning_rate: number | null
    rules: { code: string; severity: 'error' | 'warning'; injected: number; detected: number; recall: number | null; rows_with_other_codes: number }[]
    macro_recall: number | null
  }
  consumption_outlier: {
    rule: string
    threshold: number
    real_days_scored: number
    real_days_flagged: number
    flag_rate_on_real_days: number | null
    note: string
    injected_spikes: Record<string, unknown>
    threshold_sweep: { threshold: number; flag_rate_on_real_days: number | null; detection: Record<string, number | null> }[]
  }
}

// ------------------------------ trust: provenance (/trace) ------------------------------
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
  backtest: { mase: number | null; wape: number | null; p90_coverage: number | null; naive_mase: number | null; beats_naive: boolean | null }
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
        at_run: { batch_id: number; expiry_date: string; qty_on_hand: number; expected_consumed_before_expiry: number | null; units_at_risk: number | null; action: string | null }[]
        current: { batch_id: number; lot_no: string; expiry_date: string; qty_on_hand: number }[]
        note: string
      }
      incoming_shipments: { id: number; qty: number; expected_date: string; source: string; ref_id: number | string | null }[]
      last_data_update: string | null
      rng_stream: string | null
      stock_check: { on_hand_at_run: number | null; incoming_at_run: number | null; usable_on_hand_now: number; changed_since_run: boolean | null }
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
  explanation_method: { method: 'TEMPLATE' | 'LLM' | 'NUMERIC' | null; llm_enabled: boolean; stored_methods?: string[]; rule?: string }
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

// ------------------------------ trust: methodology ------------------------------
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
