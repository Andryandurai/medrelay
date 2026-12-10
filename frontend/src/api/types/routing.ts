// Trip plan: multi-stop vehicle routes for approved transfers.
import type { FacilityRef, MedicineRef } from './common'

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
