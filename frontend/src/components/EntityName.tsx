// FacilityName and MedicineName: names with the demo-script label badges (facilities A/B/C, medicines X/Y/Z).
// FacilityName props: facility (FacilityRef), link? (default true -> /facilities/:id), showCode?, className.
// MedicineName props: medicine (MedicineRef), facilityId? (if set, links to /medicine/:facilityId/:medicineId),
//   showMeta? (VedBadge + cold-chain icon), full? (default false: with a label, the visible text drops the
//   "Medicine X · " prefix; an sr-only span holds the full display name, so screen readers hear it once and
//   textContent still contains it; full shows it visibly, e.g. the Medicine detail h1), className.
// VedBadge({ ved, variant? 'letter' | 'full' }): one VED look everywhere; the letter has a title and aria-label
//   from common.ved.*, 'full' reads "V · Vital".
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Snowflake } from 'lucide-react'
import type { FacilityRef, MedicineRef } from '@/api/types'
import { cn } from '@/lib/utils'

export function VedBadge({
  ved,
  variant = 'letter',
  className,
}: {
  ved: string | null | undefined
  variant?: 'letter' | 'full'
  className?: string
}) {
  const { t } = useTranslation()
  if (!ved) return null
  const name = t(`common.ved.${ved}`, { defaultValue: ved })
  return (
    <span
      title={name}
      aria-label={variant === 'letter' ? name : undefined}
      role={variant === 'letter' ? 'img' : undefined}
      className={cn(
        'inline-flex h-5 shrink-0 items-center rounded px-1.5 text-[11px] font-semibold text-muted ring-1 ring-line-strong ring-inset',
        className,
      )}
    >
      {variant === 'full' ? `${ved} · ${name}` : ved}
    </span>
  )
}

function LabelBadge({ label, kind, hidden }: { label: string; kind: 'facility' | 'medicine'; hidden?: boolean }) {
  const { t } = useTranslation()
  return (
    <span
      aria-hidden={hidden || undefined}
      role={hidden ? undefined : 'img'}
      aria-label={
        hidden ? undefined : t(kind === 'facility' ? 'common.facilityBadge' : 'common.medicineBadge', { label })
      }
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
  full,
  className,
}: {
  medicine: MedicineRef | null | undefined
  facilityId?: number | null
  showMeta?: boolean
  full?: boolean
  className?: string
}) {
  const { t } = useTranslation()
  if (!medicine) return <span className="text-subtle">—</span>
  const display = medicine.display_name || medicine.name
  const m = medicine.label
    ? new RegExp(`^Medicine\\s+${medicine.label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*·\\s*`).exec(display)
    : null
  const prefix = m ? m[0] : ''
  const inner = (
    <>
      {medicine.label && <LabelBadge label={medicine.label} kind="medicine" hidden={!!prefix} />}
      {full || !prefix ? (
        <span className="truncate">{display}</span>
      ) : (
        <>
          {/* Screen readers (and textContent) get the full name once; the visible text drops the prefix. */}
          <span className="sr-only">{display}</span>
          <span aria-hidden className="truncate">
            {display.slice(prefix.length)}
          </span>
        </>
      )}
      {showMeta && <VedBadge ved={medicine.ved_class} />}
      {showMeta && medicine.cold_chain && (
        <Snowflake className="size-3.5 shrink-0 text-brand-ink" aria-label={t('common.coldChain')} role="img" />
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
