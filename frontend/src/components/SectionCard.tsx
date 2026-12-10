// SectionCard: titled card for a page section. Props: title, description?, actions?, icon?, children,
// className, bodyClassName (default padded; pass 'p-0' for edge-to-edge tables/maps), id, tourId? (rendered as
// data-tour, the guided-demo target id; see components/tour/steps.ts).
import { useId, type ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import { cn } from '@/lib/utils'

export function SectionCard({
  title,
  description,
  actions,
  icon: Icon,
  children,
  className,
  bodyClassName,
  id,
  tourId,
}: {
  title: ReactNode
  description?: ReactNode
  actions?: ReactNode
  icon?: LucideIcon
  children?: ReactNode
  className?: string
  bodyClassName?: string
  id?: string
  tourId?: string
}) {
  const headingId = useId()
  return (
    <section
      id={id}
      data-tour={tourId}
      aria-labelledby={headingId}
      className={cn('flex min-w-0 flex-col rounded-xl border border-line bg-surface shadow-card', className)}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <h2 id={headingId} className="flex items-center gap-2 text-base font-semibold">
            {Icon && <Icon className="size-4.5 shrink-0 text-brand" aria-hidden />}
            {title}
          </h2>
          {description && <p className="mt-0.5 text-xs text-muted">{description}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      <div className={cn('min-h-0 flex-1 p-4', bodyClassName)}>{children}</div>
    </section>
  )
}
