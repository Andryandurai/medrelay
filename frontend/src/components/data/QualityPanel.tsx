// Data-quality tab of Data & trust (docs/engines/signals.md 2.6): counts by severity and kind (GET /quality/summary),
// per-facility trust scores as a bar list (lowest first, with the formula text from the API), stale facilities
// (GET /facilities freshness + the stale_after_days setting) and the issue table (GET /quality/issues, filterable).
// Read-only for every role; the API scopes pharmacists to their own facility. Severity uses neutral chips with
// distinct icons (risk colours stay reserved for stock-out risk).
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CircleAlert, Clock3, Gauge, Info, ListChecks, OctagonAlert } from 'lucide-react'
import { useFacilities, useQualityIssues, useQualitySummary, useSettings } from '@/api/hooks'
import type { QualityFilters, QualityIssue, QualitySeverity } from '@/api/types'
import { FacilityName, MedicineName } from '@/components/EntityName'
import { SectionCard } from '@/components/SectionCard'
import { Badge } from '@/components/ui/badge'
import { Select } from '@/components/ui/select'
import { SkeletonTable, SkeletonText } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatDate, formatNumber } from '@/lib/format'
import { DataTrustMethodNotes } from './MethodNotes'
import './i18n'

const SEVERITIES: QualitySeverity[] = ['HIGH', 'MEDIUM', 'LOW']
const KINDS = [
  'NEGATIVE_BALANCE',
  'ISSUE_EXCEEDS_STOCK',
  'BALANCE_MISMATCH',
  'EXPIRY_BEFORE_RECEIPT',
  'LARGE_ADJUSTMENT',
  'CONSUMPTION_OUTLIER',
  'STALE_FACILITY',
  'FUTURE_DATED',
]
const DETAIL_KEYS = [
  'qty',
  'days_of_demand',
  'robust_z',
  'ledger_id',
  'min_balance',
  'days_negative',
  'issued',
  'balance_before',
  'batch_id',
  'ledger_sum',
  'qty_on_hand',
  'expiry_date',
  'received_on',
  'lot_no',
  'qty_issued',
  'unmet_qty',
  'series_median',
  'occurrences',
  'reason',
  'days_since_update',
  'stale_after_days',
  'source',
  'rows',
]
const SEV_ICON = { HIGH: OctagonAlert, MEDIUM: CircleAlert, LOW: Info } as const

export function SeverityChip({ severity }: { severity: string }) {
  const { t } = useTranslation()
  const Icon = SEV_ICON[severity as QualitySeverity] ?? Info
  return (
    <Badge
      tone={severity === 'HIGH' ? 'outline' : 'neutral'}
      className={severity === 'HIGH' ? 'font-semibold text-ink' : undefined}
    >
      <Icon className="size-3.5" aria-hidden />
      {SEVERITIES.includes(severity as QualitySeverity) ? t(`dataTrust.quality.severity.${severity}`) : severity}
    </Badge>
  )
}

/** Label for a data-quality issue kind (unknown kinds show as sent). */
function useQualityKindLabel() {
  const { t } = useTranslation()
  return (kind: string) => (KINDS.includes(kind) ? t(`dataTrust.quality.kind.${kind}`) : kind)
}

function detailValue(key: string, v: unknown, lang: string): string {
  if (typeof v === 'number' && key.endsWith('_id')) return String(v) // ids are not quantities: no digit grouping
  if (typeof v === 'number') return formatNumber(v, Number.isInteger(v) ? 0 : 2)
  if (typeof v === 'string') return /^\d{4}-\d{2}-\d{2}$/.test(v) ? formatDate(v, lang) : v
  if (typeof v === 'boolean') return String(v)
  return v === null || v === undefined ? '—' : JSON.stringify(v)
}

function Details({ details }: { details: Record<string, unknown> }) {
  const { t, i18n } = useTranslation()
  const entries = Object.entries(details ?? {})
  if (entries.length === 0) return <span className="text-subtle">—</span>
  return (
    <dl className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs">
      {entries.map(([k, v]) => (
        <div key={k} className="inline-flex gap-1">
          <dt className="text-subtle">{DETAIL_KEYS.includes(k) ? t(`dataTrust.quality.detail.${k}`) : k}</dt>
          <dd className="font-medium text-ink tabular-nums">{detailValue(k, v, i18n.language)}</dd>
        </div>
      ))}
    </dl>
  )
}

function TrustBars() {
  const { t } = useTranslation()
  const q = useQualitySummary()
  if (q.isError) return <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
  if (!q.data) return <SkeletonText lines={6} />
  const list = q.data.facilities
  return (
    <div>
      <ol className="grid gap-x-10 gap-y-3 md:grid-cols-2" aria-label={t('dataTrust.quality.trust')}>
        {list.map((f) => {
          const score = Math.max(0, Math.min(100, f.trust_score))
          return (
            <li
              key={f.facility.id}
              className="grid grid-cols-[minmax(0,1fr)_auto] content-start items-center gap-x-3 gap-y-1"
              aria-label={t('dataTrust.quality.trustAria', {
                facility: f.facility.name,
                score: formatNumber(f.trust_score, 1),
                count: f.issues,
              })}
            >
              <FacilityName facility={f.facility} className="text-sm" />
              <span className="text-sm font-semibold text-ink tabular-nums">
                {formatNumber(f.trust_score, 1)}
                <span className="text-xs font-normal text-subtle"> / 100</span>
              </span>
              <div className="col-span-2 h-1.5 overflow-hidden rounded-full bg-surface-2" aria-hidden>
                <div className="h-full rounded-full bg-subtle/60" style={{ width: `${score}%` }} />
              </div>
              {f.issues > 0 && (
                <span className="col-span-2 text-xs text-muted tabular-nums">
                  {t('dataTrust.quality.issuesCount', { count: f.issues })}
                  {' · '}
                  {SEVERITIES.filter((s) => (f.by_severity?.[s] ?? 0) > 0)
                    .map((s) => `${t(`dataTrust.quality.severity.${s}`)} ${f.by_severity[s]}`)
                    .join(', ')}
                </span>
              )}
            </li>
          )
        })}
      </ol>
      <p className="mt-3 text-xs text-muted">
        <span className="font-semibold text-subtle">{t('dataTrust.quality.formula')}: </span>
        <span className="font-mono">{q.data.trust_formula}</span>
      </p>
    </div>
  )
}

function StaleFacilities() {
  const { t, i18n } = useTranslation()
  const facs = useFacilities()
  const settings = useSettings()
  const staleAfter = settings.data?.params?.stale_after_days
  if (facs.isError) return <ErrorState compact error={facs.error} onRetry={() => facs.refetch()} />
  if (!facs.data) return <SkeletonText lines={3} />
  const stale = facs.data
    .filter((f) => f.freshness === 'STALE')
    .sort((a, b) => (b.freshness_days ?? Number.POSITIVE_INFINITY) - (a.freshness_days ?? Number.POSITIVE_INFINITY))
  if (stale.length === 0)
    return (
      <p className="flex items-start gap-2 text-sm text-muted">
        <ListChecks className="mt-0.5 size-4 shrink-0 text-brand-ink" aria-hidden />
        {staleAfter !== undefined
          ? t('dataTrust.quality.staleNone', { count: facs.data.length, days: staleAfter })
          : t('dataTrust.quality.staleNoneNoDays', { count: facs.data.length })}
      </p>
    )
  return (
    <ul className="divide-y divide-line">
      {stale.map((f) => (
        <li key={f.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
          <FacilityName facility={f} className="text-sm" />
          <span className="inline-flex items-center gap-1.5 text-xs text-muted tabular-nums">
            <Clock3 className="size-3.5" aria-hidden />
            {f.freshness_days !== null
              ? t('dataTrust.quality.daysWithout', { count: f.freshness_days })
              : t('dataTrust.quality.never')}
            {f.last_data_update &&
              ` · ${t('dataTrust.quality.lastUpdate', { date: formatDate(f.last_data_update, i18n.language) })}`}
          </span>
        </li>
      ))}
    </ul>
  )
}

function IssuesTable() {
  const { t, i18n } = useTranslation()
  const kindLabel = useQualityKindLabel()
  const summary = useQualitySummary()
  const [severity, setSeverity] = useState('')
  const [kind, setKind] = useState('')
  const [facility, setFacility] = useState('')
  const filters: QualityFilters = useMemo(
    () => ({
      limit: 500,
      ...(severity ? { severity } : {}),
      ...(kind ? { kind } : {}),
      ...(facility ? { facility_id: Number(facility) } : {}),
    }),
    [severity, kind, facility],
  )
  const q = useQualityIssues(filters, { keepPrevious: true })
  const kinds = Object.keys(summary.data?.by_kind ?? {}).sort()
  const facs = summary.data?.facilities ?? []
  const narrowed = !!(severity || kind || facility)
  return (
    <SectionCard
      title={t('dataTrust.quality.issues')}
      description={q.data ? t('dataTrust.quality.issuesShown', { count: q.data.length }) : undefined}
      icon={ListChecks}
      bodyClassName="p-0"
      actions={
        <>
          <Select
            aria-label={t('dataTrust.quality.severityFilter')}
            className="w-40"
            placeholder={t('dataTrust.quality.allSeverities')}
            options={SEVERITIES.map((s) => ({ value: s, label: t(`dataTrust.quality.severity.${s}`) }))}
            value={severity}
            onChange={(e) => setSeverity(e.target.value)}
          />
          {kinds.length > 0 && (
            <Select
              aria-label={t('dataTrust.quality.kindFilter')}
              className="w-48"
              placeholder={t('dataTrust.quality.allKinds')}
              options={kinds.map((k) => ({ value: k, label: kindLabel(k) }))}
              value={kind}
              onChange={(e) => setKind(e.target.value)}
            />
          )}
          {facs.length > 1 && (
            <Select
              aria-label={t('dataTrust.quality.facilityFilter')}
              className="w-56"
              placeholder={t('dataTrust.quality.allFacilities')}
              options={facs.map((f) => ({ value: f.facility.id, label: f.facility.name }))}
              value={facility}
              onChange={(e) => setFacility(e.target.value)}
            />
          )}
        </>
      }
    >
      {q.isError ? (
        <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data ? (
        <SkeletonTable rows={3} cols={5} />
      ) : q.data.length === 0 ? (
        <EmptyState
          compact
          icon={ListChecks}
          title={narrowed ? t('dataTrust.quality.emptyFiltered') : t('dataTrust.quality.none')}
        />
      ) : (
        <div className="max-h-[32rem] overflow-auto">
          <table className="w-full border-collapse text-sm">
            <caption className="sr-only">{t('dataTrust.quality.issues')}</caption>
            <thead className="sticky top-0 z-10 bg-surface-2 text-xs text-muted">
              <tr>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  {t('dataTrust.quality.severityCol')}
                </th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  {t('dataTrust.quality.kindCol')}
                </th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  {t('dataTrust.quality.where')}
                </th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  {t('dataTrust.quality.date')}
                </th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  {t('dataTrust.quality.details')}
                </th>
              </tr>
            </thead>
            <tbody>
              {q.data.map((i: QualityIssue) => (
                <tr key={i.id} className="border-t border-line align-top">
                  <td className="px-3 py-2">
                    <SeverityChip severity={i.severity} />
                  </td>
                  <td className="px-3 py-2 font-medium">{kindLabel(i.kind)}</td>
                  <td className="max-w-72 px-3 py-2">
                    <FacilityName facility={i.facility} className="text-sm" />
                    {i.medicine && (
                      <div className="mt-0.5 text-xs text-muted">
                        <MedicineName medicine={i.medicine} facilityId={i.facility?.id ?? null} />
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap text-muted tabular-nums">
                    {formatDate(i.date, i18n.language)}
                  </td>
                  <td className="px-3 py-2">
                    <Details details={i.details} />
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

function SummaryStrip() {
  const { t } = useTranslation()
  const kindLabel = useQualityKindLabel()
  const q = useQualitySummary()
  if (q.isError) return <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
  if (!q.data) return <SkeletonText lines={2} />
  const d = q.data
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-2 rounded-xl border border-line bg-surface px-4 py-3 shadow-card">
      <span className="text-metric-sm tabular-nums">{t('dataTrust.quality.total', { count: d.total })}</span>
      <ul className="flex flex-wrap items-center gap-1.5" aria-label={t('dataTrust.quality.bySeverity')}>
        {SEVERITIES.map((s) => (
          <li key={s} className="inline-flex items-center gap-1">
            <SeverityChip severity={s} />
            <span className="text-sm font-semibold tabular-nums">{formatNumber(d.by_severity?.[s] ?? 0)}</span>
          </li>
        ))}
      </ul>
      {Object.keys(d.by_kind ?? {}).length > 0 && (
        <ul className="flex flex-wrap items-center gap-1.5" aria-label={t('dataTrust.quality.byKind')}>
          {Object.entries(d.by_kind)
            .sort((a, b) => b[1] - a[1])
            .map(([k, n]) => (
              <li key={k}>
                <Badge tone="outline">
                  {kindLabel(k)} · {formatNumber(n)}
                </Badge>
              </li>
            ))}
        </ul>
      )}
      {d.run_id && (
        <span className="ml-auto font-mono text-xs text-subtle">{t('dataTrust.quality.run', { id: d.run_id })}</span>
      )}
    </div>
  )
}

export function QualityPanel() {
  const { t } = useTranslation()
  return (
    <div className="space-y-5">
      <SummaryStrip />
      <SectionCard title={t('dataTrust.quality.trust')} description={t('dataTrust.quality.trustHint')} icon={Gauge}>
        <TrustBars />
      </SectionCard>
      <IssuesTable />
      <SectionCard title={t('dataTrust.quality.stale')} description={t('dataTrust.quality.staleHint')} icon={Clock3}>
        <StaleFacilities />
      </SectionCard>
      <DataTrustMethodNotes
        items={[t('dataTrust.notes.qualitySeed'), t('dataTrust.notes.qualityCap'), t('dataTrust.notes.qualityStale')]}
      />
    </div>
  )
}
