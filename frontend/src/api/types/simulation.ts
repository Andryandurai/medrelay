// Network and simulation: facilities, medicines, stock, availability, and the simulation clock and scenarios.
import type { FacilityRef, Level, MedicineRef } from './common'
import type { EngineRun } from './system'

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
