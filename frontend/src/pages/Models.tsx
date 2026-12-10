// Models ("Learn"): forecast quality told as a story a technical judge can check, and the
// outbreak detectors compared on one ground truth. Data: GET /models/metrics (tiles, calibration, FVA, model
// selection, nested selection evaluation, per-series table), GET /models/backtest/{f}/{m} (backtest viewer,
// default Facility A x Medicine X or the pharmacist's own facility), GET /signals/eval (detector comparison),
// GET /signals (recent signals with scan / EWMA / rule details) and GET /engine/runs (run history).
// Honest negatives (selection ties the class rule; DM is roughly a 10% test; scan look-ahead fixed; scan null
// slightly anti-conservative; in-sample ground truth) are shown as calm Method notes. The calibration chart carries
// data-tour 'tour-models-calibration'. Every number comes from the API; all data is simulated.
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation, useSearchParams } from 'react-router-dom'
import {
  Activity,
  BrainCircuit,
  CircleCheck,
  CircleX,
  FlaskConical,
  Gauge,
  LineChart,
  Sigma,
  Sparkles,
  Target,
} from 'lucide-react'
import '@/components/models/i18n'
import { useModelMetrics, useSignalsEval } from '@/api/hooks'
import type { ModelSeries } from '@/api/types'
import { DataTable, type Column } from '@/components/DataTable'
import { FacilityName, MedicineName } from '@/components/EntityName'
import { KpiCard } from '@/components/KpiCard'
import { BacktestViewer, type SeriesKey } from '@/components/models/BacktestViewer'
import { CalibrationPanel } from '@/components/models/CalibrationPanel'
import { DetectorComparison } from '@/components/models/DetectorComparison'
import { FvaHistogram, ModelSelectionBars, NestedSelection } from '@/components/models/ForecastQuality'
import { MethodNotes } from '@/components/models/MethodNotes'
import { RecentSignals } from '@/components/models/RecentSignals'
import { RunHistory } from '@/components/models/RunHistory'
import { PageHeader } from '@/components/PageHeader'
import { SectionCard } from '@/components/SectionCard'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { SkeletonText } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatNumber, formatPercent, formatSignedPercent } from '@/lib/format'
import { prefersReducedMotion } from '@/lib/utils'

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

/** Default backtest series: Facility A x Medicine X when visible, else a labelled series, else the first. */
function defaultSeries(series: ModelSeries[]): SeriesKey | null {
  const pick =
    series.find((s) => s.facility.label === 'A' && s.medicine.label === 'X') ??
    series.find((s) => s.facility.label && s.medicine.label) ??
    series.find((s) => s.medicine.label) ??
    series[0]
  return pick ? { facilityId: pick.facility.id, medicineId: pick.medicine.id } : null
}

export default function Models() {
  const { t } = useTranslation()
  const q = useModelMetrics()
  const m = q.data
  const det = useSignalsEval()
  const [search, setSearch] = useState('')
  const [cls, setCls] = useState('')
  const [picked, setPicked] = useState<SeriesKey | null>(null)
  // Deep link from the medicine detail backtest card: /models?facility_id=F&medicine_id=M#backtest preselects that
  // series (only when it is in the caller's scoped series list) and scrolls to the viewer once the data is in.
  const [params] = useSearchParams()
  const { hash } = useLocation()
  const linked = useMemo<SeriesKey | null>(() => {
    const facilityId = Number(params.get('facility_id'))
    const medicineId = Number(params.get('medicine_id'))
    if (!m || !facilityId || !medicineId) return null
    return m.series.some((s) => s.facility.id === facilityId && s.medicine.id === medicineId)
      ? { facilityId, medicineId }
      : null
  }, [m, params])
  const selected = picked ?? linked ?? (m ? defaultSeries(m.series) : null)
  const scrolled = useRef(false)
  useEffect(() => {
    if (hash !== '#backtest' || !m || scrolled.current) return
    scrolled.current = true
    requestAnimationFrame(() =>
      document.getElementById('backtest')?.scrollIntoView?.({ behavior: 'auto', block: 'start' }),
    )
  }, [hash, m])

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

  const openInViewer = (r: ModelSeries) => {
    setPicked({ facilityId: r.facility.id, medicineId: r.medicine.id })
    document
      .getElementById('backtest')
      ?.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' })
  }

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
    {
      key: 'model',
      header: t('models.model'),
      cell: (r) => <span className="text-xs whitespace-nowrap">{r.model}</span>,
      sortValue: (r) => r.model,
    },
    {
      key: 'fva',
      header: t('models.table.fva'),
      cell: (r) => <span className="tabular-nums">{formatSignedPercent(r.fva_pct, 1)}</span>,
      sortValue: (r) => r.fva_pct ?? -1e9,
      align: 'right',
    },
    {
      key: 'pinball',
      header: t('models.table.pinball'),
      cell: (r) => <span className="tabular-nums">{formatNumber(r.pinball_mean, 3)}</span>,
      sortValue: (r) => r.pinball_mean ?? 1e9,
      align: 'right',
    },
    {
      key: 'mase',
      header: t('models.mase'),
      cell: (r) => <span className="tabular-nums">{formatNumber(r.mase, 2)}</span>,
      sortValue: (r) => r.mase,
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
          <span className="inline-flex items-center gap-1 text-brand-ink">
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
      <PageHeader title={t('nav.models')} icon={BrainCircuit} description={t('models.depthDescription')} />

      <p
        role="note"
        className="mb-4 inline-flex items-center gap-1.5 rounded-full border border-line-strong bg-surface-2 px-2.5 py-1 text-xs font-semibold text-muted"
      >
        <FlaskConical className="size-3.5" aria-hidden />
        {t('models.simulatedNote')}
      </p>

      {q.isError ? (
        <div className="rounded-xl border border-line bg-surface">
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        </div>
      ) : (
        <div className="space-y-5">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <KpiCard
              label={t('models.tiles.fva')}
              value={m?.fva?.median ?? null}
              format={(n) => formatSignedPercent(n, 1)}
              hint={
                m?.fva
                  ? t('models.tiles.fvaHint', { n: m.fva.n, pos: formatPercent(m.fva.share_positive, 1) })
                  : undefined
              }
              icon={Sparkles}
              loading={q.isLoading}
            />
            <KpiCard
              label={t('models.tiles.pinball')}
              value={m?.mean_pinball ?? null}
              format={(n) => formatNumber(n, 4)}
              hint={m ? t('models.tiles.pinballHint', { before: formatNumber(m.mean_pinball_before, 4) }) : undefined}
              icon={Target}
              loading={q.isLoading}
            />
            <KpiCard
              label={t('models.tiles.crps')}
              value={m?.mean_crps ?? null}
              format={(n) => formatNumber(n, 3)}
              hint={t('models.tiles.crpsHint')}
              icon={LineChart}
              loading={q.isLoading}
            />
            <KpiCard
              label={t('models.tiles.significant')}
              value={m?.fva?.share_significant ?? null}
              format={(n) => formatPercent(n, 1)}
              hint={t('models.tiles.significantHint')}
              icon={Sigma}
              loading={q.isLoading}
            />
          </div>

          {m && (
            <ul className="flex flex-wrap gap-2 text-xs text-muted" aria-label={t('models.byClass')}>
              {[
                t('models.strip.mase', { v: formatNumber(m.median_mase, 3) }),
                t('models.strip.beats', { v: formatPercent(m.share_beating_naive, 1) }),
                t('models.strip.wape', { v: formatPercent(m.mean_wape, 1) }),
                t('models.strip.p90', { v: formatPercent(m.mean_p90_coverage, 1) }),
              ].map((s) => (
                <li key={s} className="rounded-full border border-line bg-surface px-2.5 py-1 tabular-nums">
                  {s}
                </li>
              ))}
            </ul>
          )}

          {m && m.n_series === 0 && (
            <div className="rounded-xl border border-line bg-surface">
              <EmptyState icon={BrainCircuit} title={t('models.empty')} />
            </div>
          )}

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
            <SectionCard title={t('models.cal.title')} description={t('models.cal.hint')} icon={Gauge}>
              {q.isLoading ? (
                <SkeletonText lines={6} />
              ) : m?.calibration ? (
                <CalibrationPanel calibration={m.calibration} />
              ) : (
                <EmptyState compact title={t('common.empty')} />
              )}
            </SectionCard>
            <SectionCard title={t('models.fva.title')} description={t('models.fva.hint')}>
              {q.isLoading ? <SkeletonText lines={6} /> : m ? <FvaHistogram series={m.series} fva={m.fva} /> : null}
            </SectionCard>
          </div>

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
            <SectionCard
              title={t('models.sel.title')}
              description={m ? t('models.sel.hint', { n: m.n_series }) : undefined}
            >
              {q.isLoading ? (
                <SkeletonText lines={5} />
              ) : (
                <div className="space-y-5">
                  {m?.model_selection && <ModelSelectionBars counts={m.model_selection} />}
                  {classes.length > 0 && (
                    <div className="relative overflow-x-auto">
                      <table className="w-full text-sm">
                        <caption className="mb-1 text-left text-xs font-semibold text-muted">
                          {t('models.byClass')}
                        </caption>
                        <thead className="bg-surface-2/70 text-xs text-muted">
                          <tr>
                            <th scope="col" className="px-3 py-2 text-left font-semibold">
                              {t('models.class')}
                            </th>
                            <th scope="col" className="px-3 py-2 text-right font-semibold">
                              {t('models.n')}
                            </th>
                            <th scope="col" className="px-3 py-2 text-right font-semibold">
                              {t('models.medianMase')}
                            </th>
                            <th scope="col" className="px-3 py-2 text-left font-semibold">
                              {t('models.share')}
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {classes.map(([name, c]) => (
                            <tr key={name} className="border-t border-line">
                              <th scope="row" className="px-3 py-2 text-left font-medium">
                                {name}
                              </th>
                              <td className="px-3 py-2 text-right tabular-nums">{formatNumber(c.n)}</td>
                              <td className="px-3 py-2 text-right tabular-nums">{formatNumber(c.median_mase, 2)}</td>
                              <td className="px-3 py-2">
                                <Share value={c.share_beating_naive} />
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </SectionCard>
            <SectionCard title={t('models.nested.title')} description={t('models.nested.hint')}>
              {q.isLoading ? (
                <SkeletonText lines={5} />
              ) : m?.selection_eval ? (
                <NestedSelection evalData={m.selection_eval} />
              ) : (
                <EmptyState compact title={t('common.empty')} />
              )}
            </SectionCard>
          </div>

          <SectionCard
            id="backtest"
            title={t('models.bt.title')}
            description={t('models.bt.hint')}
            className="scroll-mt-20"
          >
            {q.isLoading ? (
              <SkeletonText lines={6} />
            ) : m ? (
              <BacktestViewer series={m.series} value={selected} onChange={setPicked} />
            ) : null}
          </SectionCard>

          <MethodNotes
            label={`${t('models.notes.title')}: ${t('models.bt.title')}`}
            notes={[t('models.notes.selection'), t('models.notes.dm'), t('models.notes.inSample')]}
          />

          <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-[3fr_2fr]">
            <SectionCard title={t('models.det.title')} icon={Activity}>
              {det.isLoading ? (
                <SkeletonText lines={6} />
              ) : det.isError ? (
                <ErrorState compact error={det.error} onRetry={() => det.refetch()} />
              ) : det.data && det.data.methods.length ? (
                <DetectorComparison data={det.data} />
              ) : (
                <EmptyState compact icon={Activity} title={t('models.det.empty')} />
              )}
            </SectionCard>
            <SectionCard title={t('models.sig.title')}>
              <RecentSignals />
            </SectionCard>
          </div>

          <MethodNotes
            label={`${t('models.notes.title')}: ${t('models.det.title')}`}
            notes={[
              t('models.notes.lookahead'),
              t('models.notes.null'),
              t('models.notes.labels'),
              t('models.notes.demand'),
            ]}
          />

          <SectionCard
            title={t('models.series')}
            description={
              m
                ? `${t('models.seriesHint')} ${t('models.shown', { shown: series.length, total: m.series.length })}`
                : t('models.seriesHint')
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
            <DataTable
              columns={columns}
              rows={m ? series : undefined}
              rowKey={(r) => `${r.facility.id}-${r.medicine.id}`}
              loading={q.isLoading}
              initialSort={{ key: 'fva', dir: 'asc' }}
              caption={`${t('models.series')}. ${t('models.table.open')}`}
              onRowClick={openInViewer}
              selectedKey={selected ? `${selected.facilityId}-${selected.medicineId}` : null}
              stickyHeader
              dense
            />
          </SectionCard>

          <SectionCard title={t('models.runs')} description={t('models.runsHint')} bodyClassName="p-0">
            <RunHistory />
          </SectionCard>
        </div>
      )}
    </>
  )
}
