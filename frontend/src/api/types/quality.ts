// Data quality: issues and per-facility trust scores.
import type { FacilityRef, MedicineRef } from './common'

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

export type QualitySummary = {
  run_id: string | null
  total: number
  by_kind: Record<string, number>
  by_severity: Record<string, number>
  facilities: {
    facility: FacilityRef
    trust_score: number
    issues: number
    by_severity: Record<QualitySeverity, number>
  }[]
  trust_formula: string
}
