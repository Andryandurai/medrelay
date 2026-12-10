// ProposalActions: right pane of the Redistribution Studio. Constraint checklist with an editable quantity
// (live re-check via GET /proposals/{id}/check?qty= debounced; Save via PATCH), Approve (success animation +
// toast + transfer note download), Reject (ConfirmDialog with a required reason) and Download transfer note.
// Buttons follow proposal.allowed_actions (for the CURRENT user); requires_admin shows the DDO hint.
// The checklist leads with a verdict banner and cascades in per proposal; Approve / Reject /
// transfer note sit in a sticky action bar (Approve stays in view at 1366x900); approving draws a brand check
// (circle 380ms, tick 240ms at 300ms) with '16 capsules · B → A' and 'Next: B dispatches.' for 2400ms; after
// approval the RelayTrack shows who acts next. Reduced motion: the same final frame, nothing moves.
// Props: proposal (Proposal), className.
import { useEffect, useId, useRef, useState, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { CircleCheck, Download, Lock, ShieldAlert, Truck, X } from 'lucide-react'
import {
  downloadTransferNote,
  useApproveProposal,
  useEditProposal,
  useProposalCheck,
  useRejectProposal,
} from '@/api/hooks'
import type { CheckOut, Proposal } from '@/api/types'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { ConstraintChecklist } from '@/components/ConstraintChecklist'
import { Button } from '@/components/ui/button'
import { Input, Label } from '@/components/ui/input'
import { toast } from '@/components/ui/toast'
import { RelayTrack } from '@/components/transfers/RelayTrack'
import { formatQty, unitLabel } from '@/lib/format'
import { cn } from '@/lib/utils'
import { errorMessage } from '@/api/client'
import { parseQty, StatusBadge, useDebouncedValue } from './shared'

/** Brand check drawn in (circle, then tick); static under reduced motion (.mr-draw final frame). */
function ApprovedMark() {
  return (
    <svg width="64" height="64" viewBox="0 0 64 64" aria-hidden className="shrink-0">
      <circle
        cx="32"
        cy="32"
        r="28"
        fill="none"
        stroke="var(--mr-brand)"
        strokeWidth="3"
        pathLength={1}
        className="mr-draw"
        style={{ '--mr-draw-dur': '380ms' } as CSSProperties}
      />
      <path
        d="M20 33 l8 8 l16 -18"
        fill="none"
        stroke="var(--mr-brand)"
        strokeWidth="3.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        pathLength={1}
        className="mr-draw"
        style={{ '--mr-draw-dur': '240ms', '--mr-draw-delay': '300ms' } as CSSProperties}
      />
    </svg>
  )
}

export function ProposalActions({ proposal: p, className }: { proposal: Proposal; className?: string }) {
  const { t } = useTranslation()
  const qtyId = useId()
  const hintId = useId()
  const [qtyText, setQtyText] = useState(String(p.qty))
  const [rejectOpen, setRejectOpen] = useState(false)
  // The approved proposal (API response) while the success overlay is shown.
  const [success, setSuccess] = useState<Proposal | null>(null)
  const shownSuccess = useRef(false)
  const [downloading, setDownloading] = useState(false)
  const edit = useEditProposal()
  const approve = useApproveProposal()
  const reject = useRejectProposal()

  const showSuccess = (res: Proposal) => {
    if (shownSuccess.current) return
    shownSuccess.current = true
    setSuccess(res)
  }

  // Reset the editor when another proposal is selected or the saved quantity changes.
  useEffect(() => setQtyText(String(p.qty)), [p.id, p.qty])
  useEffect(() => {
    if (!success) return
    const id = setTimeout(() => setSuccess(null), 2400)
    return () => clearTimeout(id)
  }, [success])
  // The approve mutation writes the APPROVED proposal into the cache before its follow-up refetches finish: show
  // the check at that moment, together with the map arc turning teal (the toast and PDF still follow the response).
  const prevStatus = useRef(p.status)
  useEffect(() => {
    if (prevStatus.current === 'PROPOSED' && p.status === 'APPROVED' && approve.isPending) showSuccess(p)
    prevStatus.current = p.status
  }, [p, approve.isPending])

  const can = (a: Proposal['allowed_actions'][number]) => p.allowed_actions.includes(a)
  const canEdit = can('edit') && p.status === 'PROPOSED'
  const canApprove = can('approve')
  const canReject = can('reject')
  const qty = parseQty(qtyText)
  const qtyValid = qty !== null && qty > 0
  const dirty = canEdit && qtyValid && qty !== p.qty
  const debouncedQty = useDebouncedValue(qty, 400)
  const liveQty =
    canEdit && debouncedQty !== null && debouncedQty > 0 && debouncedQty !== p.qty ? debouncedQty : undefined
  const check = useProposalCheck(p.id, liveQty)
  // Last settled live check for THIS proposal (placeholder data may belong to another proposal or quantity).
  const [lastLive, setLastLive] = useState<{ id: number; qty: number; out: CheckOut } | null>(null)
  useEffect(() => {
    if (liveQty !== undefined && check.data && !check.isPlaceholderData)
      setLastLive({ id: p.id, qty: liveQty, out: check.data })
  }, [check.data, check.isPlaceholderData, liveQty, p.id])
  const live = dirty && lastLive && lastLive.id === p.id ? lastLive : undefined
  const checks = live ? live.out.checks : p.constraint_checks
  const checkError = dirty && debouncedQty === qty && check.isError && !check.isFetching ? check.error : null
  const checking = dirty && !checkError && (debouncedQty !== qty || check.isFetching || live?.qty !== qty)
  const allPassed = dirty ? !!live && live.qty === qty && live.out.all_passed : p.all_passed
  const busy = edit.isPending || approve.isPending || reject.isPending

  const save = async () => {
    if (!dirty || qty === null) return
    try {
      await edit.mutateAsync({ id: p.id, qty })
      toast.success(t('wf.studio.saved'))
    } catch (e) {
      toast.error(e)
    }
  }

  const doApprove = async () => {
    try {
      if (dirty && qty !== null) await edit.mutateAsync({ id: p.id, qty })
      const res = await approve.mutateAsync(p.id)
      showSuccess(res)
      toast.success(
        t('wf.studio.approved'),
        t('wf.studio.approvedHint', { from: res.from_facility.name, to: res.to_facility.name }),
      )
      downloadTransferNote(res.id).catch((e) => toast.error(e))
    } catch (e) {
      toast.error(e)
    }
  }

  const doReject = async (reason?: string) => {
    try {
      await reject.mutateAsync({ id: p.id, reason: reason ?? '' })
      toast.success(t('wf.studio.rejected'))
    } catch (e) {
      toast.error(e)
      throw e
    }
  }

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

  const noActions = p.status === 'PROPOSED' && !canApprove && !canReject && !canEdit

  return (
    <div className={cn('relative space-y-4', className)}>
      {success && (
        <div
          role="status"
          className="pointer-events-none absolute -inset-4 z-20 flex animate-fade-in flex-col items-center justify-center rounded-b-xl bg-surface/95 px-4 text-center"
        >
          {/* Sticky, so the message stays in view when the card is taller than the viewport (narrow layouts). */}
          <div className="sticky top-28 bottom-28 flex flex-col items-center gap-2">
            <ApprovedMark />
            <div className="animate-fade-in space-y-0.5" style={{ animationDelay: '420ms' }}>
              <p className="text-base font-semibold text-brand-ink">{t('wf.studio.successTitle')}</p>
              <p className="text-sm text-muted tabular-nums">
                {t('wf.studio.approvedLine', {
                  qty: formatQty(success.qty, success.medicine.unit),
                  from: success.from_facility.label ?? success.from_facility.name,
                  to: success.to_facility.label ?? success.to_facility.name,
                })}
              </p>
              <p className="text-sm">
                {t('wf.studio.nextDispatch', { from: success.from_facility.label ?? success.from_facility.name })}
              </p>
            </div>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
        <StatusBadge status={p.status} />
        <span>
          {p.source === 'USER'
            ? p.created_by_name
              ? t('wf.studio.requestedBy', { name: p.created_by_name })
              : t('wf.studio.userSource')
            : t('wf.studio.engine', { solver: p.solver ?? 'ENGINE' })}
        </span>
        {p.source !== 'USER' && p.created_by_name && <span>· {t('wf.studio.by', { name: p.created_by_name })}</span>}
      </div>
      {/* Who acts next (renders nothing while PROPOSED or after a rejection). */}
      <RelayTrack proposal={p} fillDelayMs={approve.isPending || success ? 2300 : 0} />
      {p.reason && (
        <p className="rounded-lg bg-surface-2/60 px-3 py-2 text-sm">
          {t('wf.studio.reasonLabel', { reason: p.reason })}
        </p>
      )}

      <div>
        <Label htmlFor={qtyId}>
          {t('wf.studio.quantity')} <span className="font-normal text-muted">({unitLabel(p.medicine.unit, 2)})</span>
        </Label>
        <div className="flex flex-wrap items-start gap-2">
          <Input
            id={qtyId}
            type="number"
            inputMode="numeric"
            min={1}
            step={1}
            value={qtyText}
            disabled={!canEdit || busy}
            invalid={canEdit && !qtyValid}
            aria-describedby={hintId}
            onChange={(e) => setQtyText(e.target.value)}
            className="w-36 tabular-nums"
          />
          {canEdit && (
            <Button
              variant="outline"
              onClick={save}
              disabled={!dirty || checking || !allPassed}
              loading={edit.isPending && !approve.isPending}
            >
              {t('wf.studio.saveQty')}
            </Button>
          )}
        </div>
        <p id={hintId} className="mt-1 text-xs text-muted" aria-live="polite">
          {canEdit ? (
            checkError ? (
              <span className="text-critical-fg">{errorMessage(checkError)}</span>
            ) : checking ? (
              t('wf.studio.checking')
            ) : dirty && !allPassed ? (
              t('wf.studio.fixChecks')
            ) : (
              t('wf.studio.qtyHint')
            )
          ) : (
            t('wf.studio.packs', { count: p.packs })
          )}
        </p>
      </div>

      <ConstraintChecklist
        checks={checks}
        loading={checking && !live}
        title={live ? t('wf.studio.liveCheck', { qty: formatQty(live.qty, p.medicine.unit) }) : ''}
        verdict
        checking={checking}
        cascadeKey={String(p.id)}
        showSummary={false}
        className={cn('transition-opacity duration-200', checking && 'opacity-80')}
      />

      {p.status === 'PROPOSED' && p.requires_admin && !canApprove && (
        <p className="flex items-start gap-2 rounded-lg border border-line-strong px-3 py-2 text-sm">
          <ShieldAlert className="mt-0.5 size-4 shrink-0 text-brand" aria-hidden />
          {t('wf.studio.needsAdmin')}
        </p>
      )}
      {noActions && !p.requires_admin && (
        <p className="flex items-start gap-2 text-sm text-muted">
          <Lock className="mt-0.5 size-4 shrink-0" aria-hidden />
          {t('wf.studio.readOnly')}
        </p>
      )}

      {/* Sticky action bar: stays at the bottom of the viewport while the checks card scrolls (body padding is p-4). */}
      <div
        role="group"
        aria-label={t('wf.studio.actionsLabel')}
        data-tour={canApprove ? undefined : 'approve'}
        className="sticky bottom-0 z-10 -mx-4 mt-4 -mb-4 flex flex-wrap items-center gap-2 rounded-b-xl border-t border-line bg-surface/95 px-4 py-3 backdrop-blur-sm"
      >
        {canApprove && (
          <Button
            size="lg"
            data-tour="approve"
            className="min-w-44 flex-1 sm:flex-none"
            onClick={doApprove}
            loading={approve.isPending}
            disabled={busy || checking || !allPassed || (canEdit && !qtyValid)}
          >
            <CircleCheck className="size-5" aria-hidden />
            {dirty ? t('wf.studio.saveApprove') : t('actions.approve')}
          </Button>
        )}
        {canReject && (
          <Button variant="outline" onClick={() => setRejectOpen(true)} disabled={busy}>
            <X className="size-4" aria-hidden />
            {t('actions.reject')}
          </Button>
        )}
        {p.status !== 'REJECTED' && (
          <Button variant="ghost" onClick={download} loading={downloading}>
            <Download className="size-4" aria-hidden />
            {t('actions.downloadNote')}
          </Button>
        )}
        {p.status !== 'PROPOSED' && p.status !== 'REJECTED' && (
          <Link
            to="/transfers"
            className="inline-flex min-h-11 items-center gap-1.5 rounded-lg px-2 text-sm font-medium text-brand-ink hover:underline"
          >
            <Truck className="size-4" aria-hidden />
            {t('wf.studio.openTransfers')}
          </Link>
        )}
      </div>

      <ConfirmDialog
        open={rejectOpen}
        onClose={() => setRejectOpen(false)}
        title={t('wf.studio.rejectTitle')}
        description={t('wf.studio.rejectDesc')}
        confirmLabel={t('actions.reject')}
        tone="danger"
        requireReason
        reasonPlaceholder={t('wf.studio.rejectPlaceholder')}
        onConfirm={doReject}
      />
    </div>
  )
}
