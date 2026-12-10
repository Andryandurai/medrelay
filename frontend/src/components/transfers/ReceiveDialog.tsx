// ReceiveDialog: confirm receipt of a transfer with the received quantity prefilled (the dispatched qty).
// A different quantity is allowed (the backend flags a mismatch). Props: transfer (Proposal | null), onClose,
// onReceived?(updated) (after a successful receipt, e.g. so the board can mark the card as just arrived).
import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PackageCheck, TriangleAlert } from 'lucide-react'
import { useReceiveTransfer } from '@/api/hooks'
import type { Proposal } from '@/api/types'
import { RouteLine, parseQty } from '@/components/studio/shared'
import { MedicineName } from '@/components/EntityName'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Label } from '@/components/ui/input'
import { toast } from '@/components/ui/toast'
import { formatNumber, formatQty, unitLabel } from '@/lib/format'
import '@/components/studio/i18n'

export function ReceiveDialog({
  transfer,
  onClose,
  onReceived,
}: {
  transfer: Proposal | null
  onClose: () => void
  onReceived?: (p: Proposal) => void
}) {
  const { t } = useTranslation()
  const inputId = useId()
  const errId = useId()
  const receive = useReceiveTransfer()
  const [text, setText] = useState('')
  useEffect(() => {
    if (transfer) setText(String(transfer.qty))
  }, [transfer])
  if (!transfer) return null
  const qty = parseQty(text)
  const valid = qty !== null && qty <= transfer.qty
  const mismatch = valid && qty !== transfer.qty

  const submit = async () => {
    if (!valid || qty === null) return
    try {
      const out = await receive.mutateAsync({ id: transfer.id, received_qty: qty })
      toast.success(
        t('wf.transfers.received'),
        `${transfer.medicine.display_name || transfer.medicine.name}: ${formatQty(qty, transfer.medicine.unit)}`,
      )
      onReceived?.(out)
      onClose()
    } catch (e) {
      toast.error(e)
    }
  }

  return (
    <Dialog
      open={!!transfer}
      onClose={receive.isPending ? () => {} : onClose}
      title={t('wf.transfers.receiveTitle')}
      description={t('wf.transfers.receiveDesc')}
      size="sm"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={receive.isPending}>
            {t('common.cancel')}
          </Button>
          <Button onClick={submit} loading={receive.isPending} disabled={!valid}>
            <PackageCheck className="size-4" aria-hidden />
            {t('actions.receive')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="space-y-1 text-sm">
          <MedicineName medicine={transfer.medicine} className="font-semibold" />
          <div className="text-xs text-muted">
            <RouteLine from={transfer.from_facility} to={transfer.to_facility} />
          </div>
          <p className="text-xs text-muted">
            {t('wf.transfers.sent', { qty: formatQty(transfer.qty, transfer.medicine.unit) })}
          </p>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            void submit()
          }}
        >
          <Label htmlFor={inputId}>
            {t('wf.transfers.receivedQtyLabel', { unit: unitLabel(transfer.medicine.unit, 2) })}
          </Label>
          <Input
            id={inputId}
            data-autofocus
            type="number"
            inputMode="numeric"
            min={0}
            max={transfer.qty}
            step={1}
            value={text}
            invalid={!valid}
            aria-describedby={errId}
            onChange={(e) => setText(e.target.value)}
            className="w-40 tabular-nums"
          />
          <p id={errId} className="mt-1 min-h-4 text-xs" aria-live="polite">
            {!valid ? (
              <span className="text-critical-fg">
                {t('wf.transfers.invalidQty', { max: formatNumber(transfer.qty) })}
              </span>
            ) : mismatch ? (
              <span className="inline-flex items-center gap-1 text-medium-fg">
                <TriangleAlert className="size-3.5" aria-hidden />
                {t('wf.transfers.mismatchWarn')}
              </span>
            ) : null}
          </p>
        </form>
      </div>
    </Dialog>
  )
}
