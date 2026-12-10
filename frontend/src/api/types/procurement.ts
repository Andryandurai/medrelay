// Procurement suggestions and purchase orders.
import type { FacilityRef, Level, MedicineRef } from './common'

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
