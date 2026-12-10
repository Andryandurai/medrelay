// TransferCard: one kanban card. Top row: the compact RelayTrack (where the transfer is in its relay; replaces the
// status badge) and the receiver's urgency RiskChip. Then the medicine, donor -> receiver, a meta line (quantity,
// travel time, date; icons with ' · ' separators) and badges (received quantity, mismatch).
// Actions: one filled button (Dispatch or Receive, per proposal.allowed_actions), then 'Cancel
// transfer' as a quiet ghost button last; the transfer note PDF and Details sit in a footer row.
// Props: transfer (Proposal), onDispatch(p), onReceive(p), onCancel?(p) (shown for APPROVED transfers when the
// user holds proposal:reject), dispatching? (this card's dispatch is pending), arrived? (just moved here: a brief
// teal wash, animate-arrive, instead of the default fade), className.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import {
  Ban,
  CalendarClock,
  Clock,
  ExternalLink,
  FileDown,
  Package,
  PackageCheck,
  Snowflake,
  TriangleAlert,
  Truck,
} from 'lucide-react'
import { downloadTransferNote } from '@/api/hooks'
import type { Proposal } from '@/api/types'
import { MedicineName } from '@/components/EntityName'
import { RiskChip } from '@/components/RiskChip'
import { RouteLine, StatusBadge } from '@/components/studio/shared'
import { Badge } from '@/components/ui/badge'
import { Button, buttonClasses } from '@/components/ui/button'
import { toast } from '@/components/ui/toast'
import { formatDate, formatMinutes, formatQty } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useCan } from '@/stores/auth'
import { relayDone, RelayTrack } from './RelayTrack'
import '@/components/studio/i18n'

export function TransferCard({
  transfer: p,
  onDispatch,
  onReceive,
  onCancel,
  dispatching,
  arrived,
  className,
}: {
  transfer: Proposal
  onDispatch?: (p: Proposal) => void
  onReceive?: (p: Proposal) => void
  onCancel?: (p: Proposal) => void
  dispatching?: boolean
  arrived?: boolean
  className?: string
}) {
  const { t, i18n } = useTranslation()
  const [downloading, setDownloading] = useState(false)
  const lang = i18n.language
  const canDispatch = p.allowed_actions.includes('dispatch')
  const canReceive = p.allowed_actions.includes('receive')
  // The backend lets approvers (proposal:reject) cancel an APPROVED transfer before it is dispatched.
  const canCancel = useCan('proposal:reject') && p.status === 'APPROVED'
  // Lifecycle states (approved and later) show the relay; rejected / cancelled / expired keep a status badge.
  const onTrack = relayDone(p.status) >= 2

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

  const sep = (
    <span aria-hidden className="text-subtle">
      ·
    </span>
  )
  const showReceived = p.received_qty !== null && (p.status === 'RECEIVED' || p.status === 'CLOSED')
  const dispatchBtn = canDispatch && onDispatch
  const receiveBtn = canReceive && onReceive
  const cancelBtn = canCancel && onCancel

  return (
    <article
      className={cn(
        'rounded-lg border border-line bg-surface p-3 shadow-card',
        arrived ? 'animate-arrive' : 'animate-fade-in',
        className,
      )}
      aria-label={`${p.medicine.display_name || p.medicine.name}: ${p.from_facility.name} → ${p.to_facility.name}`}
    >
      <div className="mb-2 flex items-center justify-between gap-2">
        {onTrack ? <RelayTrack proposal={p} compact /> : <StatusBadge status={p.status} />}
        {p.receiver_level && <RiskChip level={p.receiver_level} size="sm" />}
      </div>
      <div className="flex items-start justify-between gap-2">
        <MedicineName medicine={p.medicine} className="text-sm font-semibold" />
        {p.medicine.cold_chain && (
          <Snowflake className="mt-0.5 size-4 shrink-0 text-brand-ink" aria-label={t('common.coldChain')} role="img" />
        )}
      </div>
      <div className="mt-1 text-xs text-muted">
        <RouteLine from={p.from_facility} to={p.to_facility} />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs">
        <span className="inline-flex items-center gap-1 font-semibold tabular-nums">
          <Package className="size-3.5 text-subtle" aria-hidden />
          {formatQty(p.qty, p.medicine.unit)}
        </span>
        {sep}
        <span className="inline-flex items-center gap-1 text-muted tabular-nums">
          <Clock className="size-3.5 text-subtle" aria-hidden />
          {formatMinutes(p.travel_minutes)}
        </span>
        {dateLine && (
          <>
            {sep}
            <span className="inline-flex items-center gap-1 text-muted">
              <CalendarClock className="size-3.5 text-subtle" aria-hidden />
              {dateLine}
            </span>
          </>
        )}
      </div>
      {(showReceived || p.mismatch) && (
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          {showReceived && (
            <Badge tone="neutral">
              {t('wf.transfers.receivedQty', { qty: formatQty(p.received_qty, p.medicine.unit) })}
            </Badge>
          )}
          {p.mismatch && (
            <Badge tone="medium">
              <TriangleAlert className="size-3" aria-hidden />
              {t('wf.transfers.mismatch')}
            </Badge>
          )}
        </div>
      )}
      {(dispatchBtn || receiveBtn || cancelBtn) && (
        <div className="mt-3 flex flex-wrap items-center gap-1.5">
          {dispatchBtn && (
            <Button onClick={() => onDispatch(p)} loading={dispatching}>
              <Truck className="size-4" aria-hidden />
              {t('actions.dispatch')}
            </Button>
          )}
          {receiveBtn && (
            <Button onClick={() => onReceive(p)}>
              <PackageCheck className="size-4" aria-hidden />
              {t('actions.receive')}
            </Button>
          )}
          {cancelBtn && (
            <Button variant="ghost" onClick={() => onCancel(p)} className="text-muted hover:text-ink">
              <Ban className="size-4" aria-hidden />
              {t('wf.transfers.cancel')}
            </Button>
          )}
        </div>
      )}
      <div className="mt-3 flex items-center gap-1 border-t border-line pt-2">
        <Button
          size="sm"
          variant="ghost"
          onClick={download}
          loading={downloading}
          aria-label={`${t('wf.transfers.note')} #${p.id}`}
          className="text-muted hover:text-ink"
        >
          <FileDown className="size-4" aria-hidden />
          PDF
        </Button>
        <Link
          to={`/redistribution?proposal=${p.id}&status=all`}
          className={buttonClasses('ghost', 'sm', 'ml-auto text-brand-ink')}
        >
          {t('wf.transfers.details')}
          <ExternalLink className="size-3.5" aria-hidden />
        </Link>
      </div>
    </article>
  )
}
