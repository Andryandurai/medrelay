// ProposalActions: right pane of the Redistribution Studio. Constraint checklist with an editable quantity
// (live re-check via GET /proposals/{id}/check?qty= debounced; Save via PATCH), Approve (success animation +
// toast + transfer note download), Reject (ConfirmDialog with a required reason) and Download transfer note.
// Buttons follow proposal.allowed_actions (for the CURRENT user); requires_admin shows the DDO hint.
// Props: proposal (Proposal), className.
import { useEffect, useId, useState } from 'react'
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
import { formatDate, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'
import { errorMessage } from '@/api/client'
import { parseQty, StatusBadge, useDebouncedValue } from './shared'

export function ProposalActions({ proposal: p, className }: { proposal: Proposal; className?: string }) {
  const { t, i18n } = useTranslation()
  const qtyId = useId()
  const hintId = useId()
  const [qtyText, setQtyText] = useState(String(p.qty))
  const [rejectOpen, setRejectOpen] = useState(false)
  const [success, setSuccess] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const edit = useEditProposal()
  const approve = useApproveProposal()
  const reject = useRejectProposal()

  // Reset the editor when another proposal is selected or the saved quantity changes.
  useEffect(() => setQtyText(String(p.qty)), [p.id, p.qty])
  useEffect(() => {
    if (!success) return
    const id = setTimeout(() => setSuccess(false), 1800)
    return () => clearTimeout(id)
  }, [success])

  const can = (a: Proposal['allowed_actions'][number]) => p.allowed_actions.includes(a)
  const canEdit = can('edit') && p.status === 'PROPOSED'
  const canApprove = can('approve')
  const canReject = can('reject')
  const qty = parseQty(qtyText)
  const qtyValid = qty !== null && qty > 0
  const dirty = canEdit && qtyValid && qty !== p.qty
  const debouncedQty = useDebouncedValue(qty, 400)
  const liveQty = canEdit && debouncedQty !== null && debouncedQty > 0 && debouncedQty !== p.qty ? debouncedQty : undefined
  const check = useProposalCheck(p.id, liveQty)
  // Last settled live check for THIS proposal (placeholder data may belong to another proposal or quantity).
  const [lastLive, setLastLive] = useState<{ id: number; qty: number; out: CheckOut } | null>(null)
  useEffect(() => {
    if (liveQty !== undefined && check.data && !check.isPlaceholderData) setLastLive({ id: p.id, qty: liveQty, out: check.data })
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
      setSuccess(true)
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
          className="pointer-events-none absolute inset-0 z-10 flex animate-fade-in flex-col items-center justify-center gap-2 rounded-lg bg-surface/90"
        >
          <CircleCheck className="size-16 animate-pop text-low" aria-hidden strokeWidth={2.25} />
          <p className="text-base font-semibold text-low-fg">{t('wf.studio.successTitle')}</p>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
        <StatusBadge status={p.status} />
        <span>
          {p.source === 'USER'
            ? t('wf.studio.userSource')
            : t('wf.studio.engine', { solver: p.solver ?? 'ENGINE' })}
        </span>
        {p.created_by_name && <span>· {t('wf.studio.by', { name: p.created_by_name })}</span>}
        {p.approved_by_name && <span>· {t('wf.studio.approvedBy', { name: p.approved_by_name })}</span>}
        {p.approved_sim_date && <span>· {formatDate(p.approved_sim_date, i18n.language)}</span>}
      </div>
      {p.reason && <p className="rounded-lg bg-surface-2/60 px-3 py-2 text-sm">{t('wf.studio.reasonLabel', { reason: p.reason })}</p>}

      <div>
        <Label htmlFor={qtyId}>
          {t('wf.studio.quantity')} <span className="font-normal text-muted">({p.medicine.unit})</span>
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
            <Button variant="outline" onClick={save} disabled={!dirty || checking || !allPassed} loading={edit.isPending && !approve.isPending}>
              {t('wf.studio.saveQty')}
            </Button>
          )}
        </div>
        <p id={hintId} className="mt-1 text-xs text-muted" aria-live="polite">
          {canEdit
            ? checkError
              ? <span className="text-critical-fg">{errorMessage(checkError)}</span>
              : checking
              ? t('wf.studio.checking')
              : dirty && !allPassed
                ? t('wf.studio.fixChecks')
                : t('wf.studio.qtyHint')
            : t('wf.studio.packs', { count: p.packs })}
        </p>
      </div>

      <ConstraintChecklist
        checks={checks}
        loading={checking && !live}
        title={live ? t('wf.studio.liveCheck', { qty: `${formatNumber(live.qty)} ${p.medicine.unit}` }) : ''}
        className={cn('transition-opacity duration-200', checking && 'opacity-60')}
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

      <div className="flex flex-wrap gap-2">
        {canApprove && (
          <Button onClick={doApprove} loading={approve.isPending} disabled={busy || checking || !allPassed || (canEdit && !qtyValid)}>
            <CircleCheck className="size-4" aria-hidden />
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
