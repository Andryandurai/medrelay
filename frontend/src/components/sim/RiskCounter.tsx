// RiskCounter: live risk counters for the Scenario Lab: CRITICAL / HIGH facility x medicine pairs (counted from
// GET /risks) plus facilities at risk and critical medicines (GET /dashboard/summary). Each shows the change since
// the value last moved (arrow + text). Props: className.
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowDown, ArrowUp, Building2, OctagonAlert, Pill, TriangleAlert } from 'lucide-react'
import { useDashboardSummary, useRisks } from '@/api/hooks'
import { KpiCard } from '@/components/KpiCard'
import { ErrorState } from '@/components/ui/states'
import { cn } from '@/lib/utils'

/** Remembers the change between the last two DIFFERENT values of `value`. */
export function useDelta(value: number | null | undefined): number | null {
  const prev = useRef<number | null>(null)
  const [delta, setDelta] = useState<number | null>(null)
  useEffect(() => {
    if (typeof value !== 'number') return
    if (prev.current !== null && prev.current !== value) setDelta(value - prev.current)
    prev.current = value
  }, [value])
  return delta
}

function Delta({ delta }: { delta: number | null }) {
  const { t } = useTranslation()
  if (!delta) return null
  const up = delta > 0
  const Icon = up ? ArrowUp : ArrowDown
  return (
    <span className={cn('inline-flex items-center gap-0.5 font-medium', up ? 'text-critical-fg' : 'text-low-fg')}>
      <Icon className="size-3.5" aria-hidden />
      <span aria-hidden>{Math.abs(delta)}</span>
      <span className="sr-only">{up ? t('sim.up', { n: delta }) : t('sim.down', { n: -delta })}</span>
    </span>
  )
}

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
        tone="critical"
        loading={risks.isLoading}
        hint={<Delta delta={dCrit} />}
        to="/"
      />
      <KpiCard
        label={t('sim.highPairs')}
        value={high}
        icon={TriangleAlert}
        tone="high"
        loading={risks.isLoading}
        hint={<Delta delta={dHigh} />}
        to="/"
      />
      <KpiCard
        label={t('sim.facilitiesAtRisk')}
        value={facilities}
        icon={Building2}
        loading={dash.isLoading}
        hint={<Delta delta={dFac} />}
      />
      <KpiCard
        label={t('sim.criticalMedicines')}
        value={criticalMeds}
        icon={Pill}
        loading={dash.isLoading}
        hint={<Delta delta={dMeds} />}
      />
    </div>
  )
}
