// Transfers board ("Transfers tracker"): kanban Approved -> Dispatched / In transit -> Received / Closed,
// with Rejected / Expired / Superseded collapsed below. Dispatch and Receive follow allowed_actions; Receive opens a
// dialog with the received quantity prefilled. Proposed items live in the Redistribution Studio (linked count).
// Each card shows its relay (compact RelayTrack); after a dispatch or receipt the card that moved
// gets a brief teal wash in its new column (animate-arrive, 1200ms); empty columns say how cards arrive; the board
// grid is the guided demo's 'transfers-board' target.
// Trip plan (docs/engines/optim.md section 3): a second view, "Trip plan" (?view=plan), bundles approved transfers into
// multi-stop van routes from GET /routing/plan (components/routing/TripPlan). The board stays the default view, so its
// regions, articles and tour target are unchanged.
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowRight, CircleCheckBig, PackageOpen, Truck } from 'lucide-react'
import { useCancelTransfer, useDispatchTransfer, useProposals, useTransfers } from '@/api/hooks'
import type { Proposal, ProposalStatus } from '@/api/types'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { PageHeader } from '@/components/PageHeader'
import { TripPlan } from '@/components/routing/TripPlan'
import { ReceiveDialog } from '@/components/transfers/ReceiveDialog'
import { TransferCard } from '@/components/transfers/TransferCard'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { TabPanel, Tabs } from '@/components/ui/tabs'
import { toast } from '@/components/ui/toast'
import { formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'
import '@/components/studio/i18n'

type ColumnDef = {
  key: string
  titleKey: string
  emptyKey: string
  statuses: ProposalStatus[]
  icon: typeof Truck
  sortDate: (p: Proposal) => string | null
  desc?: boolean
}

const COLUMNS: ColumnDef[] = [
  {
    key: 'approved',
    titleKey: 'wf.transfers.colApproved',
    emptyKey: 'wf.transfers.emptyApproved',
    statuses: ['APPROVED'],
    icon: CircleCheckBig,
    sortDate: (p) => p.approved_sim_date,
  },
  {
    key: 'moving',
    titleKey: 'wf.transfers.colMoving',
    emptyKey: 'wf.transfers.emptyMoving',
    statuses: ['DISPATCHED', 'IN_TRANSIT'],
    icon: Truck,
    sortDate: (p) => p.eta_sim_date ?? p.dispatched_sim_date,
  },
  {
    key: 'done',
    titleKey: 'wf.transfers.colDone',
    emptyKey: 'wf.transfers.emptyDone',
    statuses: ['RECEIVED', 'CLOSED'],
    icon: PackageOpen,
    sortDate: (p) => p.received_sim_date,
    desc: true,
  },
]
const OTHER: ProposalStatus[] = ['REJECTED', 'CANCELLED', 'EXPIRED_PROPOSAL', 'SUPERSEDED']
const OTHER_LIMIT = 30

function byDate(get: (p: Proposal) => string | null, desc?: boolean) {
  return (a: Proposal, b: Proposal) => {
    const da = get(a) ?? ''
    const db = get(b) ?? ''
    if (da === db) return b.id - a.id
    return (da < db ? -1 : 1) * (desc ? -1 : 1)
  }
}

export default function Transfers() {
  const { t } = useTranslation()
  const [params, setParams] = useSearchParams()
  const view = params.get('view') === 'plan' ? 'plan' : 'board'
  const setView = (v: string) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        if (v === 'plan') next.set('view', 'plan')
        else next.delete('view')
        return next
      },
      { replace: true },
    )
  const transfers = useTransfers()
  const pending = useProposals({ status: 'PROPOSED' })
  // The default /transfers list stops at the lifecycle states; closed-out ones are fetched when expanded.
  const [otherOpen, setOtherOpen] = useState(false)
  const otherQ = useTransfers(OTHER.join(','), { enabled: otherOpen })
  const dispatch = useDispatchTransfer()
  const [receiving, setReceiving] = useState<Proposal | null>(null)
  const [dispatchingId, setDispatchingId] = useState<number | null>(null)
  const cancel = useCancelTransfer()
  const [cancelling, setCancelling] = useState<Proposal | null>(null)
  // The card that just moved columns (dispatch / receipt): it arrives with a teal wash for 1200ms.
  const [justMoved, setJustMoved] = useState<number | null>(null)
  useEffect(() => {
    if (justMoved === null) return
    const id = setTimeout(() => setJustMoved(null), 1200)
    return () => clearTimeout(id)
  }, [justMoved])

  const grouped = useMemo(() => {
    const rows = transfers.data ?? []
    return {
      columns: COLUMNS.map((c) => ({
        ...c,
        items: rows.filter((p) => c.statuses.includes(p.status)).sort(byDate(c.sortDate, c.desc)),
      })),
    }
  }, [transfers.data])
  const other = useMemo(
    () => (otherQ.data ?? []).filter((p) => OTHER.includes(p.status)).sort((a, b) => b.id - a.id),
    [otherQ.data],
  )

  const onDispatch = async (p: Proposal) => {
    setDispatchingId(p.id)
    try {
      await dispatch.mutateAsync(p.id)
      setJustMoved(p.id)
      toast.success(t('wf.transfers.dispatched'), `${p.from_facility.name} → ${p.to_facility.name}`)
    } catch (e) {
      toast.error(e)
    } finally {
      setDispatchingId(null)
    }
  }

  const onCancelConfirm = async (reason?: string) => {
    if (!cancelling) return
    try {
      await cancel.mutateAsync({ id: cancelling.id, reason: reason ?? '' })
      toast.success(t('wf.transfers.cancelled'), `${cancelling.from_facility.name} → ${cancelling.to_facility.name}`)
    } catch (e) {
      toast.error(e)
      throw e
    }
  }

  const pendingCount = pending.data?.length ?? 0
  const total = transfers.data?.length ?? 0

  return (
    <>
      <PageHeader
        title={t('nav.transfers')}
        icon={Truck}
        description={t('wf.transfers.description')}
        actions={
          pending.data && pendingCount > 0 ? (
            <Link
              to="/redistribution"
              className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-line-strong bg-surface px-3 text-sm font-medium hover:bg-surface-2"
            >
              <Badge tone="brand" className="tabular-nums">
                {pendingCount}
              </Badge>
              {t('wf.transfers.awaiting', { count: pendingCount })}
              <ArrowRight className="size-4" aria-hidden />
            </Link>
          ) : undefined
        }
      />

      <Tabs
        tabs={[
          { value: 'board', label: t('wf.trip.tabBoard'), count: transfers.data ? total : undefined },
          { value: 'plan', label: t('wf.trip.tabPlan') },
        ]}
        value={view}
        onValueChange={setView}
        ariaLabel={t('wf.trip.tabsAria')}
        idPrefix="transfers-view"
        className="mb-4"
      />

      {view === 'plan' ? (
        <TabPanel value="plan" idPrefix="transfers-view">
          <TripPlan />
        </TabPanel>
      ) : (
        <TabPanel value="board" idPrefix="transfers-view">
          {transfers.error ? (
            <div className="rounded-xl border border-line bg-surface">
              <ErrorState error={transfers.error} onRetry={() => transfers.refetch()} />
            </div>
          ) : transfers.isLoading ? (
            <div className="grid gap-4 lg:grid-cols-3" aria-busy="true">
              <span className="sr-only">{t('common.loading')}</span>
              {COLUMNS.map((c) => (
                <div key={c.key} className="space-y-2 rounded-xl border border-line bg-surface-2/40 p-3">
                  <Skeleton className="h-5 w-40" />
                  <Skeleton className="h-32 w-full rounded-lg" />
                  <Skeleton className="h-32 w-full rounded-lg" />
                </div>
              ))}
            </div>
          ) : total === 0 ? (
            <div className="rounded-xl border border-line bg-surface" data-tour="transfers-board">
              <EmptyState
                icon={Truck}
                title={t('wf.transfers.emptyBoard')}
                description={t('wf.transfers.emptyBoardHint')}
                action={
                  <Link to="/redistribution" className="text-sm font-semibold text-brand-ink hover:underline">
                    {t('wf.transfers.openStudio')}
                  </Link>
                }
              />
            </div>
          ) : (
            <>
              <div className="grid gap-4 lg:grid-cols-3" data-tour="transfers-board">
                {grouped.columns.map((c) => {
                  const Icon = c.icon
                  const headingId = `col-${c.key}`
                  return (
                    <section
                      key={c.key}
                      aria-labelledby={headingId}
                      className="flex min-w-0 flex-col rounded-xl border border-line bg-surface-2/40"
                    >
                      <h2
                        id={headingId}
                        className="flex items-center gap-2 border-b border-line px-3 py-2.5 text-sm font-semibold"
                      >
                        <Icon className="size-4 text-brand" aria-hidden />
                        {t(c.titleKey)}
                        <Badge tone="neutral" className="ml-auto min-w-6 justify-center tabular-nums">
                          {c.items.length}
                        </Badge>
                      </h2>
                      <div
                        className={cn('flex flex-col gap-2 p-2.5', 'lg:max-h-[calc(100vh-16rem)] lg:overflow-y-auto')}
                      >
                        {c.items.length === 0 ? (
                          <p className="rounded-lg border-2 border-dashed border-line p-6 text-center text-sm text-muted">
                            {t(c.emptyKey)}
                          </p>
                        ) : (
                          c.items.map((p) => (
                            <TransferCard
                              key={p.id}
                              transfer={p}
                              onDispatch={onDispatch}
                              onReceive={setReceiving}
                              onCancel={setCancelling}
                              dispatching={dispatchingId === p.id}
                              arrived={justMoved === p.id}
                            />
                          ))
                        )}
                      </div>
                    </section>
                  )
                })}
              </div>

              <details
                className="group mt-4 rounded-xl border border-line bg-surface"
                onToggle={(e) => setOtherOpen((e.currentTarget as HTMLDetailsElement).open)}
              >
                <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 px-4 py-2 text-sm font-semibold">
                  <ArrowRight className="size-4 transition-transform duration-200 group-open:rotate-90" aria-hidden />
                  {t('wf.transfers.other')}
                  {otherQ.data && (
                    <Badge tone="neutral" className="tabular-nums">
                      {other.length}
                    </Badge>
                  )}
                </summary>
                <div className="border-t border-line p-3">
                  {otherQ.error ? (
                    <ErrorState compact error={otherQ.error} onRetry={() => otherQ.refetch()} />
                  ) : !otherQ.data ? (
                    <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3" aria-busy="true">
                      <Skeleton className="h-28 w-full rounded-lg" />
                      <Skeleton className="h-28 w-full rounded-lg" />
                    </div>
                  ) : other.length === 0 ? (
                    <p className="py-4 text-center text-sm text-subtle">{t('wf.transfers.empty')}</p>
                  ) : (
                    <>
                      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                        {other.slice(0, OTHER_LIMIT).map((p) => (
                          <TransferCard key={p.id} transfer={p} />
                        ))}
                      </div>
                      {other.length > OTHER_LIMIT && (
                        <p className="mt-2 text-xs text-muted">
                          {t('wf.transfers.showing', { shown: OTHER_LIMIT, total: formatNumber(other.length) })}
                        </p>
                      )}
                    </>
                  )}
                </div>
              </details>
            </>
          )}
        </TabPanel>
      )}

      <ReceiveDialog transfer={receiving} onClose={() => setReceiving(null)} onReceived={(p) => setJustMoved(p.id)} />
      <ConfirmDialog
        open={cancelling !== null}
        onClose={() => setCancelling(null)}
        title={t('wf.transfers.cancelTitle')}
        description={cancelling ? t('wf.transfers.cancelDesc', { from: cancelling.from_facility.name }) : undefined}
        confirmLabel={t('wf.transfers.cancel')}
        tone="danger"
        requireReason
        reasonPlaceholder={t('wf.transfers.cancelPlaceholder')}
        onConfirm={onCancelConfirm}
      />
    </>
  )
}
