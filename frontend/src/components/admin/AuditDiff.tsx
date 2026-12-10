// AuditDiff: before/after view for one audit entry. For two objects it lists every field (changed ones marked with
// an icon + "changed" text and shown first); otherwise it shows both values as JSON side by side.
// Props: before (unknown), after (unknown). Also exports diffFields(before, after) for tests.
import { useTranslation } from 'react-i18next'
import { ArrowRight, PencilLine } from 'lucide-react'
import { cn } from '@/lib/utils'

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => !!v && typeof v === 'object' && !Array.isArray(v)

export type FieldDiff = { key: string; before: unknown; after: unknown; changed: boolean }

/** Union of keys of two objects; changed fields first, then alphabetical. */
export function diffFields(before: unknown, after: unknown): FieldDiff[] {
  const b = isObj(before) ? before : {}
  const a = isObj(after) ? after : {}
  const keys = Array.from(new Set([...Object.keys(b), ...Object.keys(a)]))
  return keys
    .map((key) => ({
      key,
      before: b[key],
      after: a[key],
      changed: JSON.stringify(b[key]) !== JSON.stringify(a[key]),
    }))
    .sort((x, y) => Number(y.changed) - Number(x.changed) || x.key.localeCompare(y.key))
}

function show(v: unknown): string {
  if (v === undefined) return '—'
  if (v === null) return 'null'
  if (typeof v === 'string') return v
  return JSON.stringify(v)
}

function Json({ value }: { value: unknown }) {
  return (
    <pre className="max-h-64 overflow-auto rounded-lg bg-surface-2 p-3 font-mono text-[11px] leading-4 whitespace-pre-wrap break-words">
      {value === null || value === undefined ? '—' : JSON.stringify(value, null, 2)}
    </pre>
  )
}

export function AuditDiff({ before, after }: { before: unknown; after: unknown }) {
  const { t } = useTranslation()
  if ((before === null || before === undefined) && (after === null || after === undefined)) {
    return <p className="text-sm text-muted">{t('audit.noDiff')}</p>
  }
  if ((isObj(before) || before == null) && (isObj(after) || after == null)) {
    const fields = diffFields(before, after)
    const changed = fields.filter((f) => f.changed).length
    return (
      <div>
        <p className="mb-2 text-xs font-medium text-muted">{t('audit.changed', { count: changed })}</p>
        <div className="relative overflow-x-auto rounded-lg border border-line">
          <table className="w-full text-xs">
            <thead className="bg-surface-2/70 text-muted">
              <tr>
                <th scope="col" className="px-2.5 py-1.5 text-left font-semibold">
                  {t('audit.field')}
                </th>
                <th scope="col" className="px-2.5 py-1.5 text-left font-semibold">
                  {t('audit.before')}
                </th>
                <th scope="col" className="w-4 px-0" aria-hidden />
                <th scope="col" className="px-2.5 py-1.5 text-left font-semibold">
                  {t('audit.after')}
                </th>
              </tr>
            </thead>
            <tbody>
              {fields.map((f) => (
                <tr key={f.key} className={cn('border-t border-line align-top', f.changed && 'bg-brand-soft/40')}>
                  <th scope="row" className="px-2.5 py-1.5 text-left font-mono font-medium whitespace-nowrap">
                    <span className="inline-flex items-center gap-1">
                      {f.changed && (
                        <PencilLine className="size-3 text-brand-ink" aria-label={t('audit.fieldChanged')} role="img" />
                      )}
                      {f.key}
                    </span>
                  </th>
                  <td className="max-w-72 px-2.5 py-1.5 font-mono break-words text-muted">{show(f.before)}</td>
                  <td className="px-0 py-1.5 text-subtle" aria-hidden>
                    {f.changed && <ArrowRight className="size-3" />}
                  </td>
                  <td className={cn('max-w-72 px-2.5 py-1.5 font-mono break-words', f.changed && 'font-semibold')}>
                    {show(f.after)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    )
  }
  return (
    <div className="grid gap-3 md:grid-cols-2">
      <div>
        <p className="mb-1 text-xs font-semibold text-muted">{t('audit.before')}</p>
        <Json value={before} />
      </div>
      <div>
        <p className="mb-1 text-xs font-semibold text-muted">{t('audit.after')}</p>
        <Json value={after} />
      </div>
    </div>
  )
}
