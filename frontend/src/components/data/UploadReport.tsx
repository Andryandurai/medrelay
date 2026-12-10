// UploadReportView: the validation report of one CSV upload (POST /uploads/{kind} or GET /uploads/{id}): status,
// summary tiles, findings by rule, file problems, the per-row errors/warnings table (filterable, downloadable as CSV)
// and the Apply action (upload:manage; POST /uploads/{id}/apply, optional recompute). A 409 on apply is shown as a
// calm "not applied" note: the hook refreshes ['uploads'], so the report below re-renders with the new status.
import { Fragment, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Check, CircleCheck, CircleX, Download, FileWarning, Info, Play, TriangleAlert, X } from 'lucide-react'
import { isApiError, errorMessage } from '@/api/client'
import { useApplyUpload } from '@/api/hooks'
import type { UploadApplyOut, UploadIssue, UploadReport, UploadRow } from '@/api/types'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { toast } from '@/components/ui/toast'
import { DASH, formatDate, formatDateTime, formatINR, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'
import { csvCell, num, saveText, shortHash } from './MethodNotes'
import { utcTs } from './time'
import './i18n'

type Row = UploadRow & { raw?: Record<string, string> }
type Filter = 'all' | 'ERROR' | 'WARNING' | 'OK'
const PAGE = 100
/** Stable fallback for a report without rows, so the memos below do not recompute on every render. */
const NO_ROWS: Row[] = []
const ACTIONS = ['ADJUST', 'NEW_BATCH', 'NO_CHANGE', 'IGNORED_DUPLICATE', 'INSERT', 'REPLACE']

/** A unit count with a "+" on gains: 12 -> "+12", -3 -> "-3"; null -> a dash. */
function signedCount(n: number | null): string {
  if (n === null) return DASH
  return `${n > 0 ? '+' : ''}${formatNumber(n)}`
}

export function StatusChip({
  status,
  applicable,
  rowsError,
}: {
  status: string
  applicable: boolean
  rowsError: number
}) {
  const { t } = useTranslation()
  if (status === 'APPLIED')
    return (
      <Badge tone="brand">
        <Check className="size-3.5" aria-hidden />
        {t('dataTrust.report.status.APPLIED')}
      </Badge>
    )
  if (status === 'REJECTED')
    return (
      <Badge tone="outline">
        <FileWarning className="size-3.5" aria-hidden />
        {t('dataTrust.report.status.REJECTED')}
      </Badge>
    )
  if (status === 'APPLYING') return <Badge tone="neutral">{t('dataTrust.report.status.APPLYING')}</Badge>
  if (applicable)
    return (
      <Badge tone="brand">
        <CircleCheck className="size-3.5" aria-hidden />
        {t('dataTrust.report.applicable')}
      </Badge>
    )
  return (
    <Badge tone="outline">
      <CircleX className="size-3.5" aria-hidden />
      {t('dataTrust.report.hasErrors', { count: rowsError })}
    </Badge>
  )
}

function RowStatus({ status }: { status: Row['status'] }) {
  const { t } = useTranslation()
  if (status === 'ERROR')
    return (
      <Badge tone="critical">
        <X className="size-3.5" aria-hidden />
        {t('dataTrust.report.filter.ERROR_one')}
      </Badge>
    )
  if (status === 'WARNING')
    return (
      <Badge tone="outline">
        <TriangleAlert className="size-3.5" aria-hidden />
        {t('dataTrust.report.filter.WARNING_one')}
      </Badge>
    )
  return (
    <Badge tone="neutral">
      <Check className="size-3.5" aria-hidden />
      {t('dataTrust.report.filter.OK')}
    </Badge>
  )
}

function Tile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="min-w-0 rounded-lg bg-surface-2/70 px-3 py-2">
      <dt className="text-xs text-subtle">{label}</dt>
      <dd className="text-metric-sm text-ink tabular-nums">{value}</dd>
      {hint && <dd className="text-xs text-muted">{hint}</dd>}
    </div>
  )
}

function IssueLine({ issue, tone }: { issue: UploadIssue; tone: 'error' | 'warning' }) {
  return (
    <li className="flex flex-wrap items-baseline gap-x-1.5">
      <code
        className={cn(
          'rounded px-1 font-mono text-[11px] font-semibold',
          tone === 'error' ? 'bg-critical-soft text-critical-fg' : 'bg-surface-2 text-muted',
        )}
      >
        {issue.code}
      </code>
      <span className="text-muted">{issue.message}</span>
    </li>
  )
}

/** The raw row as uploaded ("DH-01 · PCM500 · PCM5-2610-0318 · …"); wraps only between fields. */
function RecordCell({ kind, raw }: { kind: string; raw: Record<string, string> | undefined }) {
  if (!raw) return <span className="text-subtle">{DASH}</span>
  const parts =
    kind === 'stock_count'
      ? [raw.facility_code, raw.medicine_code, raw.lot_no, raw.expiry_date, raw.counted_qty, raw.count_date]
      : [raw.facility_code, raw.medicine_code, raw.date, raw.qty_issued, raw.unmet_qty]
  return (
    <>
      {parts.map((p, i) => (
        <Fragment key={i}>
          {i > 0 && ' '}
          <span className="whitespace-nowrap">
            {i > 0 && <span className="pr-1 text-subtle">·</span>}
            {p === undefined || p === '' ? DASH : p}
          </span>
        </Fragment>
      ))}
    </>
  )
}

function EffectCell({ kind, row }: { kind: string; row: Row }) {
  const { t } = useTranslation()
  const e = row.effect
  if (!e) return <span className="text-subtle">{DASH}</span>
  const action = ACTIONS.includes(e.action) ? t(`dataTrust.report.action.${e.action}`) : e.action
  if (kind === 'stock_count' && (e.action === 'ADJUST' || e.action === 'NEW_BATCH' || e.action === 'NO_CHANGE')) {
    const book = num(e.system_qty_at_count)
    const now = num(e.current_qty)
    const next = num(e.new_qty)
    return (
      <span className="block">
        <span className="font-medium text-ink">{action}</span>
        {next !== null && (
          <span className="block text-xs text-muted tabular-nums">
            {t('dataTrust.report.effectStock', {
              book: formatNumber(book),
              now: formatNumber(now),
              next: formatNumber(next),
              variance: signedCount(num(e.variance)),
            })}
          </span>
        )}
      </span>
    )
  }
  if (kind === 'consumption' && num(e.qty_issued) !== null) {
    return (
      <span className="block">
        <span className="font-medium text-ink">{action}</span>
        <span className="block text-xs text-muted tabular-nums">
          {t('dataTrust.report.effectConsumption', {
            issued: formatNumber(num(e.qty_issued)),
            unmet: formatNumber(num(e.unmet_qty)),
          })}
        </span>
      </span>
    )
  }
  return <span className="font-medium text-ink">{action}</span>
}

function reportCsv(report: UploadReport): string {
  const stock = report.kind === 'stock_count'
  const head = stock
    ? [
        'row',
        'status',
        'facility_code',
        'medicine_code',
        'lot_no',
        'counted_qty',
        'count_date',
        'codes',
        'messages',
        'action',
        'book_at_count',
        'variance',
        'new_qty',
        'value_inr',
      ]
    : [
        'row',
        'status',
        'facility_code',
        'medicine_code',
        'date',
        'qty_issued',
        'unmet_qty',
        'codes',
        'messages',
        'action',
      ]
  const lines = [head.join(',')]
  for (const r of report.rows as Row[]) {
    const issues = [...(r.errors ?? []), ...(r.warnings ?? [])]
    const raw = r.raw ?? {}
    const e = r.effect
    const base = stock
      ? [r.row, r.status, raw.facility_code, raw.medicine_code, raw.lot_no, raw.counted_qty, raw.count_date]
      : [r.row, r.status, raw.facility_code, raw.medicine_code, raw.date, raw.qty_issued, raw.unmet_qty]
    const tail = stock
      ? [e?.action, num(e?.system_qty_at_count), num(e?.variance), num(e?.new_qty), num(e?.value_inr)]
      : [e?.action]
    lines.push(
      [...base, issues.map((i) => i.code).join(' '), issues.map((i) => i.message).join(' | '), ...tail]
        .map(csvCell)
        .join(','),
    )
  }
  for (const f of report.file_errors ?? [])
    lines.push(['file', 'ERROR', '', '', '', '', '', f.code, f.message].map(csvCell).join(','))
  return `${lines.join('\r\n')}\r\n`
}

export function UploadReportView({
  report,
  canManage,
  canRecompute,
}: {
  report: UploadReport
  canManage: boolean
  canRecompute: boolean
}) {
  const { t, i18n } = useTranslation()
  const apply = useApplyUpload()
  const [filter, setFilter] = useState<Filter>('all')
  const [shown, setShown] = useState(PAGE)
  const [confirming, setConfirming] = useState(false)
  const [recompute, setRecompute] = useState(false)
  const [conflict, setConflict] = useState<string | null>(null)
  const [result, setResult] = useState<UploadApplyOut | null>(null)
  const rows = (report.rows ?? NO_ROWS) as Row[]
  const s = report.summary ?? {}
  const stock = report.kind === 'stock_count'
  const kindLabel = t(`dataTrust.uploads.kind.${report.kind}`)

  const counts = useMemo(() => {
    const c = { all: rows.length, ERROR: 0, WARNING: 0, OK: 0 }
    for (const r of rows) c[r.status] += 1
    return c
  }, [rows])
  const visible = useMemo(() => (filter === 'all' ? rows : rows.filter((r) => r.status === filter)), [rows, filter])
  const errorCodes = useMemo(() => {
    const set = new Set<string>()
    for (const r of rows) for (const e of r.errors ?? []) set.add(e.code)
    for (const f of report.file_errors ?? []) set.add(f.code)
    return set
  }, [rows, report.file_errors])
  const codes = Object.entries(report.by_code ?? {}).sort(
    (a, b) => Number(errorCodes.has(b[0])) - Number(errorCodes.has(a[0])) || b[1] - a[1] || a[0].localeCompare(b[0]),
  )
  const applied = (result?.applied ?? report.applied) as Record<string, unknown> | null
  const ledgerCheck =
    applied && applied.ledger_check && typeof applied.ledger_check === 'object'
      ? (applied.ledger_check as Record<string, unknown>)
      : null
  const canApply = canManage && report.status === 'VALIDATED'

  const doApply = async () => {
    setConflict(null)
    try {
      const out = await apply.mutateAsync({ id: report.id, recompute: canRecompute && recompute })
      setResult(out)
      toast.success(
        t('dataTrust.report.applied'),
        t('dataTrust.report.appliedToast', {
          ledger: formatNumber(num(out.applied.ledger_rows)),
          consumption: formatNumber(num(out.applied.consumption_rows)),
        }),
      )
    } catch (e) {
      if (isApiError(e) && e.status === 409) setConflict(errorMessage(e))
      else toast.error(e)
    }
  }

  const fileInfo = (report.file ?? {}) as Record<string, unknown>
  const sha = typeof fileInfo.sha256 === 'string' ? fileInfo.sha256 : null

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <StatusChip status={report.status} applicable={report.applicable} rowsError={report.rows_error} />
            <span className="text-sm font-semibold break-all">{report.filename}</span>
            <span className="text-xs text-subtle">
              #{report.id} · {kindLabel}
            </span>
          </div>
          <p className="mt-1 text-xs text-muted">
            {[
              report.uploaded_by_name,
              formatDateTime(utcTs(report.created_at), i18n.language),
              report.sim_date
                ? t('dataTrust.report.simDate', { date: formatDate(report.sim_date, i18n.language) })
                : null,
              sha ? `SHA-256 ${shortHash(sha, 6)}` : null,
            ]
              .filter(Boolean)
              .join(' · ')}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {rows.length > 0 && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => saveText(reportCsv(report), `medrelay-upload-${report.id}-report.csv`)}
            >
              <Download className="size-4" aria-hidden />
              {t('dataTrust.report.download')}
            </Button>
          )}
          {canApply && (
            <Button
              size="sm"
              disabled={!report.applicable}
              loading={apply.isPending}
              onClick={() => setConfirming(true)}
            >
              {!apply.isPending && <Play className="size-4" aria-hidden />}
              {t('dataTrust.report.apply')}
            </Button>
          )}
        </div>
      </div>

      {canApply && !report.applicable && report.rows_error > 0 && (
        <p className="text-xs text-muted">{t('dataTrust.report.fixFirst')}</p>
      )}

      {conflict && (
        <div role="status" className="flex items-start gap-2 rounded-lg border border-line bg-surface-2/70 p-3 text-sm">
          <Info className="mt-0.5 size-4 shrink-0 text-brand-ink" aria-hidden />
          <span>{t('dataTrust.report.conflict', { detail: conflict })}</span>
        </div>
      )}

      {report.same_file_as && (
        <p className="flex items-start gap-2 text-sm text-muted">
          <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
          {t('dataTrust.report.sameFile', {
            id: report.same_file_as.id,
            status: t(`dataTrust.report.status.${report.same_file_as.status}`, {
              defaultValue: report.same_file_as.status,
            }),
          })}
        </p>
      )}

      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Tile label={t('dataTrust.report.rowsTotal')} value={formatNumber(report.rows_total)} />
        <Tile label={t('dataTrust.report.rowsOk')} value={formatNumber(report.rows_ok)} />
        <Tile label={t('dataTrust.report.rowsWarning')} value={formatNumber(report.rows_warning)} />
        <Tile label={t('dataTrust.report.rowsError')} value={formatNumber(report.rows_error)} />
        {stock ? (
          <>
            <Tile label={t('dataTrust.report.netUnits')} value={signedCount(num(s.net_adjustment_units))} />
            <Tile label={t('dataTrust.report.absUnits')} value={formatNumber(num(s.abs_adjustment_units))} />
            <Tile label={t('dataTrust.report.value')} value={formatINR(num(s.value_adjustment_inr), { decimals: 2 })} />
            <Tile label={t('dataTrust.report.newBatches')} value={formatNumber(num(s.new_batches))} />
          </>
        ) : report.status !== 'REJECTED' ? (
          <>
            <Tile label={t('dataTrust.report.rowsNew')} value={formatNumber(num(s.rows_new))} />
            <Tile label={t('dataTrust.report.rowsReplaced')} value={formatNumber(num(s.rows_replaced))} />
            <Tile label={t('dataTrust.report.unitsIssued')} value={formatNumber(num(s.units_issued))} />
            <Tile label={t('dataTrust.report.unitsUnmet')} value={formatNumber(num(s.units_unmet))} />
          </>
        ) : null}
      </dl>
      <p className="text-xs text-subtle">{t('dataTrust.report.dryRun')}</p>

      {applied && (
        <div className="rounded-lg border border-brand/40 bg-brand-soft/40 p-3 text-sm" role="status">
          <p className="flex items-center gap-2 font-semibold text-ink">
            <CircleCheck className="size-4 text-brand-ink" aria-hidden />
            {t('dataTrust.report.appliedTitle', {
              time: formatDateTime(utcTs(typeof applied.at === 'string' ? applied.at : null), i18n.language),
            })}
          </p>
          <p className="mt-1 text-muted tabular-nums">
            {stock
              ? t('dataTrust.report.appliedStock', {
                  ledger: formatNumber(num(applied.ledger_rows)),
                  units: signedCount(num(applied.net_units)),
                  batches: formatNumber(num(applied.new_batches)),
                  value: formatINR(num(applied.value_inr), { decimals: 2 }),
                })
              : t('dataTrust.report.appliedConsumption', { rows: formatNumber(num(applied.consumption_rows)) })}
          </p>
          {ledgerCheck && (
            <p className="mt-1 text-xs text-muted tabular-nums">
              {t('dataTrust.report.ledgerCheck', {
                checked: formatNumber(num(ledgerCheck.batches_checked)),
                mismatches: formatNumber(num(ledgerCheck.mismatches)),
              })}
            </p>
          )}
          {Array.isArray(applied.facilities_refreshed) && applied.facilities_refreshed.length > 0 && (
            <p className="mt-1 text-xs text-muted">
              {t('dataTrust.report.freshness', {
                list: (applied.facilities_refreshed as { code?: string; to?: string }[])
                  .map((f) => `${f.code ?? ''} → ${formatDate(f.to ?? null, i18n.language)}`)
                  .join(', '),
              })}
            </p>
          )}
          {result?.run && (
            <p className="mt-1 text-xs text-muted">
              {t('dataTrust.report.recomputed', { id: result.run.id, status: result.run.status })}
            </p>
          )}
        </div>
      )}

      {(report.file_errors?.length ?? 0) > 0 && (
        <div>
          <h3 className="text-sm font-semibold">{t('dataTrust.report.fileErrors')}</h3>
          <ul className="mt-1 space-y-1 text-sm">
            {report.file_errors.map((f) => (
              <IssueLine key={f.code + f.message} issue={f} tone="error" />
            ))}
          </ul>
        </div>
      )}
      {(report.file_warnings?.length ?? 0) > 0 && (
        <div>
          <h3 className="text-sm font-semibold">{t('dataTrust.report.fileWarnings')}</h3>
          <ul className="mt-1 space-y-1 text-sm">
            {report.file_warnings.map((f) => (
              <IssueLine key={f.code + f.message} issue={f} tone="warning" />
            ))}
          </ul>
        </div>
      )}

      {codes.length > 0 && (
        <div>
          <h3 className="text-sm font-semibold">{t('dataTrust.report.byCode')}</h3>
          <ul className="mt-1.5 flex flex-wrap gap-1.5" aria-label={t('dataTrust.report.byCode')}>
            {codes.map(([code, n]) => (
              <li key={code}>
                <Badge tone={errorCodes.has(code) ? 'critical' : 'outline'} className="font-mono text-[11px]">
                  {errorCodes.has(code) ? (
                    <X className="size-3" aria-hidden />
                  ) : (
                    <TriangleAlert className="size-3" aria-hidden />
                  )}
                  {code} × {n}
                  <span className="sr-only">
                    {' '}
                    {errorCodes.has(code)
                      ? t('dataTrust.report.filter.ERROR_one')
                      : t('dataTrust.report.filter.WARNING_one')}
                  </span>
                </Badge>
              </li>
            ))}
          </ul>
        </div>
      )}

      {rows.length > 0 && (
        <div>
          <div
            className="flex flex-wrap items-center gap-1"
            role="group"
            aria-label={t('dataTrust.report.filterLabel')}
          >
            {(['all', 'ERROR', 'WARNING', 'OK'] as Filter[]).map((f) => (
              <button
                key={f}
                type="button"
                aria-pressed={filter === f}
                onClick={() => {
                  setFilter(f)
                  setShown(PAGE)
                }}
                className={cn(
                  'inline-flex min-h-9 items-center gap-1.5 rounded-md px-3 text-sm font-medium transition-colors duration-150 pointer-coarse:min-h-11',
                  filter === f ? 'bg-brand-soft text-brand-ink' : 'text-muted hover:bg-surface-2 hover:text-ink',
                )}
              >
                {f === 'all' ? t('dataTrust.report.filter.all') : t(`dataTrust.report.filter.${f}`, { count: 2 })}
                <span className="rounded-full bg-surface-2 px-1.5 text-xs tabular-nums text-muted">{counts[f]}</span>
              </button>
            ))}
          </div>
          <div className="mt-2 overflow-x-auto rounded-lg border border-line">
            <table className="w-full border-collapse text-sm">
              <caption className="sr-only">{t('dataTrust.report.tableCaption', { id: report.id })}</caption>
              <thead className="bg-surface-2 text-xs text-muted">
                <tr>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">
                    {t('dataTrust.report.row')}
                  </th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold">
                    {t('dataTrust.report.rowStatus')}
                  </th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold">
                    {t(stock ? 'dataTrust.report.recordStock' : 'dataTrust.report.recordConsumption')}
                  </th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold">
                    {t('dataTrust.report.findings')}
                  </th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold">
                    {t('dataTrust.report.effect')}
                  </th>
                </tr>
              </thead>
              <tbody>
                {visible.slice(0, shown).map((r) => (
                  <tr key={r.row} className="border-t border-line align-top">
                    <td className="px-3 py-2 text-right font-mono text-xs text-muted tabular-nums">{r.row}</td>
                    <td className="px-3 py-2">
                      <RowStatus status={r.status} />
                    </td>
                    <td className="max-w-80 min-w-48 px-3 py-2 font-mono text-xs text-ink">
                      <RecordCell kind={report.kind} raw={r.raw} />
                    </td>
                    <td className="min-w-56 px-3 py-2 text-xs">
                      {(r.errors?.length ?? 0) + (r.warnings?.length ?? 0) === 0 ? (
                        <span className="text-subtle">{t('dataTrust.report.noFindings')}</span>
                      ) : (
                        <ul className="space-y-1">
                          {(r.errors ?? []).map((e, i) => (
                            <IssueLine key={`e${i}`} issue={e} tone="error" />
                          ))}
                          {(r.warnings ?? []).map((w, i) => (
                            <IssueLine key={`w${i}`} issue={w} tone="warning" />
                          ))}
                        </ul>
                      )}
                    </td>
                    <td className="px-3 py-2 text-xs">
                      <EffectCell kind={report.kind} row={r} />
                    </td>
                  </tr>
                ))}
                {visible.length === 0 && (
                  <tr>
                    <td colSpan={5} className="px-3 py-6 text-center text-sm text-muted">
                      {t('dataTrust.report.noRows')}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {visible.length > shown && (
            <Button variant="ghost" size="sm" className="mt-2" onClick={() => setShown((n) => n + PAGE * 2)}>
              {t('dataTrust.report.showMore', { count: Math.min(PAGE * 2, visible.length - shown) })}
            </Button>
          )}
        </div>
      )}

      <ConfirmDialog
        open={confirming}
        onClose={() => setConfirming(false)}
        title={t('dataTrust.report.applyTitle', { id: report.id })}
        description={t('dataTrust.report.applyBody')}
        confirmLabel={t('dataTrust.report.apply')}
        onConfirm={doApply}
      >
        <p className="text-sm text-ink tabular-nums">
          {stock
            ? t('dataTrust.report.applyStock', {
                rows: formatNumber(report.rows_ok),
                units: signedCount(num(s.net_adjustment_units)),
                batches: formatNumber(num(s.new_batches)),
              })
            : t('dataTrust.report.applyConsumption', {
                rows: formatNumber(report.rows_ok),
                inserted: formatNumber(num(s.rows_new)),
                replaced: formatNumber(num(s.rows_replaced)),
              })}
        </p>
        {canRecompute && (
          <label className="mt-3 flex min-h-11 cursor-pointer items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="size-4 accent-[var(--mr-brand)]"
              checked={recompute}
              onChange={(e) => setRecompute(e.target.checked)}
            />
            {t('dataTrust.report.recompute')}
          </label>
        )}
      </ConfirmDialog>
    </div>
  )
}
