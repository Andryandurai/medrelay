// TransferCard: one kanban card (medicine, donor -> receiver, qty, ETA / dates, status) with Dispatch and Receive
// buttons per proposal.allowed_actions, a transfer note PDF button and a link to the proposal in the Studio.
// Props: transfer (Proposal), onDispatch(p), onReceive(p), onCancel?(p) (shown for APPROVED transfers when the
// user holds proposal:reject), dispatching? (this card's dispatch is pending).
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Ban, ExternalLink, FileDown, PackageCheck, Snowflake, TriangleAlert, Truck } from 'lucide-react'
import { downloadTransferNote } from '@/api/hooks'
import type { Proposal } from '@/api/types'
import { MedicineName } from '@/components/EntityName'
import { RiskChip } from '@/components/RiskChip'
import { RouteLine, StatusBadge } from '@/components/studio/shared'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { toast } from '@/components/ui/toast'
import { formatDate, formatMinutes, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useCan } from '@/stores/auth'
import '@/components/studio/i18n'

export function TransferCard({
  transfer: p,
  onDispatch,
  onReceive,
  onCancel,
  dispatching,
  className,
}: {
  transfer: Proposal
  onDispatch?: (p: Proposal) => void
  onReceive?: (p: Proposal) => void
  onCancel?: (p: Proposal) => void
  dispatching?: boolean
  className?: string
}) {
  const { t, i18n } = useTranslation()
  const [downloading, setDownloading] = useState(false)
  const lang = i18n.language
  const canDispatch = p.allowed_actions.includes('dispatch')
  const canReceive = p.allowed_actions.includes('receive')
  // The backend lets approvers (proposal:reject) cancel an APPROVED transfer before it is dispatched.
  const canCancel = useCan('proposal:reject') && p.status === 'APPROVED'

  const download = async () => {
    setDownloading(true)
    try {
      await downloadTransferNote(p.id)
    } catch (e) {
      toast.error(e)
    } finally {
      setDownloading(false)
    }
  }

  const dateLine =
    p.status === 'RECEIVED' || p.status === 'CLOSED'
      ? p.received_sim_date && t('wf.transfers.receivedOn', { date: formatDate(p.received_sim_date, lang) })
      : p.status === 'DISPATCHED' || p.status === 'IN_TRANSIT'
        ? p.eta_sim_date
          ? t('wf.transfers.eta', { date: formatDate(p.eta_sim_date, lang) })
          : p.dispatched_sim_date && t('wf.transfers.dispatchedOn', { date: formatDate(p.dispatched_sim_date, lang) })
        : p.status === 'APPROVED'
          ? p.eta_sim_date
            ? t('wf.transfers.eta', { date: formatDate(p.eta_sim_date, lang) })
            : p.approved_sim_date && t('wf.transfers.approvedOn', { date: formatDate(p.approved_sim_date, lang) })
          : null

  return (
    <article
      className={cn('animate-fade-in rounded-lg border border-line bg-surface p-3 shadow-card', className)}
      aria-label={`${p.medicine.display_name || p.medicine.name}: ${p.from_facility.name} → ${p.to_facility.name}`}
    >
      <div className="flex items-start justify-between gap-2">
        <MedicineName medicine={p.medicine} className="text-sm font-semibold" />
        {p.medicine.cold_chain && <Snowflake className="mt-0.5 size-4 shrink-0 text-brand-ink" aria-label="Cold chain" role="img" />}
      </div>
      <div className="mt-1 text-xs text-muted">
        <RouteLine from={p.from_facility} to={p.to_facility} />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        <span className="font-semibold tabular-nums">
          {formatNumber(p.qty)} {p.medicine.unit}
        </span>
        <span className="text-muted tabular-nums">{formatMinutes(p.travel_minutes)}</span>
        {dateLine && <span className="text-muted">{dateLine}</span>}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <StatusBadge status={p.status} />
        {p.receiver_level && <RiskChip level={p.receiver_level} size="sm" />}
        {p.received_qty !== null && (p.status === 'RECEIVED' || p.status === 'CLOSED') && (
          <Badge tone="neutral">{t('wf.transfers.receivedQty', { qty: formatNumber(p.received_qty) })}</Badge>
        )}
        {p.mismatch && (
          <Badge tone="medium">
            <TriangleAlert className="size-3" aria-hidden />
            {t('wf.transfers.mismatch')}
          </Badge>
        )}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        {canDispatch && onDispatch && (
          <Button size="sm" onClick={() => onDispatch(p)} loading={dispatching} className="min-h-11 sm:min-h-9">
            <Truck className="size-4" aria-hidden />
            {t('actions.dispatch')}
          </Button>
        )}
        {canReceive && onReceive && (
          <Button size="sm" onClick={() => onReceive(p)} className="min-h-11 sm:min-h-9">
            <PackageCheck className="size-4" aria-hidden />
            {t('actions.receive')}
          </Button>
        )}
        {canCancel && onCancel && (
          <Button size="sm" variant="outline" onClick={() => onCancel(p)} className="min-h-11 sm:min-h-9">
            <Ban className="size-4" aria-hidden />
            {t('wf.transfers.cancel')}
          </Button>
        )}
        <Button
          size="sm"
          variant="ghost"
          onClick={download}
          loading={downloading}
          aria-label={`${t('wf.transfers.note')} #${p.id}`}
          className="min-h-11 sm:min-h-9"
        >
          <FileDown className="size-4" aria-hidden />
          PDF
        </Button>
        <Link
          to={`/redistribution?proposal=${p.id}&status=all`}
          className="ml-auto inline-flex min-h-11 items-center gap-1 rounded-md px-1 text-xs font-medium text-brand-ink hover:underline sm:min-h-9"
        >
          {t('wf.transfers.details')}
          <ExternalLink className="size-3.5" aria-hidden />
        </Link>
      </div>
    </article>
  )
}
