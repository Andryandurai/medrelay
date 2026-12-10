// Audit-chain integrity UI (docs/engines/trust.md section 1), shared by the Data & trust page and the Audit page.
// - IntegrityBadge: pass/fail chip from GET /audit/verify (icon + text; low/critical tones as for pass/fail checks).
// - AuditIntegrityStrip: compact status line for the top of the Audit page (badge, entries checked, head, Verify now,
//   link to /data?tab=integrity for checkpoints and receipts).
// - AuditIntegrityCard: the full card on /data (data-tour 'tour-audit-verify'): facts, problems, "Create checkpoint"
//   (POST /audit/checkpoint) with the receipt to save, and "Verify with a saved receipt".
// Every number comes from the API responses; nothing is computed here except the shortened hash.
import { useEffect, useId, useRef, useState, type ChangeEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Check, Copy, Download, FileCheck2, RefreshCw, ShieldAlert, ShieldCheck, Stamp, X } from 'lucide-react'
import { downloadReceipt, useAuditVerify, useSignCheckpoint, useVerifyAudit } from '@/api/hooks'
import type { AuditCheckpointOut, AuditProblem, AuditReceipt, AuditVerifyOut } from '@/api/types'
import { SectionCard } from '@/components/SectionCard'
import { TOUR_IDS } from '@/components/tour/steps'
import { Badge } from '@/components/ui/badge'
import { Button, buttonClasses } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { ErrorState } from '@/components/ui/states'
import { toast } from '@/components/ui/toast'
import { formatDateTime, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'
import { MethodNotes, copyText, shortHash } from './MethodNotes'
import './i18n'

const KNOWN_KINDS = [
  'ROW_ALTERED',
  'LINK_BROKEN',
  'ROW_DELETED',
  'UNCHAINED_ROW',
  'CHECKPOINT_MISMATCH',
  'CHECKPOINT_FORGED',
  'RECEIPT_MISMATCH',
  'RECEIPT_FORGED',
]

function useKindLabel() {
  const { t } = useTranslation()
  return (kind: string | null | undefined) =>
    kind ? (KNOWN_KINDS.includes(kind) ? t(`dataTrust.integrity.kind.${kind}`) : kind) : ''
}

/** Problem rows come back as {audit_id, kind, detail}; older docs used {id, message}. Read both. */
function problemId(p: AuditProblem): number | null {
  const v = (p.audit_id ?? p.id) as unknown
  return typeof v === 'number' ? v : null
}
function problemText(p: AuditProblem): string {
  const v = (p.detail ?? p.message) as unknown
  return typeof v === 'string' ? v : ''
}

export function IntegrityBadge({
  data,
  loading,
  error,
  size = 'sm',
  className,
}: {
  data?: AuditVerifyOut
  loading?: boolean
  error?: unknown
  size?: 'sm' | 'lg'
  className?: string
}) {
  const { t } = useTranslation()
  const big = size === 'lg' ? 'px-3 py-1 text-sm' : ''
  if (!data && loading)
    return (
      <Badge tone="neutral" className={cn(big, className)} role="status">
        <Spinner size={12} className="text-current" />
        {t('dataTrust.integrity.checking')}
      </Badge>
    )
  if (!data)
    return (
      <Badge tone="outline" className={cn(big, className)}>
        <ShieldAlert className="size-3.5" aria-hidden />
        {error ? t('dataTrust.integrity.unavailable') : t('dataTrust.integrity.checking')}
      </Badge>
    )
  if (data.ok)
    return (
      <Badge tone="low" className={cn('font-semibold', big, className)}>
        <ShieldCheck className={size === 'lg' ? 'size-4' : 'size-3.5'} aria-hidden />
        {t('dataTrust.integrity.intact')}
      </Badge>
    )
  return (
    <Badge tone="critical" className={cn('font-semibold', big, className)}>
      <ShieldAlert className={size === 'lg' ? 'size-4' : 'size-3.5'} aria-hidden />
      {data.first_bad_id != null
        ? t('dataTrust.integrity.broken', { id: data.first_bad_id })
        : t('dataTrust.integrity.brokenNoId')}
    </Badge>
  )
}

/** Shortened hash in mono with a copy button (the full value is the button's title and what gets copied). */
export function HashValue({ hash, label }: { hash: string | null | undefined; label: string }) {
  const { t } = useTranslation()
  const [copied, setCopied] = useState(false)
  if (!hash) return <span className="text-subtle">—</span>
  return (
    <span className="inline-flex items-center gap-1">
      <code className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-xs text-ink" title={hash}>
        {shortHash(hash)}
      </code>
      <button
        type="button"
        onClick={async () => {
          if (await copyText(hash)) {
            setCopied(true)
            setTimeout(() => setCopied(false), 1500)
          }
        }}
        aria-label={copied ? t('dataTrust.integrity.copied') : t('dataTrust.integrity.copy', { what: label })}
        title={hash}
        className="inline-flex size-9 items-center justify-center rounded-lg text-muted hover:bg-surface-2 hover:text-ink pointer-coarse:size-11"
      >
        {copied ? <Check className="size-4" aria-hidden /> : <Copy className="size-4" aria-hidden />}
      </button>
    </span>
  )
}

function verifiedLine(t: (k: string, o?: Record<string, unknown>) => string, data: AuditVerifyOut, lang: string) {
  return t('dataTrust.integrity.verifiedAt', {
    time: formatDateTime(data.verified_at, lang),
    ms: formatNumber(data.duration_ms, 1),
  })
}

/** Top of the Audit page: one calm line with the chain status. */
export function AuditIntegrityStrip({ className }: { className?: string }) {
  const { t, i18n } = useTranslation()
  const q = useAuditVerify()
  const verify = useVerifyAudit()
  const kindLabel = useKindLabel()
  const data = q.data
  return (
    <section
      aria-label={t('dataTrust.integrity.title')}
      className={cn(
        'mb-5 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl border border-line bg-surface px-4 py-3 shadow-card',
        className,
      )}
    >
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <IntegrityBadge
            key={data?.verified_at}
            data={data}
            loading={q.isLoading}
            error={q.error}
            className="animate-pop"
          />
          {data && (
            <span className="text-sm text-muted tabular-nums">
              {t('dataTrust.integrity.checked', { count: data.checked })}
              {!data.ok && data.first_bad_kind ? ` · ${kindLabel(data.first_bad_kind)}` : ''}
            </span>
          )}
          {data && data.head_id != null && (
            <span className="inline-flex items-center gap-1.5 text-sm text-muted">
              {t('dataTrust.integrity.headEntry', { id: data.head_id })}
              <HashValue hash={data.head_hash} label={t('dataTrust.integrity.headHash')} />
            </span>
          )}
        </div>
        {data && (
          <p className="mt-0.5 text-xs text-subtle tabular-nums">
            {verifiedLine(t, data, i18n.language)} · <span className="font-mono">{data.algorithm}</span>
          </p>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          loading={verify.isPending}
          onClick={() => verify.mutate(undefined, { onError: (e) => toast.error(e) })}
        >
          {!verify.isPending && <RefreshCw className="size-4" aria-hidden />}
          {t('dataTrust.integrity.verifyNow')}
        </Button>
        <Link to="/data?tab=integrity" className={buttonClasses('ghost', 'sm', 'text-brand-ink')}>
          <Stamp className="size-4" aria-hidden />
          {t('dataTrust.integrity.receiptsLink')}
        </Link>
      </div>
    </section>
  )
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-subtle">{label}</dt>
      <dd className="mt-0.5 text-sm font-medium break-words text-ink tabular-nums">{children}</dd>
    </div>
  )
}

/** Blob.text() where available, FileReader otherwise (older engines and jsdom). */
function readText(file: Blob): Promise<string> {
  if (typeof file.text === 'function') return file.text()
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result ?? ''))
    r.onerror = () => reject(r.error)
    r.readAsText(file)
  })
}

function isReceipt(v: unknown): v is AuditReceipt {
  if (!v || typeof v !== 'object') return false
  const o = v as Record<string, unknown>
  return (
    typeof o.head_id === 'number' &&
    typeof o.head_hash === 'string' &&
    /^[0-9a-f]{64}$/i.test(o.head_hash) &&
    typeof o.mac === 'string' &&
    /^[0-9a-f]{64}$/i.test(o.mac)
  )
}

function ReceiptPanel({ receipt }: { receipt: AuditCheckpointOut }) {
  const { t } = useTranslation()
  const json = JSON.stringify(receipt, null, 2)
  return (
    <div className="animate-slide-up rounded-xl border border-brand/40 bg-brand-soft/40 p-4" role="status">
      <p className="flex items-center gap-2 text-sm font-semibold text-ink">
        <Stamp className="size-4 text-brand-ink" aria-hidden />
        {t('dataTrust.checkpoint.receiptTitle', { id: receipt.head_id })}
      </p>
      <dl className="mt-3 grid gap-3 sm:grid-cols-2">
        <Fact label={t('dataTrust.checkpoint.headId')}>#{receipt.head_id}</Fact>
        <Fact label={t('dataTrust.integrity.headHash')}>
          <HashValue hash={receipt.head_hash} label={t('dataTrust.integrity.headHash')} />
        </Fact>
        <Fact label={t('dataTrust.checkpoint.mac')}>
          <HashValue hash={receipt.mac} label={t('dataTrust.checkpoint.mac')} />
        </Fact>
        <Fact label={t('dataTrust.integrity.algorithm')}>
          <span className="font-mono text-xs font-normal text-muted">{receipt.algorithm}</span>
        </Fact>
      </dl>
      <p className="mt-3 text-xs text-muted">{t('dataTrust.checkpoint.keepOutside')}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" onClick={() => downloadReceipt(receipt)}>
          <Download className="size-4" aria-hidden />
          {t('dataTrust.checkpoint.download')}
        </Button>
        <Button
          size="sm"
          variant="outline"
          onClick={async () => {
            if (await copyText(json)) toast.success(t('dataTrust.integrity.copied'))
          }}
        >
          <Copy className="size-4" aria-hidden />
          {t('dataTrust.checkpoint.copy')}
        </Button>
      </div>
    </div>
  )
}

function CheckLine({ ok, okText, badText }: { ok: boolean; okText: string; badText: string }) {
  return (
    <li className="flex items-start gap-2 text-sm">
      {ok ? (
        <Check className="mt-0.5 size-4 shrink-0 text-low-fg" aria-hidden />
      ) : (
        <X className="mt-0.5 size-4 shrink-0 text-critical-fg" aria-hidden />
      )}
      <span className={ok ? 'text-ink' : 'font-medium text-critical-fg'}>{ok ? okText : badText}</span>
    </li>
  )
}

function ReceiptVerifier() {
  const { t } = useTranslation()
  const inputId = useId()
  const verify = useVerifyAudit()
  const [fileError, setFileError] = useState<string | null>(null)
  const [fileName, setFileName] = useState<string | null>(null)
  const kindLabel = useKindLabel()
  const onFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    setFileName(file.name)
    setFileError(null)
    verify.reset()
    let parsed: unknown = null
    try {
      parsed = JSON.parse(await readText(file))
    } catch {
      parsed = null
    }
    if (!isReceipt(parsed)) {
      setFileError(t('dataTrust.checkpoint.badFile'))
      return
    }
    // The server accepts lowercase hex only; a receipt re-typed or tooled into uppercase is the same receipt.
    verify.mutate({ head_id: parsed.head_id, head_hash: parsed.head_hash.toLowerCase(), mac: parsed.mac.toLowerCase() })
  }
  const res = verify.data
  return (
    <div>
      <h3 className="text-sm font-semibold">{t('dataTrust.checkpoint.verifyWith')}</h3>
      <p className="mt-0.5 text-xs text-muted">{t('dataTrust.checkpoint.verifyWithHint')}</p>
      <label
        htmlFor={inputId}
        className={cn(
          buttonClasses('outline', 'sm', 'mt-2 cursor-pointer'),
          'focus-within:ring-2 focus-within:ring-ring focus-within:outline-none',
        )}
      >
        <FileCheck2 className="size-4" aria-hidden />
        {t('dataTrust.checkpoint.chooseReceipt')}
        <input id={inputId} type="file" accept=".json,application/json" className="sr-only" onChange={onFile} />
      </label>
      {fileName && <span className="ml-2 text-xs text-subtle">{fileName}</span>}
      {fileError && (
        <p role="alert" className="mt-2 text-sm text-muted">
          {fileError}
        </p>
      )}
      {verify.isPending && (
        <p className="mt-2 inline-flex items-center gap-2 text-sm text-muted" role="status">
          <Spinner size={14} /> {t('dataTrust.integrity.checking')}
        </p>
      )}
      {verify.isError && <ErrorState compact error={verify.error} className="items-start p-0 pt-2 text-left" />}
      {res && res.receipt && (
        <div className="mt-3 rounded-lg border border-line p-3" role="status">
          <p className="text-sm font-medium">{t('dataTrust.checkpoint.receiptResult', { id: res.receipt.head_id })}</p>
          <ul className="mt-2 space-y-1">
            <CheckLine
              ok={res.receipt.signature_valid}
              okText={t('dataTrust.checkpoint.signatureValid')}
              badText={t('dataTrust.checkpoint.signatureInvalid')}
            />
            {res.receipt.signature_valid && (
              <CheckLine
                ok={res.receipt.matches_chain}
                okText={t('dataTrust.checkpoint.matches', { id: res.receipt.head_id })}
                badText={t('dataTrust.checkpoint.mismatch', { id: res.receipt.head_id })}
              />
            )}
          </ul>
          {!res.ok && res.first_bad_kind && (
            <p className="mt-2 text-xs text-muted">
              {kindLabel(res.first_bad_kind)}
              {res.first_bad_id != null ? ` · ${t('dataTrust.integrity.entry', { id: res.first_bad_id })}` : ''}
            </p>
          )}
        </div>
      )}
    </div>
  )
}

/** The Data & trust verify card. */
export function AuditIntegrityCard({ className }: { className?: string }) {
  const { t, i18n } = useTranslation()
  const q = useAuditVerify()
  const verify = useVerifyAudit()
  const sign = useSignCheckpoint()
  const kindLabel = useKindLabel()
  const [receipt, setReceipt] = useState<AuditCheckpointOut | null>(null)
  const receiptRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (receipt) receiptRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [receipt])
  const data = q.data
  const problems = data?.problems ?? []
  return (
    <SectionCard
      title={t('dataTrust.integrity.title')}
      description={t('dataTrust.integrity.hint')}
      icon={ShieldCheck}
      tourId={TOUR_IDS.auditVerify}
      className={className}
      actions={
        <Button
          variant="outline"
          size="sm"
          loading={verify.isPending}
          onClick={() => verify.mutate(undefined, { onError: (e) => toast.error(e) })}
        >
          {!verify.isPending && <RefreshCw className="size-4" aria-hidden />}
          {t('dataTrust.integrity.verifyNow')}
        </Button>
      }
    >
      {q.isError && !data ? (
        <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
      ) : (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-3">
            {/* Re-keyed on every verification so the badge pops once per fresh result (reduced motion: static). */}
            <IntegrityBadge
              key={data?.verified_at}
              size="lg"
              data={data}
              loading={q.isLoading}
              error={q.error}
              className="animate-pop"
            />
            {data && (
              <span className="text-sm text-muted tabular-nums">
                {t('dataTrust.integrity.checked', { count: data.checked })}
                {!data.ok && data.first_bad_kind ? ` · ${kindLabel(data.first_bad_kind)}` : ''}
              </span>
            )}
          </div>
          {data && (
            <dl className="grid grid-cols-2 gap-x-4 gap-y-3 lg:grid-cols-4">
              <Fact label={t('dataTrust.integrity.auditRows')}>{formatNumber(data.audit_rows)}</Fact>
              <Fact label={t('dataTrust.integrity.head')}>
                {data.head_id != null
                  ? t('dataTrust.integrity.headEntry', { id: data.head_id })
                  : t('dataTrust.integrity.genesis')}
              </Fact>
              <Fact label={t('dataTrust.integrity.headHash')}>
                <HashValue hash={data.head_hash} label={t('dataTrust.integrity.headHash')} />
              </Fact>
              <Fact label={t('dataTrust.integrity.checkpoints')}>
                {data.checkpoints && data.checkpoints.count > 0
                  ? t('dataTrust.integrity.checkpointsValue', {
                      valid: data.checkpoints.valid,
                      count: data.checkpoints.count,
                    }) +
                    (data.checkpoints.last_verified_head_id != null
                      ? ` · ${t('dataTrust.integrity.lastCheckpoint', { id: data.checkpoints.last_verified_head_id })}`
                      : '')
                  : t('dataTrust.integrity.noCheckpoints')}
              </Fact>
              <Fact label={t('dataTrust.integrity.verified')}>
                {t('dataTrust.integrity.verifiedValue', {
                  time: formatDateTime(data.verified_at, i18n.language),
                  ms: formatNumber(data.duration_ms, 1),
                })}
              </Fact>
              {data.backfilled > 0 && (
                <Fact label={t('dataTrust.integrity.backfilledLabel')}>
                  {t('dataTrust.integrity.backfilled', { count: data.backfilled })}
                </Fact>
              )}
              <div className="col-span-2 min-w-0">
                <dt className="text-xs text-subtle">{t('dataTrust.integrity.algorithm')}</dt>
                <dd className="mt-0.5 font-mono text-xs break-words text-muted">{data.algorithm}</dd>
              </div>
            </dl>
          )}
          {problems.length > 0 && (
            <div>
              <h3 className="text-sm font-semibold">{t('dataTrust.integrity.problems')}</h3>
              <ul className="mt-2 divide-y divide-line rounded-lg border border-line">
                {problems.slice(0, 8).map((p, i) => {
                  const id = problemId(p)
                  return (
                    <li
                      key={`${p.kind}-${id ?? i}`}
                      className="flex flex-wrap items-baseline gap-x-2 px-3 py-2 text-sm"
                    >
                      <X className="size-4 shrink-0 self-center text-critical-fg" aria-hidden />
                      {id != null && (
                        <span className="font-medium tabular-nums">{t('dataTrust.integrity.entry', { id })}</span>
                      )}
                      <span className="font-medium">{kindLabel(p.kind)}</span>
                      {problemText(p) && <span className="text-muted">{problemText(p)}</span>}
                      {Array.isArray(p.range) && (
                        <span className="text-xs text-subtle tabular-nums">
                          {t('dataTrust.integrity.range', { from: p.range[0], to: p.range[1] })}
                        </span>
                      )}
                    </li>
                  )
                })}
              </ul>
              {(data?.problems_total ?? problems.length) > Math.min(8, problems.length) && (
                <p className="mt-1 text-xs text-subtle">
                  {t('dataTrust.integrity.problemsMore', {
                    shown: Math.min(8, problems.length),
                    total: data?.problems_total ?? problems.length,
                  })}
                </p>
              )}
            </div>
          )}
          <div className="grid gap-5 border-t border-line pt-4 lg:grid-cols-2">
            <div>
              <h3 className="text-sm font-semibold">{t('dataTrust.checkpoint.title')}</h3>
              <p className="mt-0.5 text-xs text-muted">{t('dataTrust.checkpoint.hint')}</p>
              <Button
                className="mt-2"
                loading={sign.isPending}
                onClick={() =>
                  sign.mutate(undefined, {
                    onSuccess: (r) => {
                      setReceipt(r)
                      toast.success(t('dataTrust.checkpoint.created', { id: r.head_id }))
                    },
                    onError: (e) => toast.error(e),
                  })
                }
              >
                {!sign.isPending && <Stamp className="size-4" aria-hidden />}
                {t('dataTrust.checkpoint.create')}
              </Button>
              {receipt && (
                <div ref={receiptRef} className="mt-3">
                  <ReceiptPanel receipt={receipt} />
                </div>
              )}
            </div>
            <ReceiptVerifier />
          </div>
          <MethodNotes
            items={[
              t('dataTrust.notes.chainLimit'),
              t('dataTrust.notes.chainTail'),
              t('dataTrust.notes.chainDemo'),
              data?.checkpoint_algorithm
                ? t('dataTrust.notes.checkpointAlgo', { algo: data.checkpoint_algorithm })
                : null,
            ]}
          />
        </div>
      )}
    </SectionCard>
  )
}
