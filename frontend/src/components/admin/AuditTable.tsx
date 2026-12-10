// AuditTable: audit log rows (GET /audit) with a per-row expander: the before/after view (AuditDiff) and the row's
// hash-chain entry (ChainEntryPanel: prev/stored/recomputed hash + canonical payload, fetched on expand).
// Props: rows (AuditOut[]), className. Newest first as returned by the API. Times are naive UTC from the API (utcTs).
import { Fragment, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronRight } from 'lucide-react'
import type { AuditOut } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { formatDate, formatDateTime } from '@/lib/format'
import { ChainEntryPanel } from '@/components/data/ChainEntry'
import { utcTs } from '@/components/data/time'
import { cn } from '@/lib/utils'
import { AuditDiff } from './AuditDiff'

export function AuditTable({ rows, className }: { rows: AuditOut[]; className?: string }) {
  const { t, i18n } = useTranslation()
  const [open, setOpen] = useState<Set<number>>(new Set())
  const toggle = (id: number) =>
    setOpen((s) => {
      const n = new Set(s)
      if (n.has(id)) n.delete(id)
      else n.add(id)
      return n
    })
  return (
    <div className={cn('relative w-full overflow-x-auto', className)}>
      <table className="w-full border-collapse text-sm">
        <caption className="sr-only">{t('nav.audit')}</caption>
        <thead className="sticky top-0 z-10 bg-surface-2 text-xs text-muted">
          <tr>
            <th scope="col" className="w-12 px-2 py-2.5">
              <span className="sr-only">{t('audit.details')}</span>
            </th>
            <th scope="col" className="px-3 py-2.5 text-left font-semibold whitespace-nowrap">
              {t('audit.time')}
            </th>
            <th scope="col" className="px-3 py-2.5 text-left font-semibold whitespace-nowrap">
              {t('audit.simDate')}
            </th>
            <th scope="col" className="px-3 py-2.5 text-left font-semibold">
              {t('audit.user')}
            </th>
            <th scope="col" className="px-3 py-2.5 text-left font-semibold">
              {t('audit.action')}
            </th>
            <th scope="col" className="px-3 py-2.5 text-left font-semibold">
              {t('audit.entity')}
            </th>
            <th scope="col" className="px-3 py-2.5 text-left font-semibold">
              {t('audit.reason')}
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const expanded = open.has(r.id)
            const panelId = `audit-diff-${r.id}`
            return (
              <Fragment key={r.id}>
                <tr className={cn('border-t border-line', expanded && 'bg-surface-2/50')}>
                  <td className="px-1 py-1 text-center">
                    <button
                      type="button"
                      aria-expanded={expanded}
                      aria-controls={panelId}
                      aria-label={t('audit.show', { action: r.action, entity: r.entity, id: r.entity_id ?? '' })}
                      onClick={() => toggle(r.id)}
                      className="inline-flex size-11 items-center justify-center rounded-lg text-muted hover:bg-surface-2 hover:text-ink"
                    >
                      {expanded ? (
                        <ChevronDown className="size-4" aria-hidden />
                      ) : (
                        <ChevronRight className="size-4" aria-hidden />
                      )}
                    </button>
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap tabular-nums text-muted">
                    {formatDateTime(utcTs(r.ts), i18n.language)}
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap tabular-nums">{formatDate(r.sim_date, i18n.language)}</td>
                  <td className="px-3 py-2">
                    {r.user_name ?? <span className="text-subtle">{t('audit.system')}</span>}
                  </td>
                  <td className="px-3 py-2">
                    <Badge tone="neutral" className="font-mono text-[11px] font-semibold">
                      {r.action}
                    </Badge>
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    <span className="font-medium">{r.entity}</span>
                    {r.entity_id !== null && r.entity_id !== '' && (
                      <span className="ml-1 font-mono text-xs text-subtle">#{String(r.entity_id)}</span>
                    )}
                  </td>
                  <td className="max-w-80 px-3 py-2 break-words text-muted">{r.reason ?? '—'}</td>
                </tr>
                {expanded && (
                  <tr className="bg-surface-2/50">
                    <td />
                    <td id={panelId} colSpan={6} className="px-3 pt-1 pb-4">
                      <AuditDiff before={r.before} after={r.after} />
                      <ChainEntryPanel auditId={r.id} />
                    </td>
                  </tr>
                )}
              </Fragment>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
