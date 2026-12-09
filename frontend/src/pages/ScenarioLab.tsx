// Time Machine and Scenario Lab (/time-machine, plan 8.3 + demo script steps 6-7): current sim date, +1 day /
// +7 days / play (one day about every 2 s until paused) via POST /sim/advance with the returned events as a feed,
// a live risk counter, scenario toggles (POST /sim/scenarios/{key}?active=), reset to Scenario 0 (POST /sim/reset,
// confirmed), and the latest engine run with step timings plus "Recompute". Controls need sim:control.
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CalendarDays, FastForward, FlaskConical, Pause, Play, RefreshCw, RotateCcw, SkipForward } from 'lucide-react'
import '@/components/sim/i18n'
import { useEngineRuns, useRecompute, useSimAdvance, useSimReset, useSimScenario, useSimState } from '@/api/hooks'
import type { SimAdvanceOut } from '@/api/types'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { PageHeader } from '@/components/PageHeader'
import { SectionCard } from '@/components/SectionCard'
import { EngineRunSteps, RunMeta } from '@/components/sim/EngineRunSteps'
import { EventFeed, type FeedEntry } from '@/components/sim/EventFeed'
import { RiskCounter } from '@/components/sim/RiskCounter'
import { ScenarioCard } from '@/components/sim/ScenarioCard'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton, SkeletonText } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { toast } from '@/components/ui/toast'
import { useCan } from '@/stores/auth'
import { formatDate } from '@/lib/format'

const PLAY_INTERVAL_MS = 2000
const MAX_FEED = 40

export default function ScenarioLab() {
  const { t, i18n } = useTranslation()
  const canControl = useCan('sim:control')
  const canRecompute = useCan('engine:recompute')
  const sim = useSimState()
  const runs = useEngineRuns(5)
  const advance = useSimAdvance()
  const scenario = useSimScenario()
  const reset = useSimReset()
  const recompute = useRecompute()

  const [feed, setFeed] = useState<FeedEntry[]>([])
  const [playing, setPlaying] = useState(false)
  const [confirmReset, setConfirmReset] = useState(false)
  const [pendingKey, setPendingKey] = useState<string | null>(null)

  const pushFeed = useCallback((res: SimAdvanceOut) => {
    const entry: FeedEntry = {
      key: `${res.state.current_sim_date}-${res.run?.id ?? Date.now()}`,
      date: res.state.current_sim_date,
      run_status: res.run?.status ?? null,
      run_ms: res.run?.duration_ms ?? null,
      events: res.events ?? [],
    }
    setFeed((f) => [entry, ...f].slice(0, MAX_FEED))
  }, [])

  const doAdvance = useCallback(
    async (days: number): Promise<boolean> => {
      try {
        const res = await advance.mutateAsync(days)
        pushFeed(res)
        return true
      } catch (e) {
        toast.error(e)
        setPlaying(false)
        return false
      }
    },
    [advance, pushFeed],
  )
  const advanceRef = useRef(doAdvance)
  useEffect(() => {
    advanceRef.current = doAdvance
  }, [doAdvance])

  // Play: advance one day, wait so each day takes about PLAY_INTERVAL_MS, repeat until paused or an error.
  useEffect(() => {
    if (!playing) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const tick = async () => {
      if (cancelled) return
      const started = Date.now()
      const ok = await advanceRef.current(1)
      if (cancelled || !ok) return
      timer = setTimeout(tick, Math.max(0, PLAY_INTERVAL_MS - (Date.now() - started)))
    }
    void tick()
    return () => {
      cancelled = true
      if (timer) clearTimeout(timer)
    }
  }, [playing])

  useEffect(() => {
    if (!canControl) setPlaying(false)
  }, [canControl])

  const toggleScenario = async (key: string, name: string, active: boolean) => {
    setPendingKey(key)
    try {
      await scenario.mutateAsync({ key, active })
      toast.success(active ? t('sim.scenarioOn', { name }) : t('sim.scenarioOff', { name }))
    } catch (e) {
      toast.error(e)
    } finally {
      setPendingKey(null)
    }
  }

  const doReset = async () => {
    setPlaying(false)
    try {
      await reset.mutateAsync()
      setFeed([])
      toast.success(t('sim.resetDone'))
    } catch (e) {
      toast.error(e)
      throw e
    }
  }

  const doRecompute = async () => {
    try {
      await recompute.mutateAsync()
      toast.success(t('sim.recomputed'))
    } catch (e) {
      toast.error(e)
    }
  }

  const state = sim.data
  const busy = advance.isPending || reset.isPending || scenario.isPending
  const latest = runs.data?.[0]

  return (
    <>
      <PageHeader
        title={t('nav.timeMachine')}
        icon={FlaskConical}
        description={t('sim.description')}
        actions={
          canControl ? (
            <Button variant="outline" onClick={() => setConfirmReset(true)} disabled={reset.isPending}>
              <RotateCcw className="size-4" aria-hidden />
              {t('sim.reset')}
            </Button>
          ) : undefined
        }
      />

      {!canControl && (
        <p className="mb-4 rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-muted" role="note">
          {t('sim.needsControl')}
        </p>
      )}

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-5">
        <SectionCard title={t('sim.clock')} icon={CalendarDays} className="xl:col-span-2">
          {sim.isError ? (
            <ErrorState compact error={sim.error} onRetry={() => sim.refetch()} />
          ) : (
            <div className="space-y-4">
              <div>
                <p className="text-xs font-medium text-subtle">{t('sim.currentDate')}</p>
                {state ? (
                  <p className="text-3xl font-semibold tracking-tight tabular-nums" aria-live="polite">
                    {formatDate(state.current_sim_date, i18n.language)}
                  </p>
                ) : (
                  <Skeleton className="mt-1 h-9 w-48" />
                )}
                {state && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    <Badge tone="outline" className="tabular-nums">
                      {t('sim.seed', { seed: state.seed })}
                    </Badge>
                    {state.scenario0_loaded && <Badge tone="brand">{t('sim.scenario0')}</Badge>}
                    <Badge tone="neutral">{t('sim.activeCount', { count: state.active_scenarios.length })}</Badge>
                  </div>
                )}
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  onClick={() => void doAdvance(1)}
                  disabled={!canControl || playing || busy}
                  loading={advance.isPending && !playing}
                >
                  <SkipForward className="size-4" aria-hidden />
                  {t('sim.plusOne')}
                </Button>
                <Button variant="secondary" onClick={() => void doAdvance(7)} disabled={!canControl || playing || busy}>
                  <FastForward className="size-4" aria-hidden />
                  {t('sim.plusSeven')}
                </Button>
                <Button
                  variant={playing ? 'primary' : 'outline'}
                  onClick={() => setPlaying((p) => !p)}
                  disabled={!canControl || (!playing && busy)}
                  aria-pressed={playing}
                >
                  {playing ? <Pause className="size-4" aria-hidden /> : <Play className="size-4" aria-hidden />}
                  {playing ? t('sim.pause') : t('sim.play')}
                </Button>
              </div>
              {playing && (
                <p className="flex items-center gap-2 text-xs text-muted" role="status">
                  <span className="inline-block size-2 animate-pulse rounded-full bg-brand" aria-hidden />
                  {t('sim.playing')}
                </p>
              )}
            </div>
          )}
        </SectionCard>

        <SectionCard title={t('sim.riskCounter')} description={t('sim.riskCounterHint')} className="xl:col-span-3">
          <RiskCounter />
        </SectionCard>
      </div>

      <div className="mt-5 grid grid-cols-1 gap-5 xl:grid-cols-5">
        <SectionCard title={t('sim.scenarios')} description={t('sim.scenariosHint')} className="xl:col-span-3">
          {sim.isLoading ? (
            <div className="grid gap-3 sm:grid-cols-2">
              {Array.from({ length: 4 }, (_, i) => (
                <Skeleton key={i} className="h-36 rounded-xl" />
              ))}
            </div>
          ) : sim.isError ? (
            <ErrorState compact error={sim.error} onRetry={() => sim.refetch()} />
          ) : !state || state.scenarios.length === 0 ? (
            <EmptyState compact icon={FlaskConical} title={t('sim.noScenarios')} />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {state.scenarios.map((s) => (
                <ScenarioCard
                  key={s.key}
                  scenario={s}
                  disabled={!canControl || playing || (busy && pendingKey !== s.key)}
                  pending={pendingKey === s.key}
                  onToggle={(next) => void toggleScenario(s.key, s.name, next)}
                />
              ))}
            </div>
          )}
        </SectionCard>

        <SectionCard
          title={t('sim.feed')}
          description={t('sim.feedHint')}
          className="xl:col-span-2"
          bodyClassName="max-h-[28rem] overflow-y-auto"
        >
          <EventFeed entries={feed} />
        </SectionCard>
      </div>

      <SectionCard
        className="mt-5"
        title={t('sim.latestRun')}
        actions={
          canRecompute ? (
            <Button size="sm" variant="outline" onClick={() => void doRecompute()} loading={recompute.isPending} disabled={busy}>
              <RefreshCw className="size-4" aria-hidden />
              {t('actions.recompute')}
            </Button>
          ) : undefined
        }
      >
        {runs.isLoading ? (
          <SkeletonText lines={5} />
        ) : runs.isError ? (
          <ErrorState compact error={runs.error} onRetry={() => runs.refetch()} />
        ) : !latest ? (
          <EmptyState compact title={t('sim.noRuns')} />
        ) : (
          <div className="space-y-4">
            <RunMeta run={latest} />
            <div>
              <h3 className="mb-2 text-xs font-semibold tracking-wide text-subtle uppercase">{t('run.stepTimings')}</h3>
              <EngineRunSteps run={latest} />
            </div>
          </div>
        )}
      </SectionCard>

      <ConfirmDialog
        open={confirmReset}
        onClose={() => setConfirmReset(false)}
        title={t('sim.resetTitle')}
        description={t('sim.resetBody')}
        confirmLabel={t('sim.resetConfirm')}
        tone="danger"
        onConfirm={doReset}
      />
    </>
  )
}
