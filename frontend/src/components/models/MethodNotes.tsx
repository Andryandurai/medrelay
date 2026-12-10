// MethodNotes: a calm, neutral "Method notes" box for the honest caveats and documented negatives (never a risk
// colour, never hidden behind a toggle). Used by Models, Impact and How it works.
// Props: title? (default models.notes.title), label? (landmark name when a page shows two boxes), notes
// (ReactNode[]), className, id?.
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { NotebookPen } from 'lucide-react'
import '@/components/models/i18n'
import { cn } from '@/lib/utils'

export function MethodNotes({
  title,
  label,
  notes,
  className,
  id,
}: {
  title?: string
  label?: string
  notes: ReactNode[]
  className?: string
  id?: string
}) {
  const { t } = useTranslation()
  const items = notes.filter(Boolean)
  if (!items.length) return null
  return (
    <aside
      id={id}
      aria-label={label ?? title ?? t('models.notes.title')}
      className={cn('rounded-xl border border-line bg-surface-2/60 p-4', className)}
    >
      <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold">
        <NotebookPen className="size-4 text-muted" aria-hidden />
        {title ?? t('models.notes.title')}
      </h3>
      <ul className="list-disc space-y-1.5 pl-5 text-sm leading-6 text-muted marker:text-subtle">
        {items.map((n, i) => (
          <li key={i}>{n}</li>
        ))}
      </ul>
    </aside>
  )
}
