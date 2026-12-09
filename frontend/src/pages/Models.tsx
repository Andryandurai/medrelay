// Models (plan 8.3 "Learn"): forecast accuracy summary (share beating seasonal-naive, median MASE, WAPE, P90
// coverage), the by-class breakdown, the per-series table, spike/outbreak precision and recall with recent signals,
// and the engine run history with step timings. Data: GET /models/metrics and GET /engine/runs.
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Activity, BrainCircuit, CircleCheck, CircleX, Gauge, Percent, Target, Trophy } from 'lucide-react'
import '@/components/models/i18n'
import { useModelMetrics } from '@/api/hooks'
import type { ModelSeries } from '@/api/types'
import { DataTable, type Column } from '@/components/DataTable'
import { FacilityName, MedicineName } from '@/components/EntityName'
import { KpiCard } from '@/components/KpiCard'
import { RunHistory } from '@/components/models/RunHistory'
import { SignalsPanel } from '@/components/models/SignalsPanel'
import { PageHeader } from '@/components/PageHeader'
import { SectionCard } from '@/components/SectionCard'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { SkeletonText } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatNumber, formatPercent } from '@/lib/format'

function Share({ value }: { value: number | null | undefined }) {
  const pct = typeof value === 'number' ? Math.max(0, Math.min(1, value)) : 0
  return (
    <span className="inline-flex items-center gap-2">
      <span className="h-2 w-20 rounded-full bg-surface-2" aria-hidden>
        <span className="block h-2 rounded-full bg-brand" style={{ width: `${pct * 100}%` }} />
      </span>
      <span className="tabular-nums">{formatPercent(value)}</span>
    </span>
  )
}

export default function Models() {
  const { t } = useTranslation()
  const q = useModelMetrics()
  const m = q.data
  const [search, setSearch] = useState('')
  const [cls, setCls] = useState('')

  const classes = useMemo(() => Object.entries(m?.by_class ?? {}).sort((a, b) => b[1].n - a[1].n), [m])
  const series = useMemo(() => {
    const s = search.trim().toLowerCase()
    return (m?.series ?? []).filter(
      (r) =>
        (!cls || r.demand_class === cls) &&
        (!s ||
          r.facility.name.toLowerCase().includes(s) ||
          (r.medicine.display_name || r.medicine.name).toLowerCase().includes(s)),
    )
  }, [m, search, cls])

  const columns: Column<ModelSeries>[] = [
    {
      key: 'medicine',
      header: t('models.medicine'),
      cell: (r) => <MedicineName medicine={r.medicine} facilityId={r.facility.id} />,
      sortValue: (r) => r.medicine.display_name,
      className: 'max-w-64',
    },
    {
      key: 'facility',
      header: t('models.facility'),
      cell: (r) => <FacilityName facility={r.facility} />,
      sortValue: (r) => r.facility.name,
      className: 'max-w-52',
    },
    { key: 'class', header: t('models.class'), cell: (r) => r.demand_class, sortValue: (r) => r.demand_class },
    { key: 'model', header: t('models.model'), cell: (r) => <span className="text-xs">{r.model}</span>, sortValue: (r) => r.model },
    {
      key: 'mase',
      header: t('models.mase'),
      cell: (r) => <span className="tabular-nums">{formatNumber(r.mase, 2)}</span>,
      sortValue: (r) => r.mase,
      align: 'right',
    },
    {
      key: 'wape',
      header: t('models.wapeCol'),
      cell: (r) => <span className="tabular-nums">{formatPercent(r.wape)}</span>,
      sortValue: (r) => r.wape,
      align: 'right',
    },
    {
      key: 'p90',
      header: t('models.p90'),
      cell: (r) => <span className="tabular-nums">{formatPercent(r.p90_coverage)}</span>,
      sortValue: (r) => r.p90_coverage,
      align: 'right',
    },
    {
      key: 'beats',
      header: t('models.beats'),
      cell: (r) =>
        r.beats_naive ? (
          <span className="inline-flex items-center gap-1 text-low-fg">
            <CircleCheck className="size-4" aria-hidden />
            {t('models.yes')}
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 text-muted">
            <CircleX className="size-4" aria-hidden />
            {t('models.no')}
          </span>
        ),
      sortValue: (r) => (r.beats_naive ? 1 : 0),
    },
  ]

  return (
    <>
      <PageHeader title={t('nav.models')} icon={BrainCircuit} description={t('models.description')} />

      {q.isError ? (
        <div className="rounded-xl border border-line bg-surface">
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        </div>
      ) : (
        <div className="space-y-5">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <KpiCard
              label={t('models.beatsNaive')}
              value={m?.share_beating_naive}
              format={(n) => formatPercent(n)}
              hint={m ? t('models.beatsNaiveHint', { n: m.n_series }) : undefined}
              icon={Trophy}
              loading={q.isLoading}
            />
            <KpiCard
              label={t('models.medianMase')}
              value={m?.median_mase}
              format={(n) => formatNumber(n, 2)}
              hint={t('models.medianMaseHint')}
              icon={Gauge}
              loading={q.isLoading}
            />
            <KpiCard
              label={t('models.wape')}
              value={m?.mean_wape}
              format={(n) => formatPercent(n)}
              hint={t('models.wapeHint')}
              icon={Percent}
              loading={q.isLoading}
            />
            <KpiCard
              label={t('models.coverage')}
              value={m?.mean_p90_coverage}
              format={(n) => formatPercent(n)}
              hint={t('models.coverageHint')}
              icon={Target}
              loading={q.isLoading}
            />
          </div>

          {m && m.n_series === 0 && (
            <div className="rounded-xl border border-line bg-surface">
              <EmptyState icon={BrainCircuit} title={t('models.empty')} />
            </div>
          )}

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
            <SectionCard title={t('models.byClass')} description={t('models.byClassHint')} bodyClassName="p-0">
              {q.isLoading ? (
                <SkeletonText lines={4} className="p-4" />
              ) : classes.length === 0 ? (
                <EmptyState compact title={t('common.empty')} />
              ) : (
                <div className="relative overflow-x-auto">
                  <table className="w-full text-sm">
                    <caption className="sr-only">{t('models.byClass')}</caption>
                    <thead className="bg-surface-2/70 text-xs text-muted">
                      <tr>
                        <th scope="col" className="px-3 py-2.5 text-left font-semibold">
                          {t('models.class')}
                        </th>
                        <th scope="col" className="px-3 py-2.5 text-right font-semibold">
                          {t('models.n')}
                        </th>
                        <th scope="col" className="px-3 py-2.5 text-right font-semibold">
                          {t('models.medianMase')}
                        </th>
                        <th scope="col" className="px-3 py-2.5 text-left font-semibold">
                          {t('models.share')}
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {classes.map(([name, c]) => (
                        <tr key={name} className="border-t border-line">
                          <th scope="row" className="px-3 py-2.5 text-left font-medium">
                            {name}
                          </th>
                          <td className="px-3 py-2.5 text-right tabular-nums">{formatNumber(c.n)}</td>
                          <td className="px-3 py-2.5 text-right tabular-nums">{formatNumber(c.median_mase, 2)}</td>
                          <td className="px-3 py-2.5">
                            <Share value={c.share_beating_naive} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </SectionCard>

            <SectionCard title={t('models.spikes')} description={t('models.spikesHint')} icon={Activity}>
              {q.isLoading ? <SkeletonText lines={5} /> : m && <SignalsPanel evalData={m.spike_eval} signals={m.signals} />}
            </SectionCard>
          </div>

          <SectionCard
            title={t('models.series')}
            description={
              m ? `${t('models.seriesHint')} ${t('models.shown', { shown: series.length, total: m.series.length })}` : t('models.seriesHint')
            }
            bodyClassName="p-0"
            actions={
              <>
                <Input
                  type="search"
                  aria-label={t('models.search')}
                  placeholder={t('models.search')}
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="w-60"
                />
                <Select
                  aria-label={t('models.class')}
                  className="w-40"
                  placeholder={t('models.allClasses')}
                  options={classes.map(([name]) => ({ value: name, label: name }))}
                  value={cls}
                  onChange={(e) => setCls(e.target.value)}
                />
              </>
            }
          >
            <div className="max-h-[32rem] overflow-y-auto">
              <DataTable
                columns={columns}
                rows={m ? series : undefined}
                rowKey={(r) => `${r.facility.id}-${r.medicine.id}`}
                loading={q.isLoading}
                initialSort={{ key: 'mase', dir: 'desc' }}
                caption={t('models.series')}
                stickyHeader
                dense
              />
            </div>
          </SectionCard>

          <SectionCard title={t('models.runs')} description={t('models.runsHint')} bodyClassName="p-0">
            <RunHistory />
          </SectionCard>
        </div>
      )}
    </>
  )
}
