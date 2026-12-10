// Uploads tab of Data & trust (docs/engines/trust.md section 2).
// - UploadCard (upload:manage): choose the kind, download its template (GET /uploads/templates/{kind}), choose or drop a
//   CSV -> POST /uploads/{kind} (dry run) -> the validation report below (UploadReportView, with Apply).
// - UploadHistory (upload:manage or audit:read): GET /uploads, newest first; "Open report" loads GET /uploads/{id}.
import { useId, useRef, useState, type DragEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Download, FileSpreadsheet, FileUp, History, Upload as UploadIcon } from 'lucide-react'
import { useDownloadUploadTemplate, useUpload, useUploadFile, useUploads } from '@/api/hooks'
import type { UploadKind, UploadOut } from '@/api/types'
import { SectionCard } from '@/components/SectionCard'
import { Button } from '@/components/ui/button'
import { SkeletonTable, SkeletonText } from '@/components/ui/skeleton'
import { Spinner } from '@/components/ui/spinner'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { toast } from '@/components/ui/toast'
import { formatDateTime, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'
import { DataTrustMethodNotes } from './MethodNotes'
import { StatusChip, UploadReportView } from './UploadReport'
import { utcTs } from './time'
import './i18n'

const KINDS: UploadKind[] = ['stock_count', 'consumption']
/** Same limit as the server (backend/app/services/uploads.py MAX_BYTES). */
const MAX_UPLOAD_MB = 2
/** Column contract of each template (docs/engines/trust.md section 2); unmet_qty is optional. */
export const UPLOAD_COLUMNS: Record<UploadKind, { name: string; optional?: boolean }[]> = {
  stock_count: [
    { name: 'facility_code' },
    { name: 'medicine_code' },
    { name: 'lot_no' },
    { name: 'expiry_date' },
    { name: 'counted_qty' },
    { name: 'count_date' },
  ],
  consumption: [
    { name: 'facility_code' },
    { name: 'medicine_code' },
    { name: 'date' },
    { name: 'qty_issued' },
    { name: 'unmet_qty', optional: true },
  ],
}

function UploadCard({ onUploaded }: { onUploaded: (id: number) => void }) {
  const { t } = useTranslation()
  const inputId = useId()
  const inputRef = useRef<HTMLInputElement>(null)
  const [kind, setKind] = useState<UploadKind>('stock_count')
  const [dragging, setDragging] = useState(false)
  const [pendingName, setPendingName] = useState<string | null>(null)
  const upload = useUploadFile()
  const template = useDownloadUploadTemplate()

  const send = (file: File | undefined) => {
    if (!file) return
    // The file picker filters by `accept`, but a dropped file does not: check type and size before sending it
    // (the server enforces the same limits; this saves the upload and a REJECTED history row).
    if (!/\.(csv|txt)$/i.test(file.name)) {
      toast.error(t('dataTrust.uploads.notCsv'), t('dataTrust.uploads.failed'))
      return
    }
    if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
      toast.error(t('dataTrust.uploads.tooBig', { mb: MAX_UPLOAD_MB }), t('dataTrust.uploads.failed'))
      return
    }
    setPendingName(file.name)
    upload.mutate(
      { kind, file },
      {
        onSuccess: (r) => onUploaded(r.id),
        onError: (e) => toast.error(e, t('dataTrust.uploads.failed')),
        onSettled: () => setPendingName(null),
      },
    )
  }
  const onDrop = (e: DragEvent<HTMLLabelElement>) => {
    e.preventDefault()
    setDragging(false)
    if (!upload.isPending) send(e.dataTransfer.files?.[0])
  }

  return (
    <SectionCard title={t('dataTrust.uploads.title')} description={t('dataTrust.uploads.hint')} icon={UploadIcon}>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <div className="space-y-3">
          <div
            role="group"
            aria-label={t('dataTrust.uploads.kindLabel')}
            className="inline-flex rounded-lg bg-surface-2 p-1"
          >
            {KINDS.map((k) => (
              <button
                key={k}
                type="button"
                aria-pressed={kind === k}
                onClick={() => setKind(k)}
                className={cn(
                  'inline-flex min-h-11 items-center gap-2 rounded-md px-3 text-sm font-medium transition-colors duration-150',
                  kind === k ? 'bg-surface text-ink shadow-card' : 'text-muted hover:text-ink',
                )}
              >
                <FileSpreadsheet className="size-4" aria-hidden />
                {t(`dataTrust.uploads.kind.${k}`)}
              </button>
            ))}
          </div>
          <div>
            <p className="text-xs font-semibold text-subtle">{t('dataTrust.uploads.columns')}</p>
            <ul className="mt-1 flex flex-wrap gap-1.5" aria-label={t('dataTrust.uploads.columns')}>
              {UPLOAD_COLUMNS[kind].map((c) => (
                <li key={c.name}>
                  <code className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-xs text-ink">
                    {c.name}
                    {c.optional && (
                      <span className="ml-1 font-sans text-subtle">({t('dataTrust.uploads.optional')})</span>
                    )}
                  </code>
                </li>
              ))}
            </ul>
            <p className="mt-2 text-xs text-muted">{t(`dataTrust.uploads.kindHint.${kind}`)}</p>
          </div>
          <Button
            variant="outline"
            loading={template.isPending}
            onClick={() => template.mutate(kind, { onError: (e) => toast.error(e) })}
          >
            {!template.isPending && <Download className="size-4" aria-hidden />}
            {t('dataTrust.uploads.template', { kind: t(`dataTrust.uploads.kind.${kind}`) })}
          </Button>
          <p className="text-xs text-subtle">{t('dataTrust.uploads.templateHint')}</p>
        </div>
        <label
          htmlFor={inputId}
          onDragOver={(e) => {
            e.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={cn(
            'flex min-h-40 cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed p-5 text-center transition-colors duration-150',
            'focus-within:ring-2 focus-within:ring-ring',
            dragging ? 'border-brand bg-brand-soft/50' : 'border-field bg-surface-2/40 hover:border-brand',
            upload.isPending && 'pointer-events-none opacity-70',
          )}
        >
          {upload.isPending ? (
            <>
              <Spinner size={22} />
              <span className="text-sm font-medium" role="status">
                {t('dataTrust.uploads.validating', { name: pendingName ?? '' })}
              </span>
            </>
          ) : (
            <>
              <FileUp className="size-7 text-brand-ink" aria-hidden />
              <span className="text-sm font-semibold text-ink">
                {dragging
                  ? t('dataTrust.uploads.dropActive')
                  : t('dataTrust.uploads.drop', { kind: t(`dataTrust.uploads.kind.${kind}`) })}
              </span>
              <span className="text-xs text-muted">{t('dataTrust.uploads.dropHint')}</span>
            </>
          )}
          <input
            ref={inputRef}
            id={inputId}
            type="file"
            accept=".csv,.txt,text/csv,text/plain"
            className="sr-only"
            disabled={upload.isPending}
            onChange={(e) => {
              send(e.target.files?.[0])
              e.target.value = ''
            }}
          />
        </label>
      </div>
    </SectionCard>
  )
}

function UploadHistory({ selectedId, onSelect }: { selectedId: number | null; onSelect: (id: number) => void }) {
  const { t, i18n } = useTranslation()
  const q = useUploads({ limit: 50 })
  return (
    <SectionCard
      title={t('dataTrust.history.title')}
      description={t('dataTrust.history.hint')}
      icon={History}
      bodyClassName="p-0"
    >
      {q.isError ? (
        <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
      ) : q.isLoading || !q.data ? (
        <SkeletonTable rows={4} cols={6} />
      ) : q.data.length === 0 ? (
        <EmptyState
          compact
          icon={History}
          title={t('dataTrust.history.empty')}
          description={t('dataTrust.history.emptyHint')}
        />
      ) : (
        <div className="max-h-[28rem] overflow-auto">
          <table className="w-full border-collapse text-sm">
            <caption className="sr-only">{t('dataTrust.history.title')}</caption>
            <thead className="sticky top-0 z-10 bg-surface-2 text-xs text-muted">
              <tr>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  #
                </th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  {t('dataTrust.history.when')}
                </th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  {t('dataTrust.history.file')}
                </th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  {t('dataTrust.history.status')}
                </th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  {t('dataTrust.history.rows')}
                </th>
                <th scope="col" className="px-3 py-2">
                  <span className="sr-only">{t('dataTrust.history.open')}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {q.data.map((u: UploadOut) => (
                <tr key={u.id} className={cn('border-t border-line', selectedId === u.id && 'bg-brand-soft/40')}>
                  <td className="px-3 py-2 font-mono text-xs text-muted tabular-nums">{u.id}</td>
                  <td className="px-3 py-2 whitespace-nowrap text-muted tabular-nums">
                    {formatDateTime(utcTs(u.created_at), i18n.language)}
                    {u.uploaded_by_name && <span className="block text-xs text-subtle">{u.uploaded_by_name}</span>}
                  </td>
                  <td className="max-w-64 px-3 py-2">
                    <span className="block truncate font-medium" title={u.filename}>
                      {u.filename}
                    </span>
                    <span className="text-xs text-subtle">{t(`dataTrust.uploads.kind.${u.kind}`)}</span>
                  </td>
                  <td className="px-3 py-2">
                    <StatusChip status={u.status} applicable={u.applicable} rowsError={u.rows_error} />
                  </td>
                  <td className="px-3 py-2 text-xs whitespace-nowrap text-muted tabular-nums">
                    {t('dataTrust.history.rowsCell', {
                      total: formatNumber(u.rows_total),
                      errors: formatNumber(u.rows_error),
                      warnings: formatNumber(u.rows_warning),
                    })}
                  </td>
                  <td className="px-2 py-1 text-right">
                    <Button
                      variant={selectedId === u.id ? 'secondary' : 'ghost'}
                      size="sm"
                      aria-label={t('dataTrust.history.view', { id: u.id })}
                      aria-pressed={selectedId === u.id}
                      onClick={() => onSelect(u.id)}
                    >
                      {t('dataTrust.history.open')}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </SectionCard>
  )
}

function ReportCard({ id, canManage, canRecompute }: { id: number; canManage: boolean; canRecompute: boolean }) {
  const { t } = useTranslation()
  const q = useUpload(id)
  return (
    <SectionCard title={t('dataTrust.report.title', { id })} icon={FileSpreadsheet} id="upload-report">
      {q.isError ? (
        <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data ? (
        <SkeletonText lines={5} />
      ) : (
        <UploadReportView key={q.data.id} report={q.data} canManage={canManage} canRecompute={canRecompute} />
      )}
    </SectionCard>
  )
}

export function UploadsPanel({ canManage, canRecompute }: { canManage: boolean; canRecompute: boolean }) {
  const { t } = useTranslation()
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const select = (id: number) => {
    setSelectedId(id)
    requestAnimationFrame(() => document.getElementById('upload-report')?.scrollIntoView?.({ block: 'start' }))
  }
  return (
    <div className="space-y-5">
      {canManage ? (
        <UploadCard onUploaded={select} />
      ) : (
        <p className="rounded-lg border border-line bg-surface-2/60 px-4 py-3 text-sm text-muted">
          {t('dataTrust.uploads.readOnly')}
        </p>
      )}
      {selectedId !== null && <ReportCard id={selectedId} canManage={canManage} canRecompute={canRecompute} />}
      <UploadHistory selectedId={selectedId} onSelect={select} />
      <DataTrustMethodNotes
        items={[
          t('dataTrust.notes.uploadsDryRun'),
          t('dataTrust.notes.uploadsSemantics'),
          t('dataTrust.notes.uploadsConsumption'),
          t('dataTrust.notes.uploadsLimits'),
        ]}
      />
    </div>
  )
}
