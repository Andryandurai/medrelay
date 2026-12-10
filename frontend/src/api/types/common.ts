// Shared primitives: risk levels, roles, permissions, and facility and medicine references.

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
