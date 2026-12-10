// ChangeDigest: the Time Machine's before/after story. ScenarioLab takes a Snapshot from the query
// cache BEFORE '+1 day', '+7 days', Play or a scenario toggle, and another AFTER the mutation (refetching the same
// keys), then renders this card until the next action (or 'Clear').
// Snapshot sources (identical keys to the Command Centre, so the cache is shared, 4.7):
//   - GET /dashboard/summary KPIs: facilities_at_risk, critical_medicines, expiry_value_30d_inr, pending_approvals;
//   - risk_level of every labelled pair (Facility A/B/C x Medicine X/Y/Z) via useInventory({ facility_id });
//   - the count of OUTBREAK signals, only if GET /models/metrics is already cached.
// Every number shown is an API value or the difference of two API values. After values count up from the before
// value (600 ms; instant under reduced motion). Risk rows use a risk Delta (up red, down green), pending approvals a
// neutral one. Labelled pairs whose level changed show RiskChip(before) -> RiskChip(after), linked to the medicine
// page. After an advance that raised risk, one calm line explains why (DECISIONS D32: the time machine only applies
// routine monthly replenishment; proposals and POs wait for a person to approve them).
// Exports: ChangeDigest({ digest, onClear }), useChangeSnapshot() -> { take(), refreshAfter() }, types.
import { useCallback } from 'react'
import { useQueries, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowRight, History, Info, X } from 'lucide-react'
import { api } from '@/api/client'
import { qk, useFacilities } from '@/api/hooks'
import type { DashboardKpis, DashboardOut, FacilityRef, InventoryRow, Level, MedicineRef, ModelsOut } from '@/api/types'
import { Delta, useCountUp } from '@/components/KpiCard'
import { RiskChip } from '@/components/RiskChip'
import { Button } from '@/components/ui/button'
import { formatDate, formatINR, formatNumber, formatShortDate } from '@/lib/format'
import { cn } from '@/lib/utils'

export type PairSnap = { facility: FacilityRef; medicine: MedicineRef; level: Level | null }
export type Snapshot = { kpis: DashboardKpis | null; pairs: Record<string, PairSnap>; outbreaks: number | null }
export type DigestAction =
  { kind: 'advance'; days: number; from: string; to: string } | { kind: 'scenario'; name: string; active: boolean }
export type DigestData = { id: number; action: DigestAction; runMs: number | null; before: Snapshot; after: Snapshot }

/** Mounts the labelled facilities' inventory queries (shared with Scenario 0 card) and reads/refreshes snapshots. */
export function useChangeSnapshot() {
  const qc = useQueryClient()
  const facilities = useFacilities()
  const labelled = (facilities.data ?? []).filter((f) => !!f.label)
  useQueries({
    queries: labelled.map((f) => ({
      queryKey: qk.inventory({ facility_id: f.id }),
      queryFn: () => api.get<InventoryRow[]>('/inventory', { facility_id: f.id }),
    })),
  })
  const ids = labelled.map((f) => f.id).join(',')

  const take = useCallback((): Snapshot => {
    const dash = qc.getQueryData<DashboardOut>(qk.dashboard())
    const pairs: Record<string, PairSnap> = {}
    for (const id of ids ? ids.split(',').map(Number) : []) {
      const rows = qc.getQueryData<InventoryRow[]>(qk.inventory({ facility_id: id })) ?? []
      for (const r of rows) {
        if (!r.facility.label || !r.medicine.label) continue
        pairs[`${r.facility.id}-${r.medicine.id}`] = { facility: r.facility, medicine: r.medicine, level: r.risk_level }
      }
    }
    const models = qc.getQueryData<ModelsOut>(qk.models())
    const outbreaks = models ? models.signals.filter((s) => s.kind === 'OUTBREAK').length : null
    return { kpis: dash?.kpis ?? null, pairs, outbreaks }
  }, [qc, ids])

  /** After a mutation: refetch the snapshot keys the global invalidation left stale, then read them. */
  const refreshAfter = useCallback(async (): Promise<Snapshot> => {
    const keys = [
      qk.dashboard(),
      qk.models(),
      ...(ids ? ids.split(',').map((id) => qk.inventory({ facility_id: Number(id) })) : []),
    ]
    await Promise.all(
      keys.map((queryKey) =>
        qc.refetchQueries({
          queryKey,
          exact: true,
          predicate: (q) => q.state.isInvalidated || q.state.data === undefined,
        }),
      ),
    )
    return take()
  }, [qc, ids, take])

  return { take, refreshAfter }
}

type KpiRowKey = 'facilities_at_risk' | 'critical_medicines' | 'expiry_value_30d_inr' | 'pending_approvals'
const KPI_ROWS: { key: KpiRowKey; trend: 'risk' | 'neutral' }[] = [
  { key: 'facilities_at_risk', trend: 'risk' },
  { key: 'critical_medicines', trend: 'risk' },
  { key: 'expiry_value_30d_inr', trend: 'risk' },
  { key: 'pending_approvals', trend: 'neutral' },
]

function DigestRow({
  label,
  before,
  after,
  trend,
  format,
}: {
  label: string
  before: number
  after: number
  trend: 'risk' | 'neutral'
  format: (n: number) => string
}) {
  const { t } = useTranslation()
  const counted = useCountUp(after, 600, 0, before)
  const shown = counted === null ? after : Number.isInteger(after) ? Math.round(counted) : counted
  return (
    <li className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 rounded-lg border border-line px-3 py-2">
      <span className="text-sm text-muted">{label}</span>
      <span className="flex items-baseline gap-2">
        <span className="sr-only">
          {t('sim.digest.rowSr', { label, before: format(before), after: format(after) })}
        </span>
        <span aria-hidden className="text-sm text-subtle tabular-nums">
          {format(before)} →
        </span>
        <span aria-hidden className="text-metric-sm tabular-nums">
          {format(shown)}
        </span>
        {after === before ? (
          <span className="text-xs text-subtle">{t('sim.digest.same')}</span>
        ) : (
          <Delta delta={after - before} trend={trend} />
        )}
      </span>
    </li>
  )
}

function rangeText(from: string, to: string, lang: string): { from: string; to: string } {
  const sameYear = from.slice(0, 4) === to.slice(0, 4)
  return { from: sameYear ? formatShortDate(from, lang) : formatDate(from, lang), to: formatDate(to, lang) }
}

const SEVERITY: Record<string, number> = { LOW: 0, MEDIUM: 1, HIGH: 2, CRITICAL: 3 }

export function ChangeDigest({
  digest,
  onClear,
  className,
}: {
  digest: DigestData | null
  onClear: () => void
  className?: string
}) {
  const { t, i18n } = useTranslation()
  return (
    <div aria-live="polite" className={className}>
      {digest && (
        <section
          key={digest.id}
          aria-labelledby="change-digest-title"
          className="animate-slide-up rounded-xl border border-line bg-surface p-4 shadow-card"
        >
          <DigestBody digest={digest} onClear={onClear} lang={i18n.language} t={t} />
        </section>
      )}
    </div>
  )
}

function DigestBody({
  digest,
  onClear,
  lang,
  t,
}: {
  digest: DigestData
  onClear: () => void
  lang: string
  t: ReturnType<typeof useTranslation>['t']
}) {
  const { action, before, after } = digest
  const headline =
    action.kind === 'advance'
      ? t('sim.digest.headAdvance', { count: action.days, ...rangeText(action.from, action.to, lang) })
      : t(action.active ? 'sim.scenarioOn' : 'sim.scenarioOff', { name: action.name })
  const secs = digest.runMs !== null ? formatNumber(digest.runMs / 1000, 1) : null

  const kpiRows =
    before.kpis && after.kpis
      ? KPI_ROWS.map((r) => ({ ...r, before: before.kpis![r.key], after: after.kpis![r.key] }))
      : []
  const changedPairs = Object.entries(after.pairs)
    .filter(([k, p]) => before.pairs[k] && before.pairs[k].level !== p.level)
    .map(([k, p]) => ({ key: k, before: before.pairs[k].level, after: p }))
  const riskUp =
    kpiRows.some((r) => r.trend === 'risk' && r.key !== 'expiry_value_30d_inr' && r.after > r.before) ||
    changedPairs.some((p) => (SEVERITY[p.after.level ?? 'LOW'] ?? 0) > (SEVERITY[p.before ?? 'LOW'] ?? 0))
  const explainWhy = action.kind === 'advance' && riskUp && (after.kpis?.pending_approvals ?? 0) > 0

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 items-start gap-3">
          <span
            aria-hidden
            className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg bg-surface-2 text-muted"
          >
            <History className="size-4.5" />
          </span>
          <div className="min-w-0">
            {/* The guided demo's last step says: press +7 days and read "What changed". */}
            <p className="text-[11px] font-semibold tracking-wider text-subtle uppercase">{t('sim.digest.eyebrow')}</p>
            <h2 id="change-digest-title" className="text-base font-semibold tabular-nums">
              {headline}
            </h2>
            {secs && <p className="text-xs text-muted tabular-nums">{t('sim.digest.ranIn', { s: secs })}</p>}
          </div>
        </div>
        <Button variant="ghost" size="sm" onClick={onClear}>
          <X className="size-4" aria-hidden />
          {t('sim.digest.clear')}
        </Button>
      </div>

      {kpiRows.length > 0 && (
        <ul className="mt-3 grid gap-2 sm:grid-cols-2">
          {kpiRows.map((r) => (
            <DigestRow
              key={r.key}
              label={t(`sim.digest.kpi.${r.key}`)}
              before={r.before}
              after={r.after}
              trend={r.trend}
              format={
                r.key === 'expiry_value_30d_inr' ? (n) => formatINR(n, { compact: true }) : (n) => formatNumber(n)
              }
            />
          ))}
          {before.outbreaks !== null && after.outbreaks !== null && (
            <DigestRow
              label={t('sim.digest.outbreaks')}
              before={before.outbreaks}
              after={after.outbreaks}
              trend="risk"
              format={(n) => formatNumber(n)}
            />
          )}
        </ul>
      )}

      {changedPairs.length > 0 && (
        <div className="mt-3">
          <h3 className="mb-1.5 text-xs font-semibold tracking-wider text-subtle uppercase">
            {t('sim.digest.pairsTitle')}
          </h3>
          <ul className="flex flex-wrap gap-2">
            {changedPairs.map((p) => (
              <li key={p.key}>
                <Link
                  to={`/medicine/${p.after.facility.id}/${p.after.medicine.id}`}
                  className="inline-flex min-h-11 flex-wrap items-center gap-2 rounded-lg border border-line px-3 py-1.5 text-sm hover:border-brand/50 hover:bg-surface-2"
                >
                  <span className="font-medium">
                    {t('sim.digest.pair', { f: p.after.facility.label, m: p.after.medicine.label })}
                  </span>
                  <RiskChip level={p.before} size="sm" />
                  <ArrowRight className="size-3.5 text-subtle" aria-hidden />
                  <span className="sr-only">{t('sim.digest.to')}</span>
                  <RiskChip level={p.after.level} size="sm" />
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}

      {explainWhy && (
        <p className={cn('mt-3 flex items-start gap-2 rounded-lg bg-surface-2 px-3 py-2 text-sm text-muted')}>
          <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span>
            {t('sim.digest.why')}{' '}
            <Link to="/redistribution" className="font-medium text-brand-ink underline underline-offset-2">
              {t('sim.digest.openStudio')}
            </Link>
          </span>
        </p>
      )}
    </>
  )
}
