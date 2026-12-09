// FacilityName and MedicineName: names with the demo-script label badges (facilities A/B/C, medicines X/Y/Z).
// FacilityName props: facility (FacilityRef), link? (default true -> /facilities/:id), showCode?, className.
// MedicineName props: medicine (MedicineRef), facilityId? (if set, links to /medicine/:facilityId/:medicineId),
//   showMeta? (VED class + cold-chain icon), className.
import { Link } from 'react-router-dom'
import { Snowflake } from 'lucide-react'
import type { FacilityRef, MedicineRef } from '@/api/types'
import { cn } from '@/lib/utils'

function LabelBadge({ label, kind }: { label: string; kind: 'facility' | 'medicine' }) {
  return (
    <span
      aria-label={`${kind === 'facility' ? 'Facility' : 'Medicine'} ${label}`}
      className={cn(
        'inline-flex size-5 shrink-0 items-center justify-center rounded text-[11px] font-bold',
        kind === 'facility' ? 'bg-brand text-brand-fg' : 'bg-ink text-canvas',
      )}
    >
      {label}
    </span>
  )
}

export function FacilityName({
  facility,
  link = true,
  showCode,
  className,
}: {
  facility: FacilityRef | null | undefined
  link?: boolean
  showCode?: boolean
  className?: string
}) {
  if (!facility) return <span className="text-subtle">—</span>
  const inner = (
    <>
      {facility.label && <LabelBadge label={facility.label} kind="facility" />}
      <span className="truncate">{facility.name}</span>
      {showCode && <span className="text-xs text-subtle">{facility.code}</span>}
    </>
  )
  const cls = cn('inline-flex max-w-full min-w-0 items-center gap-1.5 align-middle', className)
  return link ? (
    <Link to={`/facilities/${facility.id}`} className={cn(cls, 'hover:text-brand-ink hover:underline')}>
      {inner}
    </Link>
  ) : (
    <span className={cls}>{inner}</span>
  )
}

export function MedicineName({
  medicine,
  facilityId,
  showMeta,
  className,
}: {
  medicine: MedicineRef | null | undefined
  facilityId?: number | null
  showMeta?: boolean
  className?: string
}) {
  if (!medicine) return <span className="text-subtle">—</span>
  const inner = (
    <>
      {medicine.label && <LabelBadge label={medicine.label} kind="medicine" />}
      <span className="truncate">{medicine.display_name || medicine.name}</span>
      {showMeta && (
        <span className="text-xs text-subtle" title={`VED class ${medicine.ved_class}`}>
          {medicine.ved_class}
        </span>
      )}
      {showMeta && medicine.cold_chain && (
        <Snowflake className="size-3.5 shrink-0 text-brand-ink" aria-label="Cold chain" role="img" />
      )}
    </>
  )
  const cls = cn('inline-flex max-w-full min-w-0 items-center gap-1.5 align-middle', className)
  return typeof facilityId === 'number' ? (
    <Link to={`/medicine/${facilityId}/${medicine.id}`} className={cn(cls, 'hover:text-brand-ink hover:underline')}>
      {inner}
    </Link>
  ) : (
    <span className={cls}>{inner}</span>
  )
}
