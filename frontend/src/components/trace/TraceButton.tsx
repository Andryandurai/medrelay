// TraceButton: a small "Trace" button that opens <TraceDrawer/> (GET /trace/{type}/{id}, fetched only when open).
// Place it next to a risk row, a proposal, an expiry row, a purchase suggestion or the forecast chart.
// Props:
//   type: 'risk' | 'proposal' | 'expiry' | 'suggestion' | 'forecast'
//   id: number | string  (row id from its list; forecast = `${facilityId}:${medicineId}`)
//   what?: string        accessible name of the traced thing, e.g. "Facility A × Medicine X" (aria-label + drawer subtitle)
//   iconOnly?: boolean   icon button (44 x 44) for dense table rows; default shows icon + "Trace"
//   className?: string
// Clicks on the button and inside the drawer do not bubble to a clickable parent row (React portals bubble through
// the component tree). 44 px target. No motion.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Footprints } from 'lucide-react'
import type { TraceSubjectType } from '@/api/types'
import { cn } from '@/lib/utils'
import { TraceDrawer } from './TraceDrawer'

export type TraceButtonProps = {
  type: TraceSubjectType
  id: number | string
  what?: string
  iconOnly?: boolean
  className?: string
}

export function TraceButton({ type, id, what, iconOnly, className }: TraceButtonProps) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const label = t('trace.buttonLabel', { what: what ?? t(`trace.subject.${type}`) })
  return (
    <>
      <button
        type="button"
        aria-label={label}
        title={label}
        aria-haspopup="dialog"
        onClick={(e) => {
          e.stopPropagation()
          setOpen(true)
        }}
        className={cn(
          'inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center gap-1.5 rounded-lg text-sm font-medium text-muted hover:bg-surface-2 hover:text-ink',
          !iconOnly && 'border border-line px-3',
          className,
        )}
      >
        <Footprints className="size-4 shrink-0 text-brand" aria-hidden />
        {!iconOnly && <span>{t('trace.button')}</span>}
      </button>
      {open && (
        // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- keeps clicks inside the drawer from reaching a clickable parent row; the drawer handles its own keys
        <span className="contents" onClick={(e) => e.stopPropagation()}>
          <TraceDrawer open={open} onClose={() => setOpen(false)} type={type} id={id} title={what} />
        </span>
      )}
    </>
  )
}
