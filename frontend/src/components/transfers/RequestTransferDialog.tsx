// RequestTransferDialog: POST /proposals (source USER) from the Availability finder.
// Props: request ({medicine, from (FacilityRef), to (FacilityRef), maxQty} | null), onClose.
// On success: toast with an "Open in Studio" action (-> /redistribution?proposal=id).
import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { Send } from 'lucide-react'
import { useCreateProposal } from '@/api/hooks'
import type { FacilityRef, MedicineRef } from '@/api/types'
import { MedicineName } from '@/components/EntityName'
import { parseQty } from '@/components/studio/shared'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Label } from '@/components/ui/input'
import { toast } from '@/components/ui/toast'
import { formatNumber } from '@/lib/format'
import '@/components/studio/i18n'

export type TransferRequest = { medicine: MedicineRef; from: FacilityRef; to: FacilityRef; maxQty: number }

export function RequestTransferDialog({ request, onClose }: { request: TransferRequest | null; onClose: () => void }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const inputId = useId()
  const hintId = useId()
  const create = useCreateProposal()
  const [text, setText] = useState('')
  useEffect(() => {
    if (request) setText(String(request.maxQty))
  }, [request])
  if (!request) return null
  const qty = parseQty(text)
  const valid = qty !== null && qty > 0 && qty <= request.maxQty

  const submit = async () => {
    if (!valid || qty === null) return
    try {
      const p = await create.mutateAsync({
        medicine_id: request.medicine.id,
        from_facility_id: request.from.id,
        to_facility_id: request.to.id,
        qty,
      })
      toast({
        title: t('wf.availability.created'),
        description: p.all_passed
          ? t('wf.availability.createdHint', { id: p.id })
          : t('wf.availability.createdFailedChecks', { id: p.id }),
        tone: p.all_passed ? 'success' : 'info',
        action: {
          label: t('wf.availability.open'),
          onClick: () => navigate(`/redistribution?proposal=${p.id}&status=all`),
        },
      })
      onClose()
    } catch (e) {
      toast.error(e)
    }
  }

  return (
    <Dialog
      open
      onClose={create.isPending ? () => {} : onClose}
      title={t('wf.availability.requestTitle')}
      description={t('wf.availability.requestDesc', { from: request.from.name, to: request.to.name })}
      size="sm"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={create.isPending}>
            {t('common.cancel')}
          </Button>
          <Button onClick={submit} loading={create.isPending} disabled={!valid}>
            <Send className="size-4" aria-hidden />
            {t('actions.requestTransfer')}
          </Button>
        </>
      }
    >
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <MedicineName medicine={request.medicine} showMeta className="text-sm font-semibold" />
        <div>
          <Label htmlFor={inputId}>{t('wf.availability.qty', { unit: request.medicine.unit })}</Label>
          <Input
            id={inputId}
            data-autofocus
            type="number"
            inputMode="numeric"
            min={1}
            max={request.maxQty}
            step={1}
            value={text}
            invalid={!valid}
            aria-describedby={hintId}
            onChange={(e) => setText(e.target.value)}
            className="w-40 tabular-nums"
          />
          <p id={hintId} className={valid ? 'mt-1 text-xs text-muted' : 'mt-1 text-xs text-critical-fg'}>
            {t('wf.availability.qtyMax', { max: formatNumber(request.maxQty) })}
          </p>
        </div>
      </form>
    </Dialog>
  )
}
