// Time Machine and Scenario Lab (/time-machine, demo script steps 6-7): current sim date, +1 day /
// +7 days / play (one day about every 2 s until paused) via POST /sim/advance with the returned events as a feed,
// a live risk counter, scenario toggles (POST /sim/scenarios/{key}?active=), reset to Scenario 0 (POST /sim/reset,
// confirmed), and the latest engine run with step timings plus "Recompute". Controls need sim:control.
// A ChangeDigest (before/after snapshot of the dashboard KPIs, Scenario 0 pair levels and outbreak
// signals) after every advance, play run or scenario toggle; an honest status line ('Simulating {date} and re-running
// the engines…' with an indeterminate bar, then 'Engines finished in {s} s' for 4 s, from run.duration_ms); the date
// ticks in at text-metric-xl; the clock card is the guided demo's 'clock' target.
import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { CalendarDays, FastForward, FlaskConical, Pause, Play, RefreshCw, RotateCcw, SkipForward } from 'lucide-react'
import '@/components/sim/i18n'
import { qk, useEngineRuns, useRecompute, useSimAdvance, useSimReset, useSimScenario, useSimState } from '@/api/hooks'
import type { SimAdvanceOut, SimStateOut } from '@/api/types'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { PageHeader } from '@/components/PageHeader'
import { SectionCard } from '@/components/SectionCard'
import { ChangeDigest, useChangeSnapshot, type DigestData, type Snapshot } from '@/components/sim/ChangeDigest'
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
import { formatDate, formatNumber, formatShortDate, parseIsoDate } from '@/lib/format'

const PLAY_INTERVAL_MS = 2000
const MAX_FEED = 40
const FINISHED_MS = 4000

function addDaysIso(iso: string, days: number): string {
  const d = parseIsoDate(iso)
  if (Number.isNaN(d.getTime())) return iso
  d.setUTCDate(d.getUTCDate() + days)
  return d.toISOString().slice(0, 10)
}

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
  const qc = useQueryClient()
  const { take: takeSnapshot, refreshAfter } = useChangeSnapshot()
  const [digest, setDigest] = useState<DigestData | null>(null)
  const [finished, setFinished] = useState<{ ms: number; at: number } | null>(null)
  // Play accumulates one digest across days: the snapshot and date from before the first played day.
  const playBase = useRef<{ before: Snapshot; from: string; days: number } | null>(null)

  useEffect(() => {
    if (!finished) return
    const timer = setTimeout(() => setFinished(null), FINISHED_MS)
    return () => clearTimeout(timer)
  }, [finished])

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
    async (days: number, fromPlay = false): Promise<boolean> => {
      const from = qc.getQueryData<SimStateOut>(qk.simState())?.current_sim_date ?? ''
      const before = takeSnapshot()
      if (fromPlay && !playBase.current) playBase.current = { before, from, days: 0 }
      try {
        const res = await advance.mutateAsync(days)
        pushFeed(res)
        if (typeof res.run?.duration_ms === 'number') setFinished({ ms: res.run.duration_ms, at: Date.now() })
        const after = await refreshAfter()
        const base = fromPlay ? playBase.current : null
        if (base) base.days += days
        setDigest({
          id: Date.now(),
          action: {
            kind: 'advance',
            days: base ? base.days : days,
            from: base ? base.from : from,
            to: res.state.current_sim_date,
          },
          runMs: res.run?.duration_ms ?? null,
          before: base ? base.before : before,
          after,
        })
        return true
      } catch (e) {
        toast.error(e)
        setPlaying(false)
        return false
      }
    },
    [advance, pushFeed, qc, takeSnapshot, refreshAfter],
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
      const ok = await advanceRef.current(1, true)
      if (cancelled || !ok) return
      timer = setTimeout(tick, Math.max(0, PLAY_INTERVAL_MS - (Date.now() - started)))
    }
    void tick()
    return () => {
      cancelled = true
      if (timer) clearTimeout(timer)
      playBase.current = null
    }
  }, [playing])

  useEffect(() => {
    if (!canControl) setPlaying(false)
  }, [canControl])

  const toggleScenario = async (key: string, name: string, active: boolean) => {
    setPendingKey(key)
    const before = takeSnapshot()
    try {
      const res = await scenario.mutateAsync({ key, active })
      toast.success(active ? t('sim.scenarioOn', { name }) : t('sim.scenarioOff', { name }))
      if (typeof res.run?.duration_ms === 'number') setFinished({ ms: res.run.duration_ms, at: Date.now() })
      const after = await refreshAfter()
      setDigest({
        id: Date.now(),
        action: { kind: 'scenario', name, active },
        runMs: res.run?.duration_ms ?? null,
        before,
        after,
      })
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
      setDigest(null)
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
  // Short date ("16 Dec") while the engines run: the full date ("16 Dec 2026") appears only once the clock has
  // really moved, so nothing (people or the E2E date check) reads the target date as already reached.
  const simulatingDate =
    advance.isPending && state
      ? formatShortDate(addDaysIso(state.current_sim_date, advance.variables ?? 1), i18n.language)
      : null
  const advancingDays = advance.isPending && !playing ? advance.variables : undefined

  return (
    <>
      <PageHeader
        title={t('nav.timeMachine')}
        icon={FlaskConical}
        description={t('sim.description')}
        actions={
          canControl ? (
            <Button
              variant="outline"
              // The long Tamil label wraps on phones instead of pushing the page sideways.
              className="max-w-full whitespace-normal"
              onClick={() => setConfirmReset(true)}
              disabled={reset.isPending}
            >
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

      <div className="grid grid-cols-1 gap-5 lg:items-start xl:grid-cols-5">
        <SectionCard title={t('sim.clock')} icon={CalendarDays} className="xl:col-span-2" tourId="clock">
          {sim.isError ? (
            <ErrorState compact error={sim.error} onRetry={() => sim.refetch()} />
          ) : (
            <div className="space-y-4">
              <div>
                <p className="text-xs font-medium text-subtle">{t('sim.currentDate')}</p>
                {state ? (
                  <p className="text-metric-xl tabular-nums" aria-live="polite">
                    <span key={state.current_sim_date} className="inline-block animate-tick">
                      {formatDate(state.current_sim_date, i18n.language)}
                    </span>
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
                  loading={advancingDays === 1}
                >
                  <SkipForward className="size-4" aria-hidden />
                  {t('sim.plusOne')}
                </Button>
                <Button
                  variant="outline"
                  onClick={() => void doAdvance(7)}
                  disabled={!canControl || playing || busy}
                  loading={advancingDays === 7}
                >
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
              {canControl && <p className="text-xs text-muted">{t('sim.tip')}</p>}
              <div role="status" className="space-y-1.5 text-xs text-muted">
                {playing && <p>{t('sim.playing')}</p>}
                {simulatingDate ? (
                  <>
                    <p>{t('sim.simulating', { date: simulatingDate })}</p>
                    <div className="h-1 overflow-hidden rounded bg-surface-2" aria-hidden>
                      <div className="mr-indeterminate rounded" />
                    </div>
                  </>
                ) : finished ? (
                  <p className="tabular-nums">{t('sim.finished', { s: formatNumber(finished.ms / 1000, 1) })}</p>
                ) : null}
              </div>
            </div>
          )}
        </SectionCard>

        <SectionCard title={t('sim.riskCounter')} description={t('sim.riskCounterHint')} className="xl:col-span-3">
          <RiskCounter />
        </SectionCard>
      </div>

      <ChangeDigest digest={digest} onClear={() => setDigest(null)} className={digest ? 'mt-5' : undefined} />

      <div className="mt-5 grid grid-cols-1 gap-5 lg:items-start xl:grid-cols-5">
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
            <Button
              size="sm"
              variant="outline"
              onClick={() => void doRecompute()}
              loading={recompute.isPending}
              disabled={busy}
            >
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
