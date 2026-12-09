// RiskCounter: live risk counters for the Scenario Lab: CRITICAL / HIGH facility x medicine pairs (counted from
// GET /risks) plus facilities at risk and critical medicines (GET /dashboard/summary). Each shows the change since
// the value last moved (shared KpiCard Delta with 'since last change'). Icons and tones match the Command Centre
// KpiRow: a risk tone only when that metric is above 0 (UI-POLISH 2.4, D3). Props: className.
import { useTranslation } from 'react-i18next'
import { Building2, OctagonAlert, Pill, TriangleAlert } from 'lucide-react'
import { useDashboardSummary, useRisks } from '@/api/hooks'
import { Delta, KpiCard, useDelta } from '@/components/KpiCard'
import { ErrorState } from '@/components/ui/states'
import { cn } from '@/lib/utils'

export function RiskCounter({ className }: { className?: string }) {
  const { t } = useTranslation()
  const risks = useRisks({ limit: 5000 }, { keepPrevious: true })
  const dash = useDashboardSummary({ keepPrevious: true })
  const critical = risks.data ? risks.data.filter((r) => r.level === 'CRITICAL').length : undefined
  const high = risks.data ? risks.data.filter((r) => r.level === 'HIGH').length : undefined
  const facilities = dash.data?.kpis.facilities_at_risk
  const criticalMeds = dash.data?.kpis.critical_medicines
  const dCrit = useDelta(critical)
  const dHigh = useDelta(high)
  const dFac = useDelta(facilities)
  const dMeds = useDelta(criticalMeds)

  if (risks.isError && dash.isError) {
    return <ErrorState compact error={risks.error} onRetry={() => (risks.refetch(), dash.refetch())} className={className} />
  }
  return (
    <div className={cn('grid grid-cols-2 gap-3', className)}>
      <KpiCard
        label={t('sim.criticalPairs')}
        value={critical}
        icon={OctagonAlert}
        tone={critical ? 'critical' : 'neutral'}
        loading={risks.isLoading}
        hint={<Delta delta={dCrit} showText />}
        to="/"
      />
      <KpiCard
        label={t('sim.highPairs')}
        value={high}
        icon={TriangleAlert}
        tone={high ? 'high' : 'neutral'}
        loading={risks.isLoading}
        hint={<Delta delta={dHigh} showText />}
        to="/"
      />
      <KpiCard
        label={t('sim.facilitiesAtRisk')}
        value={facilities}
        icon={Building2}
        tone="neutral"
        loading={dash.isLoading}
        hint={<Delta delta={dFac} showText />}
      />
      <KpiCard
        label={t('sim.criticalMedicines')}
        value={criticalMeds}
        icon={Pill}
        tone={criticalMeds ? 'critical' : 'neutral'}
        loading={dash.isLoading}
        hint={<Delta delta={dMeds} showText />}
      />
    </div>
  )
}
