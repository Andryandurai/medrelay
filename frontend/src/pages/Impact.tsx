// Impact (demo step 8): POST /sim/impact replays simulated days under three policies
// (reactive, static max-min, MedRelay). Flow: a fast single replay first (replications=1, ~1 s); then, when the user
// presses "Show uncertainty", 20 demand replications ("Computing 20 replications…"; CPU-heavy on a small server, so it
// never starts on its own), after which the view upgrades in place: means with 90% replication ranges, the paired comparison vs BOTH baselines (win share, sign test), cost-effectiveness and the
// forecasting-vs-transfers attribution. The sensitivity tornado is on demand (button; sensitivity=true, slower).
// The headline compares MedRelay with static max-min (the strong baseline) first and reactive (the weak one) second.
// Always labelled "Simulated outcome on simulated data" (a neutral chip, visible while running). A 404/405/501 means
// the simulator is not deployed: friendly state. 'Run again' keeps the last result on screen at half opacity.
import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { BarChart3, FlaskConical, Hammer, Play, RotateCcw, SlidersHorizontal } from 'lucide-react'
import '@/components/impact/i18n'
import { qk, useImpact, useRunImpact } from '@/api/hooks'
import type { ImpactOut } from '@/api/types'
import { isApiError } from '@/api/client'
import { AttributionWaterfall, CostEffectiveness, SensitivityTornado } from '@/components/impact/AnalysisPanels'
import { ImpactCharts } from '@/components/impact/ImpactCharts'
import { ImpactHeadline } from '@/components/impact/ImpactHeadline'
import { ImpactTable } from '@/components/impact/ImpactTable'
import { replicationCount } from '@/components/impact/kpis'
import { UncertaintyPanel } from '@/components/impact/UncertaintyPanel'
import { MethodNotes } from '@/components/models/MethodNotes'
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
const REPLICATIONS = 20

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
  const qc = useQueryClient()
  const impact = useRunImpact()
  const [days, setDays] = useState(90)
  const started = useRef(false)

  // Demo step 8: open the page and see 90 days side by side. Auto-run once (fast: 1 replication) when allowed.
  useEffect(() => {
    if (canRun && !started.current) {
      started.current = true
      impact.mutate(90)
    }
  }, [canRun, impact])

  // Keep the last successful single replay: a re-run resets the mutation's data, but the old view stays (dimmed).
  const [last, setLast] = useState<ImpactOut | null>(null)
  if (impact.data && impact.data !== last) setLast(impact.data)
  const single = impact.data ?? last ?? undefined
  const runDays = single?.days

  // Then, on request, 20 replications for the same horizon (cached server-side by state after the first call). Once
  // asked in this visit, later re-runs upgrade too.
  const [wantReps, setWantReps] = useState(false)
  const reps = useImpact(runDays ? { days: runDays, replications: REPLICATIONS } : undefined, {
    enabled: canRun && !!runDays && !impact.isPending && wantReps,
  })
  // Only a current result for the replay on screen: same horizon and start date, not invalidated by a later workflow
  // action or day advance, and not being refetched (the computing note shows over the single replay instead). Plain
  // age is fine: the server caches by state, so an unchanged state gives the same numbers.
  const invalidated =
    reps.isStale && !!runDays && !!qc.getQueryState(qk.impact(runDays, REPLICATIONS, false))?.isInvalidated
  const repData =
    reps.data &&
    reps.data.days === runDays &&
    reps.data.start_date === single?.start_date &&
    !invalidated &&
    !reps.isFetching
      ? reps.data
      : undefined
  const data = repData ?? single
  const upgrading = !!single && !repData && reps.isFetching
  const upgradeFailed = wantReps && !!single && !repData && reps.isError && !reps.isFetching
  const canAskReps = canRun && !!single && !repData && !reps.isFetching && !impact.isPending && !upgradeFailed

  // Sensitivity (tornado): only on request, for the shown horizon.
  const [sensFor, setSensFor] = useState<number | null>(null)
  const sens = useImpact(runDays ? { days: runDays, replications: REPLICATIONS, sensitivity: true } : undefined, {
    enabled: canRun && !!runDays && sensFor === runDays,
  })
  // Same rule as the replications: never show a sensitivity run of an earlier state as current.
  const sensInvalidated =
    sens.isStale && !!runDays && !!qc.getQueryState(qk.impact(runDays, REPLICATIONS, true))?.isInvalidated
  const sensData =
    sens.data &&
    sens.data.days === runDays &&
    sens.data.start_date === single?.start_date &&
    !sensInvalidated &&
    !sens.isFetching
      ? sens.data.sensitivity
      : undefined

  const rerunning = impact.isPending && !!data
  // 405 too: until the route exists, the server's SPA fallback answers POST /sim/impact with 405.
  const notAvailable = isApiError(impact.error) && [404, 405, 501].includes(impact.error.status)
  // The API's label is English; the Tamil UI shows the same caveat in Tamil (same meaning, impact.label).
  const label = (i18n.language !== 'ta' && data?.label) || t('impact.label')
  const n = replicationCount(data)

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
        {data && (
          <span className="text-sm text-muted tabular-nums">
            {t('impact.seed', { seed: data.seed, days: data.days })} ·{' '}
            {n > 1 ? t('impact.reps', { n }) : t('impact.rep0')}
          </span>
        )}
      </div>

      {!canRun && !data && (
        <p className="mb-4 rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-muted" role="note">
          {t('impact.noPermission')}
        </p>
      )}

      {rerunning && (
        <p className="mb-3 flex items-center gap-2 text-sm text-muted" role="status">
          <Spinner size={16} />
          {t('impact.running', { days: typeof impact.variables === 'number' ? impact.variables : days })}
        </p>
      )}

      {impact.isPending && !data ? (
        <div className="space-y-5" aria-busy="true">
          <p className="flex items-center gap-2 text-sm text-muted" role="status">
            <Spinner size={16} />
            {t('impact.running', { days: typeof impact.variables === 'number' ? impact.variables : days })}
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
      ) : impact.isError && !impact.isPending && !data ? (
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

          {upgrading && (
            <p className="flex items-center gap-2 text-sm text-muted" role="status">
              <Spinner size={16} />
              {t('impact.computing')}
            </p>
          )}
          {canAskReps && (
            <div className="flex flex-wrap items-center gap-3 rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-muted">
              <Button
                variant="outline"
                onClick={() => {
                  setWantReps(true)
                  if (wantReps) void reps.refetch()
                }}
              >
                <BarChart3 className="size-4" aria-hidden />
                {t('impact.showReps', { n: REPLICATIONS })}
              </Button>
              <span>{t('impact.showRepsHint', { n: REPLICATIONS })}</span>
            </div>
          )}
          {upgradeFailed && (
            <div
              className="flex flex-wrap items-center gap-3 rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-muted"
              role="note"
            >
              {t('impact.upgradeFailed')}
              <Button variant="outline" size="sm" onClick={() => reps.refetch()}>
                <RotateCcw className="size-4" aria-hidden />
                {t('impact.retryReps')}
              </Button>
            </div>
          )}

          <SectionCard title={t('impact.unc.title')} description={t('impact.unc.hint')}>
            <UncertaintyPanel data={data} pending={upgrading} />
          </SectionCard>

          <SectionCard title={t('impact.comparison')} description={t('impact.comparisonHint')}>
            <ImpactCharts data={data} />
          </SectionCard>

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
            <SectionCard title={t('impact.ce.title')} description={t('impact.ce.hint')}>
              <CostEffectiveness data={data} />
            </SectionCard>
            <SectionCard title={t('impact.attr.title')} description={t('impact.attr.hint')}>
              <AttributionWaterfall data={data} />
            </SectionCard>
          </div>

          <SectionCard
            title={t('impact.sens.title')}
            description={t('impact.sens.hint')}
            icon={SlidersHorizontal}
            actions={
              canRun && !sensData ? (
                <Button
                  variant="outline"
                  onClick={() => (sens.isError ? sens.refetch() : setSensFor(runDays ?? null))}
                  loading={sens.isFetching}
                  disabled={!runDays}
                >
                  <SlidersHorizontal className="size-4" aria-hidden />
                  {t('impact.sens.run')}
                </Button>
              ) : undefined
            }
          >
            {sensData ? (
              <SensitivityTornado s={sensData} />
            ) : sens.isFetching ? (
              <p className="flex items-center gap-2 text-sm text-muted" role="status">
                <Spinner size={16} />
                {t('impact.sens.running')}
              </p>
            ) : sens.isError ? (
              <p className="text-sm text-muted" role="note">
                {t('impact.sens.error')}
              </p>
            ) : (
              <p className="text-sm text-muted">{t('impact.sens.hint')}</p>
            )}
          </SectionCard>

          <SectionCard title={t('impact.table')} description={label} bodyClassName="p-0">
            <ImpactTable data={data} />
          </SectionCard>

          <MethodNotes
            notes={[t('impact.notes.crn'), t('impact.notes.horizon'), t('impact.notes.proxy'), t('impact.notes.sim')]}
          />
        </div>
      )}
    </>
  )
}
