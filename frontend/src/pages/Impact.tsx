// Impact (plan 8.3, demo step 8): POST /sim/impact?days= replays simulated days under three policies (reactive,
// static max-min, MedRelay). Shows per-KPI comparison bars (Recharts small multiples) and a KPI table, always
// labelled "Simulated outcome on simulated data". A 404 means the simulator is not deployed yet: friendly state.
// UI-POLISH D1: ImpactHeadline states the result first; the simulation label is a neutral chip (never a risk
// colour) that stays visible while the run is pending; 'Run again' keeps the last result on screen at half opacity
// next to the spinner line (skeletons only on the first run).
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { BarChart3, FlaskConical, Hammer, Play, RotateCcw } from 'lucide-react'
import '@/components/impact/i18n'
import { useRunImpact } from '@/api/hooks'
import type { ImpactOut } from '@/api/types'
import { isApiError } from '@/api/client'
import { ImpactCharts } from '@/components/impact/ImpactCharts'
import { ImpactHeadline } from '@/components/impact/ImpactHeadline'
import { ImpactTable } from '@/components/impact/ImpactTable'
import { PageHeader } from '@/components/PageHeader'
import { SectionCard } from '@/components/SectionCard'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { Spinner } from '@/components/ui/spinner'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { cn } from '@/lib/utils'
import { useCan } from '@/stores/auth'

const DAY_OPTIONS = [30, 60, 90]

function SimulationLabel({ text }: { text: string }) {
  return (
    <p
      role="note"
      className="inline-flex items-center gap-1.5 rounded-full border border-line-strong bg-surface-2 px-2.5 py-1 text-xs font-semibold text-muted"
    >
      <FlaskConical className="size-3.5" aria-hidden />
      {text}
    </p>
  )
}

export default function Impact() {
  const { t, i18n } = useTranslation()
  const canRun = useCan('impact:run')
  const impact = useRunImpact()
  const [days, setDays] = useState(90)
  const started = useRef(false)

  // Demo step 8: open the page and see 90 days side by side. Auto-run once when allowed.
  useEffect(() => {
    if (canRun && !started.current) {
      started.current = true
      impact.mutate(90)
    }
  }, [canRun, impact])

  // Keep the last successful result: a re-run resets the mutation's data, but the old charts stay (dimmed).
  const [last, setLast] = useState<ImpactOut | null>(null)
  if (impact.data && impact.data !== last) setLast(impact.data)
  const data = impact.data ?? last ?? undefined
  const rerunning = impact.isPending && !!data
  // 405 too: until the route exists, the server's SPA fallback answers POST /sim/impact with 405.
  const notAvailable =
    isApiError(impact.error) && [404, 405, 501].includes(impact.error.status)
  // The API's label is English; the Tamil UI shows the same caveat in Tamil (same meaning, impact.label).
  const label = (i18n.language !== 'ta' && data?.label) || t('impact.label')

  return (
    <>
      <PageHeader
        title={t('nav.impact')}
        icon={BarChart3}
        description={t('impact.description')}
        actions={
          canRun ? (
            <>
              <Select
                aria-label={t('impact.days')}
                className="w-36"
                value={days}
                onChange={(e) => setDays(Number(e.target.value))}
                options={DAY_OPTIONS.map((d) => ({ value: d, label: t('impact.daysOption', { count: d }) }))}
                disabled={impact.isPending}
              />
              <Button onClick={() => impact.mutate(days)} loading={impact.isPending}>
                {data ? <RotateCcw className="size-4" aria-hidden /> : <Play className="size-4" aria-hidden />}
                {data ? t('impact.rerun') : t('impact.run')}
              </Button>
            </>
          ) : undefined
        }
      />

      <div className="mb-4 flex flex-wrap items-center gap-3">
        <SimulationLabel text={label} />
        {data && <span className="text-sm text-muted tabular-nums">{t('impact.seed', { seed: data.seed, days: data.days })}</span>}
      </div>

      {!canRun && !data && (
        <p className="mb-4 rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-muted" role="note">
          {t('impact.noPermission')}
        </p>
      )}

      {rerunning && (
        <p className="mb-3 flex items-center gap-2 text-sm text-muted" role="status">
          <Spinner size={16} />
          {t('impact.running', { days: impact.variables ?? days })}
        </p>
      )}

      {impact.isPending && !data ? (
        <div className="space-y-5" aria-busy="true">
          <p className="flex items-center gap-2 text-sm text-muted" role="status">
            <Spinner size={16} />
            {t('impact.running', { days: impact.variables ?? days })}
          </p>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 2xl:grid-cols-3">
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} className="h-40 rounded-lg" />
            ))}
          </div>
        </div>
      ) : notAvailable && !impact.isPending ? (
        <div className="rounded-xl border border-dashed border-line-strong bg-surface">
          <EmptyState
            icon={Hammer}
            title={t('impact.notAvailableTitle')}
            description={t('impact.notAvailableBody')}
            action={
              canRun ? (
                <Button variant="outline" onClick={() => impact.mutate(days)}>
                  <RotateCcw className="size-4" aria-hidden />
                  {t('common.retry')}
                </Button>
              ) : undefined
            }
          />
        </div>
      ) : impact.isError && !impact.isPending ? (
        <div className="rounded-xl border border-line bg-surface">
          <ErrorState error={impact.error} onRetry={canRun ? () => impact.mutate(days) : undefined} />
        </div>
      ) : !data ? (
        <div className="rounded-xl border border-line bg-surface">
          <EmptyState icon={BarChart3} title={t('impact.noRunTitle')} description={t('impact.noRunBody')} />
        </div>
      ) : (
        <div
          className={cn('space-y-5 transition-opacity duration-200', rerunning && 'opacity-50')}
          aria-busy={rerunning || undefined}
        >
          <ImpactHeadline data={data} />
          <SectionCard title={t('impact.comparison')} description={t('impact.comparisonHint')}>
            <ImpactCharts policies={data.policies} />
          </SectionCard>
          <SectionCard title={t('impact.table')} description={label} bodyClassName="p-0">
            <ImpactTable policies={data.policies} />
          </SectionCard>
        </div>
      )}
    </>
  )
}
