// RecommendedActions (medicine detail): open transfer proposals into / out of this facility for this medicine
// (links to /redistribution?proposal=id), a "Draft PO" link to the Procurement Planner and a use-first list
// built from the FEFO batch projection.
// Props: facilityId, medicineId, batches (ForecastBatch[] | undefined), unit?, className.
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowRight, Clock, FileText, Truck } from 'lucide-react'
import { useProposals } from '@/api/hooks'
import type { ForecastBatch, Proposal } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { ErrorState } from '@/components/ui/states'
import { buttonClasses } from '@/components/ui/button'
import { formatDate, formatINR, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

const OPEN = 'PROPOSED,APPROVED,DISPATCHED,IN_TRANSIT'

function ProposalLink({ p }: { p: Proposal }) {
  const { t, i18n } = useTranslation()
  return (
    <Link
      to={`/redistribution?proposal=${p.id}`}
      className="flex min-h-11 items-center gap-3 rounded-lg border border-line px-3 py-2 text-sm hover:border-brand/50 hover:bg-surface-2/60"
    >
      <Truck className="size-4 shrink-0 text-brand" aria-hidden />
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">
          {t('forecast.fromTo', { from: p.from_facility.name, to: p.to_facility.name })}
        </span>
        <span className="block text-xs text-muted tabular-nums">
          {formatNumber(p.qty)} {p.medicine.unit} · {formatINR(p.value_inr)}
          {p.batch ? ` · ${t('forecast.expiresOn', { date: formatDate(p.batch.expiry_date, i18n.language) })}` : ''}
        </span>
      </span>
      <Badge tone={p.status === 'PROPOSED' ? 'brand' : 'neutral'}>{p.status}</Badge>
      <ArrowRight className="size-4 shrink-0 text-subtle" aria-hidden />
      <span className="sr-only">{t('forecast.openProposal')}</span>
    </Link>
  )
}

export function RecommendedActions({
  facilityId,
  medicineId,
  batches,
  className,
}: {
  facilityId: number
  medicineId: number
  batches: ForecastBatch[] | undefined
  className?: string
}) {
  const { t, i18n } = useTranslation()
  const q = useProposals({ facility_id: facilityId, medicine_id: medicineId, status: OPEN })
  const props = (q.data ?? []).filter((p) => p.medicine.id === medicineId)
  const into = props.filter((p) => p.to_facility.id === facilityId)
  const outOf = props.filter((p) => p.from_facility.id === facilityId)
  const useFirst = (batches ?? [])
    .filter((b) => b.action === 'USE_FIRST')
    .sort((a, b) => a.expiry_date.localeCompare(b.expiry_date))

  return (
    <div className={cn('space-y-4', className)}>
      <div>
        <h3 className="mb-2 text-xs font-semibold tracking-wide text-subtle uppercase">{t('forecast.proposalsIn')}</h3>
        {q.isLoading ? (
          <Skeleton className="h-11 w-full" />
        ) : q.isError ? (
          <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
        ) : into.length ? (
          <ul className="space-y-2">
            {into.map((p) => (
              <li key={p.id}>
                <ProposalLink p={p} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted">{t('forecast.noProposals')}</p>
        )}
      </div>

      {outOf.length > 0 && (
        <div>
          <h3 className="mb-2 text-xs font-semibold tracking-wide text-subtle uppercase">
            {t('forecast.proposalsOut')}
          </h3>
          <ul className="space-y-2">
            {outOf.map((p) => (
              <li key={p.id}>
                <ProposalLink p={p} />
              </li>
            ))}
          </ul>
        </div>
      )}

      <div>
        <Link
          to={`/procurement?facility_id=${facilityId}`}
          className={buttonClasses('outline', 'md', 'w-full justify-start')}
        >
          <FileText className="size-4 text-brand" aria-hidden />
          <span className="min-w-0 flex-1 truncate text-left">{t('forecast.draftPo')}</span>
          <ArrowRight className="size-4 text-subtle" aria-hidden />
        </Link>
        <p className="mt-1 text-xs text-subtle">{t('forecast.draftPoHint')}</p>
      </div>

      <div>
        <h3 className="mb-2 text-xs font-semibold tracking-wide text-subtle uppercase">{t('forecast.useFirst')}</h3>
        {useFirst.length ? (
          <ul className="space-y-1.5">
            {useFirst.map((b) => (
              <li key={b.id} className="flex items-center gap-2 text-sm">
                <Clock className="size-4 shrink-0 text-brand" aria-hidden />
                <span className="font-mono text-xs">{b.lot_no}</span>
                <span className="text-muted">
                  {t('forecast.expiresOn', { date: formatDate(b.expiry_date, i18n.language) })}
                </span>
                <span className="ml-auto tabular-nums">{formatNumber(b.qty_on_hand)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted">{t('forecast.useFirstEmpty')}</p>
        )}
      </div>
    </div>
  )
}
