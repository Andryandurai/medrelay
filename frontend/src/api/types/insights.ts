// Insights: explanations, briefings, alerts, and the dashboard.
import type { FacilityRef, Level, MedicineRef } from './common'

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
