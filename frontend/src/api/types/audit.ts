// Audit log and the hash-chained audit trail: verification, chain entries, and checkpoints.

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

/** One problem row of GET /audit/verify (built by verify_chain in backend/app/services/audit.py). */
export type AuditProblem = { audit_id: number; kind: string; detail: string; range?: [number, number] }

export type AuditReceipt = { head_id: number; head_hash: string; mac: string }

export type AuditVerifyOut = {
  ok: boolean
  checked: number
  audit_rows: number
  unchained_tail: number
  first_bad_id: number | null
  /** ROW_ALTERED | ROW_DELETED | CHECKPOINT_FORGED | CHECKPOINT_MISMATCH | RECEIPT_MISMATCH | RECEIPT_FORGED ... */
  first_bad_kind: string | null
  problems: AuditProblem[]
  problems_total: number
  head_id: number | null
  head_hash: string | null
  algorithm: string
  genesis: string
  verified_at: string
  duration_ms: number
  backfilled: number
  checkpoints?: { count: number; valid: number; last_verified_head_id: number | null }
  checkpoint_algorithm?: string
  receipt: { head_id: number; signature_valid: boolean; matches_chain: boolean } | null
}

export type AuditChainEntry = {
  audit_id: number
  algorithm: string
  prev_hash: string
  hash: string
  canonical_payload: string
  recomputed_hash: string
  matches: boolean
}

/** POST /audit/checkpoint: keep it OUTSIDE MedRelay as a receipt. */
export type AuditCheckpointOut = AuditReceipt & { checkpoint_id: number; algorithm: string }
