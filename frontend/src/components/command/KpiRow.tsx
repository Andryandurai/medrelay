// KpiRow (Command Centre): facilities at risk, critical medicines, INR at expiry risk (30 days), pending approvals
// (GET /dashboard/summary) and the simulated date with a time-machine chip (GET /sim/state; the +1 day control lives in the top bar).
// Props: className. Numbers are never hard-coded.
// Neutral icon tiles except Critical medicines (critical only above 0) and Pending approvals (brand);
// cards enter staggered (50 ms), remember their last value per session (no recount on revisit), and the risk /
// neutral trend makes a changed card flash once with an inline delta. The root is the tour target 'kpis'.
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Building2, CalendarDays, ClipboardCheck, FlaskConical, Hourglass, Pill, Play } from 'lucide-react'
import { useDashboardSummary, useSimState } from '@/api/hooks'
import { KpiCard } from '@/components/KpiCard'
import { Skeleton } from '@/components/ui/skeleton'
import { ErrorState } from '@/components/ui/states'
import { formatDate, formatINR, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'
import './strings'

export function SimDateCard({ className }: { className?: string }) {
  const { t, i18n } = useTranslation()
  const sim = useSimState()
  const active = sim.data?.active_scenarios?.length ?? 0
  return (
    <div
      className={cn(
        'flex min-h-[8.75rem] min-w-0 animate-slide-up flex-col rounded-xl border border-line bg-surface p-4 shadow-card',
        className,
      )}
      style={{ animationDelay: '200ms' }}
    >
      <div className="flex items-start justify-between gap-3">
        <p className="line-clamp-2 min-h-[2.25rem] text-[13px] leading-[1.125rem] font-medium text-muted">
          {t('command.simDate')}
        </p>
        <span className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg bg-surface-2 text-muted">
          <CalendarDays className="size-4.5" aria-hidden />
        </span>
      </div>
      {sim.isLoading ? (
        <Skeleton className="mt-2 h-9 w-32" />
      ) : (
        <p
          className={cn(
            'mt-1 overflow-hidden whitespace-nowrap tabular-nums',
            // Tamil dates ('12 டிச., 2026') are wider: one step smaller on the same 2.25rem line, so they fit unclipped.
            i18n.language === 'ta' ? 'text-[1.5rem] leading-9 font-semibold tracking-tight' : 'text-metric',
          )}
        >
          {sim.data ? (
            <span key={sim.data.current_sim_date} className="inline-block animate-tick">
              {formatDate(sim.data.current_sim_date, i18n.language)}
            </span>
          ) : (
            '—'
          )}
        </p>
      )}
      <div className="mt-auto flex flex-wrap items-center gap-x-2 gap-y-1 pt-1">
        <Link
          to="/time-machine"
          className="-ml-1 inline-flex min-h-8 items-center gap-1 rounded-full border border-line-strong px-2.5 text-xs font-semibold text-brand-ink hover:bg-surface-2 pointer-coarse:min-h-11"
        >
          <Play className="size-3.5" aria-hidden />
          {t('command.timeMachine')}
        </Link>
        <span className="flex items-center gap-1 text-xs text-subtle">
          {active ? (
            <>
              <FlaskConical className="size-3.5 text-medium-fg" aria-hidden />
              {t('command.scenariosActive', { count: active })}
            </>
          ) : (
            t('command.noScenario')
          )}
        </span>
      </div>
    </div>
  )
}

export function KpiRow({ className }: { className?: string }) {
  const { t } = useTranslation()
  const q = useDashboardSummary()
  const k = q.data?.kpis
  const loading = q.isLoading
  return (
    <div data-tour="kpis" className={cn('grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5', className)}>
      {q.isError ? (
        <div className="col-span-2 rounded-xl border border-line bg-surface md:col-span-3 xl:col-span-4">
          <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
        </div>
      ) : (
        <>
          <KpiCard
            label={t('kpi.facilitiesAtRisk')}
            value={k?.facilities_at_risk}
            loading={loading}
            icon={Building2}
            tone="neutral"
            hint={t('command.kpiHintRisk')}
            enterDelayMs={0}
            memoryKey="cc.facilitiesAtRisk"
            trend="risk"
          />
          <KpiCard
            label={t('kpi.criticalMedicines')}
            value={k?.critical_medicines}
            loading={loading}
            icon={Pill}
            tone={k && k.critical_medicines > 0 ? 'critical' : 'neutral'}
            hint={t('command.kpiHintCritical')}
            enterDelayMs={50}
            memoryKey="cc.criticalMedicines"
            trend="risk"
          />
          <KpiCard
            label={t('kpi.expiryValue30d')}
            value={k?.expiry_value_30d_inr}
            format={(n) => formatINR(n, { compact: true })}
            loading={loading}
            icon={Hourglass}
            tone="neutral"
            enterDelayMs={100}
            memoryKey="cc.expiryValue30d"
            trend="neutral"
            hint={k ? t('command.kpiHintExpiryUnits', { units: formatNumber(k.units_at_risk_30d) }) : undefined}
            to="/expiry"
          />
          <KpiCard
            label={t('kpi.pendingApprovals')}
            value={k?.pending_approvals}
            loading={loading}
            icon={ClipboardCheck}
            tone="brand"
            hint={t('command.kpiHintPending')}
            enterDelayMs={150}
            memoryKey="cc.pendingApprovals"
            trend="neutral"
            to="/redistribution"
          />
        </>
      )}
      <SimDateCard className="col-span-2 md:col-span-1" />
    </div>
  )
}
