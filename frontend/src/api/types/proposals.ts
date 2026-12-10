// Transfer proposals: constraint checks, lifecycle, alternatives considered, and solver statistics.
import type { FacilityRef, Level, MedicineRef } from './common'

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
  /** Optimiser details: present on GET /proposals/{id} (not on list rows). */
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
