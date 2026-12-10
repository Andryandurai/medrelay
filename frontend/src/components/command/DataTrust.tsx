// Data trust (signals engine, validate step): GET /quality/summary and /quality/issues.
// - DataTrustIndicator (Command Centre header): a small link to /data showing the district trust score (the mean of
//   the facility scores the API returns; a facility-scoped user gets only their own facility, labelled as such), the
//   issue count and the lowest facility. Hidden while loading fails (it is a hint, not a gate).
// - FacilityTrustFact (Command Centre map drawer): one dt/dd pair with the facility's score and issue count.
// - FacilityDataTrust (Facility page): this facility's score out of 100 with a neutral meter, counts by severity,
//   the plain-language explanation, the API's formula text, the issues of the latest run (kind, severity, date,
//   medicine, detail fields) and the honest note that the simulator's ledgers are consistent.
// Severity uses neutral badges with icons (risk colours are reserved for stock-out risk). Every number comes from the
// API; no motion.
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowRight, ChevronRight, Info, OctagonAlert, ShieldCheck, TriangleAlert } from 'lucide-react'
import { useQualityIssues, useQualitySummary } from '@/api/hooks'
import type { QualityIssue, QualitySeverity, QualitySummary } from '@/api/types'
import { MedicineName } from '@/components/EntityName'
import { SectionCard } from '@/components/SectionCard'
import { Badge } from '@/components/ui/badge'
import { buttonClasses } from '@/components/ui/button'
import { Skeleton, SkeletonText } from '@/components/ui/skeleton'
import { ErrorState } from '@/components/ui/states'
import { formatDate, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useAuth } from '@/stores/auth'
import './trustStrings'

const SEVERITIES: QualitySeverity[] = ['HIGH', 'MEDIUM', 'LOW']
type FacilityScore = QualitySummary['facilities'][number]

/** The facility rows of a summary (tolerates odd payloads). */
export function trustRows(s: QualitySummary | undefined | null): FacilityScore[] {
  return Array.isArray(s?.facilities) ? s.facilities.filter((f) => typeof f?.trust_score === 'number') : []
}

/** District score = mean of the facility scores; lowest = the facility with the smallest score. */
export function districtTrust(rows: FacilityScore[]): { mean: number; lowest: FacilityScore; count: number } | null {
  if (!rows.length) return null
  const mean = rows.reduce((a, r) => a + r.trust_score, 0) / rows.length
  const lowest = rows.reduce((a, r) => (r.trust_score < a.trust_score ? r : a), rows[0])
  return { mean, lowest, count: rows.length }
}

function facilityShort(f: FacilityScore['facility']): string {
  const base = f.code || f.name
  return f.label ? `${base} (${f.label})` : base
}

export function SeverityBadge({ severity }: { severity: QualitySeverity | string }) {
  const { t } = useTranslation()
  const Icon = severity === 'HIGH' ? OctagonAlert : severity === 'MEDIUM' ? TriangleAlert : Info
  return (
    <Badge tone="outline" className="text-ink">
      <Icon className="size-3.5" aria-hidden />
      {t(`dqTrust.severity.${severity}`, { defaultValue: severity })}
    </Badge>
  )
}

export function DataTrustIndicator({ className }: { className?: string }) {
  const { t } = useTranslation()
  const q = useQualitySummary()
  if (q.isLoading) return <Skeleton className={cn('h-11 w-48 rounded-lg', className)} />
  const rows = trustRows(q.data)
  const d = districtTrust(rows)
  if (q.isError || !d) return null
  const single = rows.length === 1
  const total = typeof q.data?.total === 'number' ? q.data.total : rows.reduce((a, r) => a + (r.issues ?? 0), 0)
  const score = formatNumber(d.mean, single || Number.isInteger(d.mean) ? 0 : 1)
  const scope = single ? t('dqTrust.yourFacility') : t('dqTrust.districtMean', { count: d.count })
  const issues = t('dqTrust.issues', { count: total })
  const lowest = single
    ? ''
    : t('dqTrust.lowest', { score: formatNumber(d.lowest.trust_score), name: facilityShort(d.lowest.facility) })
  return (
    <Link
      to="/data"
      aria-label={t('dqTrust.indicatorAria', { score, scope, issues, lowest })}
      className={cn(
        'inline-flex min-h-11 items-center gap-2.5 rounded-lg border border-line bg-surface px-3 py-1 text-left hover:bg-surface-2',
        className,
      )}
    >
      <ShieldCheck className="size-4 shrink-0 text-brand" aria-hidden />
      <span className="flex flex-col leading-tight">
        <span className="text-xs text-muted">
          {t('dqTrust.indicatorLabel')} · {scope}
        </span>
        <span className="text-sm">
          <span className="font-semibold tabular-nums">{score}</span>
          <span className="text-xs text-muted"> {t('dqTrust.outOf')}</span>
          <span className="text-xs text-muted">
            {' · '}
            {issues}
            {lowest ? ` · ${lowest}` : ''}
          </span>
        </span>
      </span>
    </Link>
  )
}

/** One <dt>/<dd> pair for a facility facts list (Command Centre map drawer): "95 / 100 · 1 data issue". */
export function FacilityTrustFact({ facilityId }: { facilityId: number }) {
  const { t } = useTranslation()
  const q = useQualitySummary()
  const row = trustRows(q.data).find((r) => r.facility?.id === facilityId)
  if (!row) return null
  return (
    <div>
      <dt className="text-xs text-subtle">{t('dqTrust.title')}</dt>
      <dd className="font-medium">
        <span className="tabular-nums">{formatNumber(row.trust_score)}</span>
        <span className="text-xs text-muted">
          {' '}
          {t('dqTrust.outOf')} · {t('dqTrust.issues', { count: row.issues ?? 0 })}
        </span>
      </dd>
    </div>
  )
}

function detailText(issue: QualityIssue, t: ReturnType<typeof useTranslation>['t']): string[] {
  const out: string[] = []
  for (const [k, v] of Object.entries(issue.details ?? {})) {
    if (v === null || v === undefined || typeof v === 'object') continue
    const label = t(`dqTrust.detail.${k}`, { defaultValue: k.replace(/_/g, ' ') })
    // Row ids are references, not quantities: "#51112", no digit grouping.
    const val = k.endsWith('_id')
      ? `#${v}`
      : typeof v === 'number'
        ? formatNumber(v, Number.isInteger(v) ? 0 : 2)
        : String(v)
    out.push(`${label}: ${val}`)
  }
  return out
}

export function FacilityDataTrust({ facilityId, className }: { facilityId: number; className?: string }) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const user = useAuth((s) => s.user)
  // A facility-scoped user (pharmacist) looking at another facility: the API scopes quality data to their own
  // facility, so say so calmly instead of showing a missing score or a 403.
  const elsewhere = user?.scope === 'FACILITY' && user.facility_id !== facilityId
  const sq = useQualitySummary({ enabled: !elsewhere })
  const iq = useQualityIssues({ facility_id: facilityId, limit: 50 }, { enabled: !elsewhere })
  const row = trustRows(sq.data).find((r) => r.facility?.id === facilityId)
  const issues = Array.isArray(iq.data) ? iq.data : []
  const formula = typeof sq.data?.trust_formula === 'string' ? sq.data.trust_formula : null

  return (
    <SectionCard
      title={t('dqTrust.title')}
      icon={ShieldCheck}
      description={t('dqTrust.cardDesc')}
      className={className}
      actions={
        <Link to="/data" className={buttonClasses('ghost', 'sm', 'text-brand-ink')}>
          {t('dqTrust.allFacilities')}
          <ArrowRight className="size-4" aria-hidden />
        </Link>
      }
    >
      {elsewhere ? (
        <p className="flex items-start gap-2 text-sm text-muted">
          <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
          {t('dqTrust.scoped')}
        </p>
      ) : sq.isError ? (
        <ErrorState compact error={sq.error} title={t('dqTrust.error')} onRetry={() => sq.refetch()} />
      ) : sq.isLoading ? (
        <SkeletonText lines={4} />
      ) : (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-[minmax(0,17rem)_minmax(0,1fr)]">
          <div className="min-w-0 space-y-3">
            {row ? (
              <>
                <p className="flex items-baseline gap-1.5">
                  <span className="text-metric-sm tabular-nums">{formatNumber(row.trust_score)}</span>
                  <span className="text-sm text-muted">{t('dqTrust.outOf')}</span>
                </p>
                <div aria-hidden className="h-2 w-full overflow-hidden rounded-full bg-surface-2">
                  <div
                    className="h-full rounded-full bg-brand"
                    style={{ width: `${Math.max(0, Math.min(100, row.trust_score))}%` }}
                  />
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {SEVERITIES.map((s) => (
                    <span key={s} className="inline-flex items-center gap-1 text-sm">
                      <SeverityBadge severity={s} />
                      <span className="font-semibold tabular-nums">{formatNumber(row.by_severity?.[s] ?? 0)}</span>
                    </span>
                  ))}
                </div>
              </>
            ) : (
              <p className="text-sm text-muted">{t('dqTrust.notScored')}</p>
            )}
            <p className="text-xs text-muted">{t('dqTrust.explain')}</p>
            {formula && (
              <details className="group text-xs text-muted">
                <summary className="flex min-h-9 cursor-pointer list-none items-center gap-1.5 font-medium text-ink pointer-coarse:min-h-11">
                  <ChevronRight className="size-4 text-subtle group-open:rotate-90" aria-hidden />
                  {t('dqTrust.formula')}
                </summary>
                <code className="mt-1 block rounded-md bg-surface-2 px-2 py-1.5 font-mono text-[11px] leading-relaxed break-words text-ink">
                  {formula}
                </code>
              </details>
            )}
          </div>

          <div className="min-w-0 space-y-2">
            <h3 className="text-sm font-semibold">{t('dqTrust.issuesTitle')}</h3>
            {iq.isLoading ? (
              <SkeletonText lines={3} />
            ) : iq.isError ? (
              <ErrorState compact error={iq.error} title={t('dqTrust.error')} onRetry={() => iq.refetch()} />
            ) : issues.length === 0 ? (
              <p className="flex items-start gap-2 text-sm text-muted">
                <ShieldCheck className="mt-0.5 size-4 shrink-0 text-brand" aria-hidden />
                {t('dqTrust.noIssues')}
              </p>
            ) : (
              <ul className="divide-y divide-line rounded-lg border border-line">
                {issues.map((i) => (
                  <li key={i.id} className="space-y-1 px-3 py-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <SeverityBadge severity={i.severity} />
                      <span className="text-sm font-semibold">
                        {t(`dqTrust.kind.${i.kind}`, { defaultValue: i.kind })}
                      </span>
                      <span className="text-xs text-muted tabular-nums">{formatDate(i.date, lang)}</span>
                    </div>
                    {i.medicine && (
                      <div className="text-sm">
                        <MedicineName medicine={i.medicine} facilityId={facilityId} />
                      </div>
                    )}
                    <p className="text-xs text-muted">{t(`dqTrust.kindHelp.${i.kind}`, { defaultValue: '' })}</p>
                    {detailText(i, t).length > 0 && (
                      <p className="text-xs text-ink tabular-nums">{detailText(i, t).join(' · ')}</p>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <p className="flex items-start gap-2 text-xs text-muted">
              <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              {t('dqTrust.honest')}
            </p>
          </div>
        </div>
      )}
    </SectionCard>
  )
}
