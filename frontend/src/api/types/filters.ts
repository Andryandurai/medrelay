// Query-string filters of the list endpoints.
import type { Level } from './common'
import type { ProposalStatus } from './proposals'
import type { UploadKind } from './uploads'

export type RiskFilters = { level?: Level | ''; facility_id?: number; medicine_id?: number; limit?: number }
export type ExpiryFilters = { horizon?: number; facility_id?: number; medicine_id?: number }
export type InventoryFilters = { facility_id?: number; medicine_id?: number }
export type AvailabilityFilters = { medicine_id?: number; near_facility_id?: number }
export type ProposalFilters = {
  status?: ProposalStatus | ProposalStatus[] | string
  medicine_id?: number
  facility_id?: number
}
export type ProcurementFilters = { budget_inr?: number; facility_id?: number }
export type AlertFilters = { unread_only?: boolean; limit?: number }
export type AuditFilters = { entity?: string; entity_id?: string | number; user_id?: number; limit?: number }
export type UploadsFilters = { limit?: number; kind?: UploadKind }
export type ModelsEvalFilters = { facility_id?: number; medicine_id?: number; limit?: number }
export type SignalsFilters = { kind?: 'SPIKE' | 'OUTBREAK'; since?: string; limit?: number }
export type QualityFilters = { severity?: string; facility_id?: number; kind?: string; limit?: number }
