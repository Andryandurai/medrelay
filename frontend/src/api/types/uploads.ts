// CSV uploads: validation reports, apply results, and the validator evaluation.

export type UploadKind = 'stock_count' | 'consumption'
export type UploadStatus = 'VALIDATED' | 'REJECTED' | 'APPLYING' | 'APPLIED'

export type UploadIssue = { code: string; field?: string; message: string }

export type UploadOut = {
  id: number
  kind: UploadKind
  filename: string
  status: UploadStatus | string
  uploaded_by: number | null
  uploaded_by_name: string | null
  created_at: string | null
  rows_total: number
  rows_ok: number
  rows_error: number
  rows_warning: number
  applicable: boolean
  sim_date: string | null
  summary: Record<string, unknown>
  by_code: Record<string, number>
  file_errors: UploadIssue[]
  applied: Record<string, unknown> | null
  same_file_as: { id: number; status: string } | null
}

export type UploadRowEffect = {
  action: string // ADJUST | NEW_BATCH | CONSUMPTION ...
  batch_ids?: number[]
  allocation?: { batch_id: number; delta: number }[]
  system_qty_at_count?: number
  current_qty?: number
  earlier_counts_posted_since?: number
  variance?: number
  new_qty?: number
  value_inr?: number
} & Record<string, unknown>

export type UploadRow = {
  row: number
  status: 'OK' | 'WARNING' | 'ERROR'
  errors?: UploadIssue[]
  warnings?: UploadIssue[]
  effect: UploadRowEffect | null
}

/** POST /uploads/{kind} and GET /uploads/{id}: the full validation report (dry run). */
export type UploadReport = UploadOut & {
  file: Record<string, unknown>
  file_warnings: UploadIssue[]
  rows: UploadRow[]
}

export type UploadApplyOut = {
  upload: UploadOut
  applied: Record<string, unknown>
  run: { id: string; status: string; duration_ms: number | null } | null
}

export type UploadEvaluation = {
  sim_date: string
  rng_stream: string
  stock_count: {
    clean_rows: number
    clean_rows_with_error: number
    clean_rows_with_warning: number
    false_error_rate: number | null
    false_warning_rate: number | null
    rules: {
      code: string
      severity: 'error' | 'warning'
      injected: number
      detected: number
      recall: number | null
      rows_with_other_codes: number
    }[]
    macro_recall: number | null
  }
  consumption_outlier: {
    rule: string
    threshold: number
    real_days_scored: number
    real_days_flagged: number
    flag_rate_on_real_days: number | null
    note: string
    injected_spikes: Record<string, unknown>
    threshold_sweep: {
      threshold: number
      flag_rate_on_real_days: number | null
      detection: Record<string, number | null>
    }[]
  }
}
