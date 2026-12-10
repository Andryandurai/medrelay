// DataTrustMethodNotes: a calm "Method notes" box for documented caveats and honest negatives (neutral chrome, no risk
// colours). Props: items (one note per entry), title? (defaults to "Method notes"), className.
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { NotebookText } from 'lucide-react'
import { cn } from '@/lib/utils'
import './i18n'

export function DataTrustMethodNotes({
  items,
  title,
  className,
}: {
  items: ReactNode[]
  title?: ReactNode
  className?: string
}) {
  const { t } = useTranslation()
  const list = items.filter(Boolean)
  if (list.length === 0) return null
  return (
    <aside
      aria-label={typeof title === 'string' ? title : t('dataTrust.notes.title')}
      className={cn('rounded-xl border border-line bg-surface-2/60 p-4 text-sm', className)}
    >
      <h3 className="flex items-center gap-2 text-xs font-semibold tracking-wider text-subtle uppercase">
        <NotebookText className="size-4" aria-hidden />
        {title ?? t('dataTrust.notes.title')}
      </h3>
      <ul className="mt-2 list-disc space-y-1.5 pl-5 text-muted marker:text-subtle">
        {list.map((n, i) => (
          <li key={i}>{n}</li>
        ))}
      </ul>
    </aside>
  )
}

/** "6bdb0041…0e2bc" style shortening for 64-hex hashes (full value goes in a title / copy button). */
export function shortHash(h: string | null | undefined, keep = 8): string {
  if (!h) return '—'
  return h.length > keep * 2 + 1 ? `${h.slice(0, keep)}…${h.slice(-keep)}` : h
}

/** Numeric value from a loosely typed API object (summary / details); null when absent or not a number. */
export function num(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

/** Saves text as a file through a temporary object URL. */
export function saveText(text: string, filename: string, type = 'text/csv;charset=utf-8') {
  const blob = new Blob([text], { type })
  const url = URL.createObjectURL(blob)
  try {
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.rel = 'noopener'
    document.body.appendChild(a)
    a.click()
    a.remove()
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 10_000)
  }
}

/** One CSV cell. Strings that a spreadsheet would run as a formula (= + - @, tab, CR) get a leading quote. */
export function csvCell(v: unknown): string {
  if (v === null || v === undefined) return ''
  if (typeof v === 'number') return Number.isFinite(v) ? String(v) : ''
  let s = typeof v === 'string' ? v : JSON.stringify(v)
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

/** Copies text to the clipboard; resolves false when the browser refuses. */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}
