// KpiRow (Command Centre): facilities at risk, critical medicines, INR at expiry risk (30 days), pending approvals
// (GET /dashboard/summary) and the simulated date with a time-machine chip (GET /sim/state; the +1 day control lives in the top bar).
// Props: className. Numbers are never hard-coded.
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
    <div className={cn('flex min-w-0 flex-col rounded-xl border border-line bg-surface p-4 shadow-card', className)}>
      <div className="flex items-start justify-between gap-3">
        <p className="text-sm font-medium text-muted">{t('command.simDate')}</p>
        <span className="inline-flex size-9 shrink-0 items-center justify-center rounded-lg bg-brand-soft text-brand-ink">
          <CalendarDays className="size-5" aria-hidden />
        </span>
      </div>
      {sim.isLoading ? (
        <Skeleton className="mt-2 h-9 w-32" />
      ) : (
        <p className="mt-1 text-[1.75rem] leading-9 font-semibold tracking-tight whitespace-nowrap tabular-nums">
          {sim.data ? formatDate(sim.data.current_sim_date, i18n.language) : '—'}
        </p>
      )}
      <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1">
        <Link
          to="/time-machine"
          className="-ml-1 inline-flex min-h-8 items-center gap-1 rounded-full border border-line-strong px-2.5 text-xs font-semibold text-brand-ink hover:bg-surface-2"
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
    <div className={cn('grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5', className)}>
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
            tone={k && k.facilities_at_risk > 0 ? 'high' : 'brand'}
            hint={t('command.kpiHintRisk')}
          />
          <KpiCard
            label={t('kpi.criticalMedicines')}
            value={k?.critical_medicines}
            loading={loading}
            icon={Pill}
            tone={k && k.critical_medicines > 0 ? 'critical' : 'brand'}
            hint={t('command.kpiHintCritical')}
          />
          <KpiCard
            label={t('kpi.expiryValue30d')}
            value={k?.expiry_value_30d_inr}
            format={(n) => formatINR(n, { compact: true })}
            loading={loading}
            icon={Hourglass}
            tone={k && k.expiry_value_30d_inr > 0 ? 'medium' : 'brand'}
            hint={k ? t('command.kpiHintExpiryUnits', { units: formatNumber(k.units_at_risk_30d) }) : undefined}
            to="/expiry"
          />
          <KpiCard
            label={t('kpi.pendingApprovals')}
            value={k?.pending_approvals}
            loading={loading}
            icon={ClipboardCheck}
            hint={t('command.kpiHintPending')}
            to="/redistribution"
          />
        </>
      )}
      <SimDateCard className="col-span-2 md:col-span-1" />
    </div>
  )
}
