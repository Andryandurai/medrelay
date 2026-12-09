// Small helpers shared by the workflow pages (Studio, Transfers, Availability, Procurement).
// - useDebouncedValue(value, ms): value that settles after `ms` without changes.
// - StatusBadge({status}): proposal/transfer lifecycle status as a text badge (never colour alone).
// - RouteLine({from, to}): "Donor -> Receiver" with facility label badges.
// - STATUS_GROUPS: status filter presets for the proposal list.
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowRight } from 'lucide-react'
import type { FacilityRef, ProposalStatus } from '@/api/types'
import { FacilityName } from '@/components/EntityName'
import { Badge, type BadgeTone } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import './i18n'

export function useDebouncedValue<T>(value: T, ms = 400): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms)
    return () => clearTimeout(id)
  }, [value, ms])
  return v
}

const statusTone: Record<ProposalStatus, BadgeTone> = {
  PROPOSED: 'outline',
  APPROVED: 'brand',
  DISPATCHED: 'brand',
  IN_TRANSIT: 'brand',
  RECEIVED: 'neutral',
  CLOSED: 'neutral',
  REJECTED: 'neutral',
  CANCELLED: 'neutral',
  EXPIRED_PROPOSAL: 'neutral',
  SUPERSEDED: 'neutral',
}

export function StatusBadge({ status, className }: { status: ProposalStatus | string; className?: string }) {
  const { t } = useTranslation()
  const tone = statusTone[status as ProposalStatus] ?? 'neutral'
  return (
    <Badge tone={tone} className={className}>
      {t(`wf.status.${status}`, { defaultValue: status })}
    </Badge>
  )
}

export function RouteLine({
  from,
  to,
  link = false,
  className,
}: {
  from: FacilityRef
  to: FacilityRef
  link?: boolean
  className?: string
}) {
  const { t } = useTranslation()
  return (
    <span className={cn('inline-flex max-w-full min-w-0 flex-wrap items-center gap-1.5', className)}>
      <span className="sr-only">{t('wf.studio.donor')}: </span>
      <FacilityName facility={from} link={link} />
      <ArrowRight className="size-3.5 shrink-0 text-subtle" aria-label="to" />
      <span className="sr-only">{t('wf.studio.receiver')}: </span>
      <FacilityName facility={to} link={link} />
    </span>
  )
}

export type StatusGroupKey = 'open' | 'active' | 'done' | 'rejected' | 'all'

export const STATUS_GROUPS: { key: StatusGroupKey; labelKey: string; statuses: ProposalStatus[] | undefined }[] = [
  { key: 'open', labelKey: 'wf.studio.statusOpen', statuses: ['PROPOSED'] },
  { key: 'active', labelKey: 'wf.studio.statusActive', statuses: ['APPROVED', 'DISPATCHED', 'IN_TRANSIT'] },
  { key: 'done', labelKey: 'wf.studio.statusDone', statuses: ['RECEIVED', 'CLOSED'] },
  {
    key: 'rejected',
    labelKey: 'wf.studio.statusRejected',
    statuses: ['REJECTED', 'CANCELLED', 'EXPIRED_PROPOSAL', 'SUPERSEDED'],
  },
  { key: 'all', labelKey: 'wf.studio.statusAll', statuses: undefined },
]

/** Parse a positive integer quantity from an input string (null when invalid). */
export function parseQty(s: string): number | null {
  if (!/^\d+$/.test(s.trim())) return null
  const n = Number(s.trim())
  return Number.isSafeInteger(n) ? n : null
}
