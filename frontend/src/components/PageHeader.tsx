// PageHeader: page title row. Props: title, description?, icon? (lucide), actions? (right-aligned nodes),
// eyebrow? (small text above the title, e.g. a breadcrumb), docTitle? (plain-text page name for the browser tab
// when title is a node), className. Sets document.title to "<page> · MedRelay · Simulated data" while mounted.
import { useEffect, type ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import { cn } from '@/lib/utils'

const BASE_TITLE = 'MedRelay · Simulated data'

export function PageHeader({
  title,
  description,
  icon: Icon,
  actions,
  eyebrow,
  docTitle,
  className,
}: {
  title: ReactNode
  description?: ReactNode
  icon?: LucideIcon
  actions?: ReactNode
  eyebrow?: ReactNode
  docTitle?: string
  className?: string
}) {
  const page = docTitle ?? (typeof title === 'string' ? title : undefined)
  useEffect(() => {
    if (!page) return
    document.title = `${page} · ${BASE_TITLE}`
    return () => {
      document.title = BASE_TITLE
    }
  }, [page])
  return (
    <header className={cn('mb-5 flex flex-wrap items-end justify-between gap-3', className)}>
      <div className="min-w-0">
        {eyebrow && <div className="mb-1 text-xs font-medium text-subtle">{eyebrow}</div>}
        <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight sm:text-2xl">
          {Icon && <Icon className="size-6 shrink-0 text-brand" aria-hidden />}
          <span className="min-w-0">{title}</span>
        </h1>
        {description && <p className="mt-1 max-w-3xl text-sm text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  )
}
