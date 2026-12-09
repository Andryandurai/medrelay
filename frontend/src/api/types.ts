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
  spike_eval: { precision: number | null; recall: number | null; n_events: number; n_signals: number } | null
  signals: ModelSignal[]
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

export type ImpactOut = {
  days: number
  seed: number
  label: string // "Simulated outcome on simulated data"
  policies: { key: ImpactPolicyKey; name: string; kpis: ImpactKpis }[]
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
