// ActionBadge: the recommended action for an at-risk batch (USE_FIRST / TRANSFER / RETURN / WRITE_OFF / NONE),
// always icon + text. TRANSFER renders as a link to the Redistribution Studio filtered by the medicine
// (/redistribution?medicine=<id>). Props: action, medicine? (MedicineRef, needed for the TRANSFER link), className.
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowLeftRight, CircleMinus, ListOrdered, Trash2, Undo2, type LucideIcon } from 'lucide-react'
import type { ExpiryAction, MedicineRef } from '@/api/types'
import { Badge, type BadgeTone } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

const meta: Record<ExpiryAction, { icon: LucideIcon; tone: BadgeTone }> = {
  NONE: { icon: CircleMinus, tone: 'outline' },
  USE_FIRST: { icon: ListOrdered, tone: 'neutral' },
  TRANSFER: { icon: ArrowLeftRight, tone: 'brand' },
  RETURN: { icon: Undo2, tone: 'medium' },
  WRITE_OFF: { icon: Trash2, tone: 'critical' },
}

export function studioHref(medicineId: number): string {
  return `/redistribution?medicine=${medicineId}`
}

export function ActionBadge({
  action,
  medicine,
  className,
}: {
  action: ExpiryAction | string
  medicine?: MedicineRef | null
  className?: string
}) {
  const { t } = useTranslation()
  const m = meta[action as ExpiryAction] ?? meta.NONE
  const Icon = m.icon
  const label = t(`expiry.act.${action}`, { defaultValue: String(action) })
  const body = (
    <>
      <Icon className="size-3.5" aria-hidden />
      {label}
    </>
  )
  if (action === 'TRANSFER' && medicine) {
    return (
      <Link
        to={studioHref(medicine.id)}
        onClick={(e) => e.stopPropagation()}
        aria-label={`${label}: ${t('expiry.openStudio', { name: medicine.display_name || medicine.name })}`}
        className={cn('inline-flex min-h-9 items-center rounded-full', className)}
      >
        <Badge tone={m.tone} className="font-semibold underline-offset-2 hover:underline">
          {body}
        </Badge>
      </Link>
    )
  }
  return (
    <Badge tone={m.tone} className={cn('font-semibold', className)}>
      {body}
    </Badge>
  )
}
