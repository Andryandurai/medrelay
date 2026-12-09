// RelayTrack (UI-POLISH C2): who acts next in a transfer's relay. Four nodes, Proposed -> Approved -> Dispatched ->
// Received (labels reuse wf.status.*): done = filled teal with a tick, current = ringed with a static dot
// (aria-current="step"), to-do = outlined; 2px connectors (dashed while to-do). Meta under each node comes from the
// API (approver and dates, 'Waiting for B', 'ETA ...').
// Props: proposal (Proposal), compact? (dots plus the status label; used at the top of every TransferCard),
// fillDelayMs? (wait before a newly completed step fills in, e.g. while the approval overlay covers the track).
// Not compact, for APPROVED / DISPATCHED / IN_TRANSIT: a next-step strip ('Next: Facility B dispatches the stock.')
// with one action: 'Dispatch now' / 'Confirm receipt' when allowed_actions permits it, otherwise 'Continue as
// <demo person>' for the facility that acts next (switches the demo account, opens Transfers, toasts).
// Renders nothing for PROPOSED / REJECTED / CANCELLED / EXPIRED_PROPOSAL / SUPERSEDED (it still remembers the status).
// Motion: a step that completed since this proposal was last shown (module memory, survives route changes) fills
// its connector 0 -> 100% over 400ms; reduced motion shows the final state at once. Nothing loops.
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, Check, PackageCheck, Truck, UserRound } from 'lucide-react'
import { useDemoAccounts, useDispatchTransfer } from '@/api/hooks'
import type { FacilityRef, Proposal, ProposalStatus } from '@/api/types'
import { Button } from '@/components/ui/button'
import { toast } from '@/components/ui/toast'
import { formatDate } from '@/lib/format'
import { cn, prefersReducedMotion } from '@/lib/utils'
import { useAuth } from '@/stores/auth'
import { ReceiveDialog } from './ReceiveDialog'
import '@/components/studio/i18n'

const STEPS: ProposalStatus[] = ['PROPOSED', 'APPROVED', 'DISPATCHED', 'RECEIVED']

/** Number of completed nodes for a lifecycle status (0 = not on the track). */
export function relayDone(status: ProposalStatus | string): number {
  switch (status) {
    case 'PROPOSED':
      return 1
    case 'APPROVED':
      return 2
    case 'DISPATCHED':
    case 'IN_TRANSIT':
      return 3
    case 'RECEIVED':
    case 'CLOSED':
      return 4
    default:
      return 0
  }
}

/** Last status shown per proposal id (this tab; survives route changes) so only real progress animates. */
const seen = new Map<number, string>()

/** 'Facility B' for labelled facilities, else the facility name. */
export function useFacilityShort() {
  const { t } = useTranslation()
  return (f: FacilityRef) => (f.label ? t('wf.relay.facility', { label: f.label }) : f.name)
}

export function RelayTrack({
  proposal: p,
  compact,
  fillDelayMs = 0,
  className,
}: {
  proposal: Proposal
  compact?: boolean
  fillDelayMs?: number
  className?: string
}) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const cur = relayDone(p.status)
  // Start from the previously seen state when the proposal moved on since then; then fill to the current one.
  const [shown, setShown] = useState(() => {
    const prev = seen.get(p.id)
    const prevDone = prev === undefined ? 0 : relayDone(prev)
    return prevDone > 0 && prevDone < cur && !prefersReducedMotion() ? prevDone : cur
  })
  const delayRef = useRef(fillDelayMs)
  useEffect(() => {
    delayRef.current = fillDelayMs
  })
  useEffect(() => {
    seen.set(p.id, p.status)
  }, [p.id, p.status])
  useEffect(() => {
    if (shown === cur) return
    if (prefersReducedMotion() || shown > cur) {
      setShown(cur)
      return
    }
    // Paint the old state first, then let the connector fill (CSS transition).
    const id = setTimeout(() => setShown(cur), delayRef.current + 60)
    return () => clearTimeout(id)
  }, [cur, shown])

  if (cur === 0 || (!compact && p.status === 'PROPOSED')) return null

  const reduced = prefersReducedMotion()
  const stateOf = (i: number): 'done' | 'current' | 'todo' => (i < shown ? 'done' : i === shown ? 'current' : 'todo')
  const label = (s: ProposalStatus) => t(`wf.status.${s}`)

  const meta = (s: ProposalStatus): string | null => {
    if (s === 'PROPOSED') return p.created_sim_date ? formatDate(p.created_sim_date, lang) : null
    if (s === 'APPROVED')
      return (
        [p.approved_by_name, p.approved_sim_date ? formatDate(p.approved_sim_date, lang) : null].filter(Boolean).join(' · ') ||
        null
      )
    if (s === 'DISPATCHED')
      return p.dispatched_sim_date
        ? formatDate(p.dispatched_sim_date, lang)
        : t('wf.relay.waitingFor', { from: p.from_facility.label ?? p.from_facility.name })
    if (s === 'RECEIVED')
      return p.received_sim_date
        ? formatDate(p.received_sim_date, lang)
        : p.eta_sim_date
          ? t('wf.relay.eta', { date: formatDate(p.eta_sim_date, lang) })
          : null
    return null
  }

  const fill = (done: boolean) => ({
    backgroundImage: 'linear-gradient(var(--mr-brand), var(--mr-brand))',
    backgroundRepeat: 'no-repeat',
    backgroundSize: done ? '100% 100%' : '0% 100%',
    transition: reduced ? 'none' : 'background-size 400ms var(--mr-ease)',
  })

  if (compact)
    return (
      <div className={cn('flex min-w-0 items-center gap-2', className)}>
        <ol aria-label={t('wf.relay.aria')} className="flex items-center">
          {STEPS.map((s, i) => {
            const st = stateOf(i)
            return (
              <li key={s} className="flex items-center" aria-current={st === 'current' ? 'step' : undefined}>
                {i > 0 && (
                  <span aria-hidden className="relative h-0.5 w-3">
                    {i >= shown && <span className="absolute inset-0 border-t-2 border-dashed border-line-strong" />}
                    <span className="absolute inset-0 rounded-full" style={fill(i < shown)} />
                  </span>
                )}
                <span
                  aria-hidden
                  className={cn(
                    'flex size-4 shrink-0 items-center justify-center rounded-full transition-colors duration-150',
                    st === 'done' && 'bg-brand text-brand-fg',
                    st === 'current' && 'bg-surface ring-2 ring-brand ring-inset',
                    st === 'todo' && 'border border-line-strong bg-surface',
                  )}
                >
                  {st === 'done' ? (
                    <Check className="size-2.5" strokeWidth={3.5} />
                  ) : st === 'current' ? (
                    <span className="size-1.5 rounded-full bg-brand" />
                  ) : null}
                </span>
                <span className="sr-only">
                  {label(s)} ({t(`wf.relay.${st}`)})
                </span>
              </li>
            )
          })}
        </ol>
        <span className="truncate text-xs font-semibold">{label(p.status)}</span>
      </div>
    )

  return (
    <div className={cn('space-y-2', className)}>
      <ol aria-label={t('wf.relay.aria')} className="grid grid-cols-4">
        {STEPS.map((s, i) => {
          const st = stateOf(i)
          const m = meta(s)
          return (
            <li
              key={s}
              className="relative flex min-w-0 flex-col items-center px-0.5 text-center"
              aria-current={st === 'current' ? 'step' : undefined}
            >
              {i < STEPS.length - 1 && (
                <span aria-hidden className="absolute top-3.25 left-[calc(50%+1.125rem)] h-0.5 w-[calc(100%-2.25rem)]">
                  {i + 1 >= shown && <span className="absolute inset-0 border-t-2 border-dashed border-line-strong" />}
                  <span className="absolute inset-0 rounded-full" style={fill(i + 1 < shown)} />
                </span>
              )}
              <span
                aria-hidden
                className={cn(
                  'relative flex size-7 shrink-0 items-center justify-center rounded-full transition-colors duration-150',
                  st === 'done' && 'bg-brand text-brand-fg',
                  st === 'current' && 'bg-surface ring-2 ring-brand',
                  st === 'todo' && 'border border-line-strong bg-surface',
                )}
              >
                {st === 'done' ? (
                  <Check className="size-4" strokeWidth={3} />
                ) : st === 'current' ? (
                  <span className="size-2 rounded-full bg-brand" />
                ) : null}
              </span>
              <span className={cn('mt-1.5 text-xs font-semibold', st === 'todo' && 'text-muted')}>
                {label(s)}
                <span className="sr-only"> ({t(`wf.relay.${st}`)})</span>
              </span>
              {m && <span className="mt-0.5 text-xs break-words text-muted">{m}</span>}
            </li>
          )
        })}
      </ol>
      <NextStep proposal={p} />
    </div>
  )
}

/** The 'Next: ...' strip with one action (not compact; APPROVED / DISPATCHED / IN_TRANSIT only). */
function NextStep({ proposal: p }: { proposal: Proposal }) {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const short = useFacilityShort()
  const dispatch = useDispatchTransfer()
  const [receiving, setReceiving] = useState<Proposal | null>(null)
  const [switching, setSwitching] = useState(false)
  const waitingDispatch = p.status === 'APPROVED'
  const waitingReceive = p.status === 'DISPATCHED' || p.status === 'IN_TRANSIT'
  const canDispatch = waitingDispatch && p.allowed_actions.includes('dispatch')
  const canReceive = waitingReceive && p.allowed_actions.includes('receive')
  const actor = waitingDispatch ? p.from_facility : p.to_facility
  const accounts = useDemoAccounts({ enabled: (waitingDispatch || waitingReceive) && !canDispatch && !canReceive })
  const me = useAuth((st) => st.user?.email)
  // The demo person at the facility that acts next (never the current user).
  const handoff = (accounts.data ?? []).find(
    (a) => a.available !== false && a.facility_name === actor.name && a.email !== me,
  )
  if (!waitingDispatch && !waitingReceive) return null

  const text = waitingDispatch
    ? t('wf.relay.nextDispatch', { from: short(p.from_facility) })
    : p.eta_sim_date
      ? t('wf.relay.nextReceive', { to: short(p.to_facility), eta: formatDate(p.eta_sim_date, i18n.language) })
      : t('wf.relay.nextReceiveNoEta', { to: short(p.to_facility) })

  const doDispatch = async () => {
    try {
      await dispatch.mutateAsync(p.id)
      toast.success(t('wf.transfers.dispatched'), `${p.from_facility.name} → ${p.to_facility.name}`)
    } catch (e) {
      toast.error(e)
    }
  }

  const continueAs = async () => {
    if (!handoff) return
    setSwitching(true)
    try {
      const u = await useAuth.getState().switchDemoAccount(handoff.email)
      navigate('/transfers')
      toast.success(t('topbar.nowViewing', { name: u.name }), handoff.description)
    } catch (e) {
      toast.error(e)
      setSwitching(false)
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg bg-surface-2 px-3 py-2">
      <p className="flex min-w-0 flex-1 items-start gap-2 text-sm">
        <ArrowRight className="mt-0.5 size-4 shrink-0 text-brand" aria-hidden />
        <span>{text}</span>
      </p>
      {canDispatch ? (
        <Button size="sm" onClick={doDispatch} loading={dispatch.isPending}>
          <Truck className="size-4" aria-hidden />
          {t('wf.relay.dispatchNow')}
        </Button>
      ) : canReceive ? (
        <Button size="sm" onClick={() => setReceiving(p)}>
          <PackageCheck className="size-4" aria-hidden />
          {t('wf.relay.confirmReceipt')}
        </Button>
      ) : handoff ? (
        <Button size="sm" variant="outline" onClick={continueAs} loading={switching}>
          <UserRound className="size-4" aria-hidden />
          {t('wf.relay.continueAs', { name: handoff.name })}
        </Button>
      ) : null}
      {canReceive && <ReceiveDialog transfer={receiving} onClose={() => setReceiving(null)} />}
    </div>
  )
}
