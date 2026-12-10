// "How it works" (Learn, every role): GET /methodology. In 60 seconds: the latest engine run (id, simulated date,
// duration and a step-timing bar), the data volumes behind every number, a jump list, then one card per engine
// (technique, readable formulas, assumptions, how it is checked, live numbers, link to the page that uses it), the
// honest negatives as calm Method notes, and the references. Engine-specific extras come from other API values:
// the selected outbreak detector (GET /signals/eval) and the CP-SAT vs greedy trade-off (methodology live numbers).
// The engine card grid carries data-tour 'tour-methodology'. Simulated data; every number comes from the API.
import { useTranslation } from 'react-i18next'
import { BookOpenText, Database, ExternalLink, FlaskConical } from 'lucide-react'
import '@/components/methodology/i18n'
import '@/components/models/i18n'
import { useMethodology, useSignalsEval } from '@/api/hooks'
import type { MethodologyOut } from '@/api/types'
import { EngineCard } from '@/components/methodology/EngineCard'
import { MethodNotes } from '@/components/models/MethodNotes'
import { PageHeader } from '@/components/PageHeader'
import { SectionCard } from '@/components/SectionCard'
import { TOUR_IDS } from '@/components/tour/steps'
import { Skeleton, SkeletonText } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatDate, formatNumber, formatPercent } from '@/lib/format'

/** Scores in [0, 1] with exactly two decimals ("1.00", not "1"), so precision and recall read alike. */
function fix2(v: number | null | undefined): string {
  return typeof v === 'number' && Number.isFinite(v) ? v.toFixed(2) : '—'
}

function fmtMs(ms: number | null | undefined): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms)) return '—'
  return ms >= 1000 ? `${formatNumber(ms / 1000, 1)} s` : `${formatNumber(ms)} ms`
}

function RunStrip({ run }: { run: NonNullable<MethodologyOut['run']> }) {
  const { t, i18n } = useTranslation()
  const steps = (run.steps ?? []).filter((s) => typeof s.ms === 'number')
  const total = steps.reduce((a, s) => a + (s.ms ?? 0), 0) || 1
  return (
    <div className="space-y-2">
      <p className="text-sm text-muted tabular-nums">
        {t('methodology.run', {
          id: run.id,
          date: formatDate(run.sim_date, i18n.language),
          ms: fmtMs(run.duration_ms),
          steps: steps.length,
        })}
      </p>
      <div
        className="flex h-7 w-full overflow-hidden rounded-md border border-line"
        role="img"
        aria-label={t('methodology.stepsAria', { steps: steps.map((s) => `${s.name} ${fmtMs(s.ms)}`).join(', ') })}
      >
        {steps.map((s) => (
          <div
            key={s.name}
            title={`${s.name} · ${fmtMs(s.ms)}`}
            className="flex min-w-0 items-center justify-center overflow-hidden border-r-2 border-surface bg-brand text-[11px] font-medium text-brand-fg last:border-r-0"
            style={{ width: `${((s.ms ?? 0) / total) * 100}%` }}
          >
            <span className="truncate px-1">{(s.ms ?? 0) / total > 0.07 ? s.name : ''}</span>
          </div>
        ))}
      </div>
      <ul className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted tabular-nums" aria-hidden>
        {steps.map((s) => (
          <li key={s.name}>
            <span className="font-mono text-subtle">{s.name}</span> {fmtMs(s.ms)}
          </li>
        ))}
      </ul>
    </div>
  )
}

function DataStrip({ d }: { d: MethodologyOut['data'] }) {
  const { t, i18n } = useTranslation()
  const tiles: { label: string; value: number; sub?: string }[] = [
    {
      label: t('methodology.data.facilities'),
      value: d.facilities,
      sub: Object.entries(d.facilities_by_type ?? {})
        .map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`)
        .join(' · '),
    },
    {
      label: t('methodology.data.medicines'),
      value: d.medicines,
      sub: [
        Object.entries(d.medicines_by_ved ?? {})
          .map(([k, v]) => `${k} ${v}`)
          .join(' · '),
        t('methodology.data.coldChain', { n: d.cold_chain_medicines }),
      ].join(' · '),
    },
    { label: t('methodology.data.routes'), value: d.routes },
    {
      label: t('methodology.data.batches'),
      value: d.batches,
      sub: t('methodology.data.withStock', { n: formatNumber(d.batches_with_stock) }),
    },
    { label: t('methodology.data.units'), value: d.units_on_hand },
    { label: t('methodology.data.ledger'), value: d.ledger_rows },
    {
      label: t('methodology.data.consumption'),
      value: d.consumption_rows,
      sub:
        d.consumption_from && d.consumption_to
          ? t('methodology.data.days', {
              from: formatDate(d.consumption_from, i18n.language),
              to: formatDate(d.consumption_to, i18n.language),
            })
          : undefined,
    },
  ]
  return (
    <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-7">
      {tiles.map((x) => (
        <div key={x.label} className="rounded-lg bg-surface-2 px-3 py-2">
          <dt className="text-xs text-muted">{x.label}</dt>
          <dd className="text-metric-sm tabular-nums">{formatNumber(x.value)}</dd>
          {x.sub && <dd className="text-xs text-subtle tabular-nums">{x.sub}</dd>}
        </div>
      ))}
    </dl>
  )
}

export default function Methodology() {
  const { t, i18n } = useTranslation()
  const q = useMethodology()
  const det = useSignalsEval()
  const m = q.data
  const label = (i18n.language !== 'ta' && m?.label) || t('methodology.label')

  const extraFor = (key: string) => {
    if (key === 'signals' && det.data?.selected) {
      const d = det.data
      const s = d.methods.find((x) => x.method === d.selected)
      if (!s) return null
      const name = (m: string) => t(`models.det.names.${m}`, { defaultValue: m.toUpperCase() })
      const st = d.stored
      return (
        <div className="space-y-1 rounded-lg border border-line bg-surface-2 px-3 py-2 text-xs leading-5 text-muted tabular-nums">
          <p>
            {t('methodology.selectedDetector', {
              method: name(s.method),
              p: fix2(s.precision),
              r: fix2(s.recall),
              f1: fix2(s.f1),
              n: d.methods.length,
            })}
          </p>
          {st && st.methods?.length > 0 && (
            <p>
              {t('methodology.storedDetector', {
                methods: st.methods.map(name).join(' + '),
                p: fix2(st.precision),
                r: fix2(st.recall),
                fa: formatNumber(st.false_alarms),
              })}
            </p>
          )}
          {d.eval_start && d.eval_end && (
            <p>
              {t('methodology.detectorWindow', {
                from: formatDate(d.eval_start, i18n.language),
                to: formatDate(d.eval_end, i18n.language),
                events: formatNumber(d.n_events),
              })}
            </p>
          )}
        </div>
      )
    }
    if (key === 'optimisation') {
      const live = m?.engines.find((e) => e.key === 'optimisation')?.live as Record<string, unknown> | undefined
      const c = live?.cp_sat_vs_greedy as Record<string, number> | undefined
      if (!c || typeof c.cpsat_objective !== 'number' || typeof c.greedy_objective !== 'number' || !c.greedy_objective)
        return null
      return (
        <p className="rounded-lg border border-line bg-surface-2 px-3 py-2 text-xs leading-5 text-muted tabular-nums">
          {t('methodology.cpsat', {
            cp: formatNumber(c.cpsat_objective),
            gr: formatNumber(c.greedy_objective),
            pct: formatPercent(1 - c.cpsat_objective / c.greedy_objective, 1),
            cu: formatNumber(c.cpsat_unmet_units),
            gu: formatNumber(c.greedy_unmet_units),
            ct: formatNumber(c.cpsat_trips),
            gt: formatNumber(c.greedy_trips),
            cw: formatNumber(c.cpsat_waste_units),
            gw: formatNumber(c.greedy_waste_units),
          })}
        </p>
      )
    }
    return null
  }

  return (
    <>
      <PageHeader title={t('nav.methodology')} icon={BookOpenText} description={t('methodology.description')} />

      <p
        role="note"
        className="mb-4 inline-flex items-center gap-1.5 rounded-full border border-line-strong bg-surface-2 px-2.5 py-1 text-xs font-semibold text-muted"
      >
        <FlaskConical className="size-3.5" aria-hidden />
        {label}
      </p>

      {q.isError ? (
        <div className="rounded-xl border border-line bg-surface">
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        </div>
      ) : q.isLoading || !m ? (
        <div className="space-y-5" aria-busy="true">
          <Skeleton className="h-28 rounded-xl" />
          <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
            {Array.from({ length: 4 }, (_, i) => (
              <SkeletonText key={i} lines={6} className="rounded-xl border border-line p-5" />
            ))}
          </div>
        </div>
      ) : (
        <div className="space-y-5">
          <SectionCard title={t('methodology.glance')} icon={Database}>
            <div className="space-y-4">
              {m.run ? <RunStrip run={m.run} /> : <EmptyState compact title={t('methodology.empty')} />}
              <div>
                <h3 className="mb-2 text-xs font-semibold tracking-wide text-subtle uppercase">
                  {t('methodology.data.title')}
                </h3>
                <DataStrip d={m.data} />
              </div>
              <nav aria-label={t('methodology.jump')}>
                <h3 className="mb-2 text-xs font-semibold tracking-wide text-subtle uppercase">
                  {t('methodology.jump')}
                </h3>
                <ul className="flex flex-wrap gap-2">
                  {m.engines.map((e) => (
                    <li key={e.key}>
                      <a
                        href={`#engine-${e.key}`}
                        className="inline-flex min-h-11 items-center rounded-full border border-line bg-surface px-3 text-sm font-medium hover:border-brand hover:text-brand-ink"
                      >
                        {e.name}
                      </a>
                    </li>
                  ))}
                </ul>
              </nav>
            </div>
          </SectionCard>

          {i18n.language === 'ta' && (
            <p className="text-sm text-muted" role="note">
              {t('methodology.englishOnly')}
            </p>
          )}
          <div data-tour={TOUR_IDS.methodology} className="grid grid-cols-1 gap-5 xl:grid-cols-2">
            {m.engines.map((e) => (
              <EngineCard key={e.key} engine={e} extra={extraFor(e.key)} />
            ))}
          </div>

          <MethodNotes
            title={t('methodology.notes.title')}
            notes={[
              t('methodology.notes.selection'),
              t('methodology.notes.signals'),
              t('methodology.notes.impact'),
              t('methodology.notes.copilot'),
              t('methodology.notes.trust'),
            ]}
          />

          {m.references?.length > 0 && (
            <SectionCard
              title={t('methodology.references')}
              description={
                m.references_source ? t('methodology.referencesSource', { src: m.references_source }) : undefined
              }
            >
              <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
                {m.references.map((g) => (
                  <div key={g.group}>
                    <h3 className="mb-1.5 text-sm font-semibold">{g.group}</h3>
                    <ul className="space-y-1.5 text-sm">
                      {g.items.map((r) => (
                        <li key={r.url + r.title}>
                          <a
                            href={r.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-start gap-1 text-brand-ink underline-offset-2 hover:underline"
                          >
                            <span>{r.title}</span>
                            <ExternalLink className="mt-1 size-3 shrink-0" aria-hidden />
                          </a>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            </SectionCard>
          )}
        </div>
      )}
    </>
  )
}
