// SolverStrip: compact optimiser transparency for the Studio, from GET /proposals/solver-stats (latest engine run).
// One line: medicines solved, how many proven optimal (and the largest gap when not all are), CP-SAT vs greedy
// objective improvement on the SAME instances, total solve time, and a link to /methodology. "Details" expands a
// small CP-SAT vs greedy table per objective term with a better / worse / same verdict (text + icon, not colour alone)
// and the honest trade-off note: CP-SAT minimises one weighted total, so on a given run it can leave a few more
// units unmet or expiring than greedy while saving trips. Roles: ADMIN, OFFICER, AUDITOR, WAREHOUSE; pharmacists get
// 403 from the API, so the strip is not rendered (and not fetched) for them. No motion.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowDown, ArrowRight, ArrowUp, ChevronDown, Cpu, Equal } from 'lucide-react'
import { useSolverStats } from '@/api/hooks'
import type { SolverStatsOut } from '@/api/types'
import { Skeleton } from '@/components/ui/skeleton'
import { formatINR, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useAuth } from '@/stores/auth'
import './i18n'

const SOLVER_ROLES = new Set(['ADMIN', 'OFFICER', 'AUDITOR', 'WAREHOUSE'])

/** Solver timings: "0.4 ms" below 10 ms, "412 ms" below 1 s, else "1.2 s". */
export function formatSolverDuration(ms: number | null | undefined): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms)) return '—'
  return ms < 1000 ? `${formatNumber(ms, ms < 10 ? 1 : 0)} ms` : `${formatNumber(ms / 1000, 1)} s`
}

/** API percentages keep their one decimal (11.49 -> '11.5%', 53.0 -> '53%'). */
const pct = (v: number) => `${formatNumber(v, Number.isInteger(Math.round(v * 10) / 10) ? 0 : 1)}%`

type Row = { key: string; label: string; cpsat: number; greedy: number; fmt: (n: number) => string }

function Verdict({ cpsat, greedy }: { cpsat: number; greedy: number }) {
  const { t } = useTranslation()
  if (Math.abs(cpsat - greedy) < 1e-9)
    return (
      <span className="inline-flex items-center gap-1 text-muted">
        <Equal className="size-3.5" aria-hidden />
        {t('wf.solver.same')}
      </span>
    )
  const better = cpsat < greedy // every term is minimised
  return better ? (
    <span className="inline-flex items-center gap-1 font-semibold text-brand-ink">
      <ArrowDown className="size-3.5" aria-hidden />
      {t('wf.solver.better')}
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 font-semibold text-ink">
      <ArrowUp className="size-3.5" aria-hidden />
      {t('wf.solver.worse')}
    </span>
  )
}

function Details({ s }: { s: SolverStatsOut }) {
  const { t } = useTranslation()
  const tot = s.totals
  const all: Row[] = [
    {
      key: 'objective',
      label: t('wf.solver.objective'),
      cpsat: tot.objective_cpsat,
      greedy: tot.objective_greedy,
      fmt: (n) => formatNumber(n),
    },
    {
      key: 'unmet',
      label: t('wf.solver.unmet'),
      cpsat: tot.unmet_units?.cpsat,
      greedy: tot.unmet_units?.greedy,
      fmt: (n) => formatNumber(n),
    },
    {
      key: 'waste',
      label: t('wf.solver.waste'),
      cpsat: tot.waste_units?.cpsat,
      greedy: tot.waste_units?.greedy,
      fmt: (n) => formatNumber(n),
    },
    {
      key: 'trips',
      label: t('wf.solver.trips'),
      cpsat: tot.trips?.cpsat,
      greedy: tot.trips?.greedy,
      fmt: (n) => formatNumber(n),
    },
    {
      key: 'tripCost',
      label: t('wf.solver.tripCost'),
      cpsat: tot.trip_cost_inr?.cpsat,
      greedy: tot.trip_cost_inr?.greedy,
      fmt: (n) => formatINR(n),
    },
  ]
  const rows = all.filter((r) => typeof r.cpsat === 'number' && typeof r.greedy === 'number')
  const o = s.objective
  const alt = s.alternatives
  return (
    <div className="space-y-3 border-t border-line px-3 py-3 text-sm">
      <div className="max-w-3xl overflow-x-auto">
        <table className="w-full min-w-[22rem] text-left text-sm tabular-nums">
          <caption className="sr-only">{t('wf.solver.details')}</caption>
          <thead className="text-xs text-muted">
            <tr>
              <th scope="col" className="py-1 pr-3 font-medium">
                {t('wf.solver.term')}
              </th>
              <th scope="col" className="py-1 pr-3 text-right font-medium">
                {t('wf.solver.cpsat')}
              </th>
              <th scope="col" className="py-1 pr-3 text-right font-medium">
                {t('wf.solver.greedy')}
              </th>
              <th scope="col" className="py-1 font-medium">
                <span className="sr-only">{t('wf.solver.cpsat')}</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((r) => (
              <tr key={r.key}>
                <th scope="row" className="py-1.5 pr-3 font-normal text-muted">
                  {r.label}
                </th>
                <td className="py-1.5 pr-3 text-right font-semibold">{r.fmt(r.cpsat)}</td>
                <td className="py-1.5 pr-3 text-right">{r.fmt(r.greedy)}</td>
                <td className="py-1.5 text-xs">
                  <Verdict cpsat={r.cpsat} greedy={r.greedy} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="list-disc space-y-1 pl-5 text-xs leading-5 text-muted">
        <li>{t('wf.solver.tradeoff')}</li>
        {o && (
          <li>
            {t('wf.solver.weights', {
              alpha: formatNumber(o.alpha_shortfall_x_ved),
              v: formatNumber(o.ved_weight?.V),
              e: formatNumber(o.ved_weight?.E),
              d: formatNumber(o.ved_weight?.D),
              beta: formatNumber(o.beta_waste),
              gamma: formatNumber(o.gamma_trip_cost),
              delta: formatNumber(o.delta_trips),
            })}
          </li>
        )}
        {alt && (
          <li>
            {t('wf.solver.pricing', {
              rows: formatNumber(alt.rows),
              resolves: formatNumber(alt.resolves),
              estimates: formatNumber(alt.estimates),
            })}
          </li>
        )}
        {typeof s.step_ms === 'number' && <li>{t('wf.solver.step', { ms: formatSolverDuration(s.step_ms) })}</li>}
        {tot.greedy_medicines > 0 && <li>{t('wf.solver.fallback', { count: tot.greedy_medicines })}</li>}
      </ul>
      <p className="text-xs text-subtle">
        {t('wf.solver.simulated')}
        {s.run_id ? ` · ${s.run_id}` : ''}
      </p>
    </div>
  )
}

export function SolverStrip({ className }: { className?: string }) {
  const { t } = useTranslation()
  const role = useAuth((s) => s.user?.role)
  const allowed = !!role && SOLVER_ROLES.has(role)
  const q = useSolverStats({ enabled: allowed, staleTime: 60_000 })
  const [open, setOpen] = useState(false)
  if (!allowed || q.error) return null
  if (!q.data) return <Skeleton className={cn('h-11 w-full rounded-xl', className)} />
  const s = q.data
  const tot = s.totals
  const label = (
    <span className="inline-flex items-center gap-1.5 font-semibold text-ink">
      <Cpu className="size-4 text-brand" aria-hidden />
      {t('wf.solver.label')}
    </span>
  )
  if (!tot || !tot.medicines)
    return (
      <div
        role="region"
        aria-label={t('wf.solver.aria')}
        className={cn(
          'flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border border-line bg-surface px-3 py-2 text-sm',
          className,
        )}
      >
        {label}
        <span className="text-muted">{t('wf.solver.noRun')}</span>
      </div>
    )
  const improvement = tot.improvement_pct
  const solvedByCpsat = tot.cpsat_medicines ?? tot.medicines
  return (
    <div
      role="region"
      aria-label={t('wf.solver.aria')}
      className={cn('rounded-xl border border-line bg-surface shadow-card', className)}
    >
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 px-3 py-1.5 text-sm">
        {label}
        <span className="text-muted tabular-nums">{t('wf.solver.medicines', { count: tot.medicines })}</span>
        <span aria-hidden className="text-subtle">
          ·
        </span>
        <span className="text-muted tabular-nums">
          {t('wf.solver.optimal', { optimal: formatNumber(tot.optimal), total: formatNumber(solvedByCpsat) })}
          {tot.optimal < solvedByCpsat &&
            typeof tot.max_gap_pct === 'number' &&
            ` (${t('wf.solver.gap', { gap: pct(tot.max_gap_pct) })})`}
        </span>
        {typeof improvement === 'number' && (
          <>
            <span aria-hidden className="text-subtle">
              ·
            </span>
            <span className={cn('tabular-nums', improvement > 0 ? 'font-semibold text-brand-ink' : 'text-muted')}>
              {improvement >= 0
                ? t('wf.solver.vsGreedy', { pct: pct(improvement) })
                : t('wf.solver.vsGreedyWorse', { pct: `+${pct(-improvement)}` })}
            </span>
          </>
        )}
        <span aria-hidden className="text-subtle">
          ·
        </span>
        <span className="text-muted tabular-nums">
          {t('wf.solver.solve', { ms: formatSolverDuration(tot.solve_ms) })}
        </span>
        <span className="ml-auto flex items-center gap-1">
          <button
            type="button"
            aria-expanded={open}
            aria-label={t('wf.solver.compareAria')}
            onClick={() => setOpen((v) => !v)}
            className="inline-flex min-h-11 items-center gap-1 rounded-lg px-2 text-sm font-medium text-muted hover:bg-surface-2 hover:text-ink"
          >
            {t('wf.solver.compare')}
            <ChevronDown className={cn('size-4 transition-transform duration-150', open && 'rotate-180')} aria-hidden />
          </button>
          <Link
            to="/methodology"
            className="inline-flex min-h-11 items-center gap-1 rounded-lg px-2 text-sm font-semibold text-brand-ink hover:bg-surface-2 hover:underline"
          >
            {t('wf.solver.howItWorks')}
            <ArrowRight className="size-4" aria-hidden />
          </Link>
        </span>
      </div>
      {open && <Details s={s} />}
    </div>
  )
}
