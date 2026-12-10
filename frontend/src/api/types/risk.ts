// Stockout risk and expiry.
import type { FacilityRef, Level, MedicineRef } from './common'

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
