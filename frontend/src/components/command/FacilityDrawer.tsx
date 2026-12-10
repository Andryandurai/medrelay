// FacilityDrawer (Command Centre map): a side drawer for one facility with its type, cold chain, value at risk,
// risk counts and its top risks (GET /risks?facility_id=&limit=5), plus a link to /facilities/:id.
// The facility's data trust score and issue count (GET /quality/summary, cached) in the facts.
// Props: facility (FacilitySummary | null; null = closed), onClose.
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowRight, Snowflake, TriangleAlert } from 'lucide-react'
import { useRisks } from '@/api/hooks'
import type { FacilitySummary } from '@/api/types'
import { LEVELS } from '@/api/types'
import { CoverRibbon } from '@/components/CoverRibbon'
import { MedicineName } from '@/components/EntityName'
import { RiskChip } from '@/components/RiskChip'
import { buttonClasses } from '@/components/ui/button'
import { Drawer } from '@/components/ui/dialog'
import { SkeletonText } from '@/components/ui/skeleton'
import { ErrorState } from '@/components/ui/states'
import { formatDayRange, formatINR, formatNumber } from '@/lib/format'
import { FacilityTrustFact } from './DataTrust'
import './strings'

export function FacilityDrawer({ facility, onClose }: { facility: FacilitySummary | null; onClose: () => void }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const open = !!facility
  const rq = useRisks({ facility_id: facility?.id, limit: 5 }, { enabled: open })
  const risks = (rq.data ?? []).filter((r) => r.facility.id === facility?.id)

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={
        facility ? (
          <span className="inline-flex items-center gap-2">
            {facility.label && (
              <span className="inline-flex size-6 items-center justify-center rounded bg-brand text-xs font-bold text-brand-fg">
                {facility.label}
              </span>
            )}
            {facility.name}
          </span>
        ) : (
          ''
        )
      }
      footer={
        facility && (
          <Link to={`/facilities/${facility.id}`} className={buttonClasses('primary', 'md')} onClick={onClose}>
            {t('command.drawer.openFacility')}
            <ArrowRight className="size-4" aria-hidden />
          </Link>
        )
      }
    >
      {facility && (
        <div className="space-y-5 p-4">
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <div>
              <dt className="text-xs text-subtle">{t('command.drawer.type')}</dt>
              <dd className="font-medium">
                {t(`command.facilityType.${facility.type}`, { defaultValue: facility.type })}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-subtle">{t('command.drawer.coldChain')}</dt>
              <dd className="flex items-center gap-1 font-medium">
                {facility.has_cold_chain ? (
                  facility.fridge_online ? (
                    <>
                      <Snowflake className="size-4 text-brand" aria-hidden />
                      {t('command.drawer.fridgeOnline')}
                    </>
                  ) : (
                    <>
                      <TriangleAlert className="size-4 text-high-fg" aria-hidden />
                      {t('command.drawer.fridgeOffline')}
                    </>
                  )
                ) : (
                  t('command.drawer.noColdChain')
                )}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-subtle">{t('command.drawer.valueAtRisk')}</dt>
              <dd className="font-semibold tabular-nums">{formatINR(facility.value_at_risk_inr, { compact: true })}</dd>
            </div>
            <div>
              <dt className="text-xs text-subtle">{t('facilityPage.freshness')}</dt>
              <dd className="font-medium">
                {facility.freshness === 'STALE' ? t('facilityPage.stale') : t('facilityPage.fresh')}
              </dd>
            </div>
            <FacilityTrustFact facilityId={facility.id} />
          </dl>

          <div>
            <h3 className="mb-2 text-xs font-semibold tracking-wide text-subtle uppercase">
              {t('command.drawer.riskCounts')}
            </h3>
            <ul className="flex flex-wrap gap-2">
              {LEVELS.map((l) => (
                <li key={l} className="inline-flex items-center gap-1 text-sm">
                  <RiskChip level={l} size="sm" />
                  <span className="font-semibold tabular-nums">{formatNumber(facility.risk_counts?.[l] ?? 0)}</span>
                </li>
              ))}
            </ul>
          </div>

          <div>
            <h3 className="mb-2 text-xs font-semibold tracking-wide text-subtle uppercase">
              {t('command.drawer.topRisks')}
            </h3>
            {rq.isLoading ? (
              <SkeletonText lines={4} />
            ) : rq.isError ? (
              <ErrorState compact error={rq.error} onRetry={() => rq.refetch()} />
            ) : risks.length === 0 ? (
              <p className="text-sm text-muted">{t('command.drawer.noRisks')}</p>
            ) : (
              <ul className="space-y-2">
                {risks.map((r) => (
                  <li key={r.id}>
                    <button
                      type="button"
                      onClick={() => {
                        onClose()
                        navigate(`/medicine/${r.facility.id}/${r.medicine.id}`)
                      }}
                      className="w-full rounded-lg border border-line p-3 text-left hover:border-brand/50 hover:bg-surface-2/60"
                    >
                      <span className="flex items-center justify-between gap-2">
                        <MedicineName medicine={r.medicine} className="text-sm font-medium" />
                        <RiskChip level={r.level} size="sm" />
                      </span>
                      <span className="mt-2 flex items-center gap-3 text-xs text-muted">
                        <CoverRibbon
                          className="flex-1"
                          days_of_cover={r.days_of_cover}
                          lead_time_days={r.lead_time_days}
                          level={r.level}
                        />
                        <span className="shrink-0 tabular-nums">{formatDayRange(r.days_p10, r.days_p90)}</span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </Drawer>
  )
}
