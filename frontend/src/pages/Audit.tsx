// Audit log (perm audit:read; the route is already guarded): filter by entity and user (sent to GET /audit), plus a
// free-text search on the loaded rows; each row expands to a before/after view. The strip at the top shows the
// hash-chain verification (GET /audit/verify) with a link to checkpoints and receipts on /data?tab=integrity.
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ScrollText } from 'lucide-react'
import '@/components/admin/i18n'
import { useAudit } from '@/api/hooks'
import { AuditTable } from '@/components/admin/AuditTable'
import { AuditIntegrityStrip } from '@/components/data/AuditIntegrity'
import { PageHeader } from '@/components/PageHeader'
import { SectionCard } from '@/components/SectionCard'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { SkeletonTable } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'

const LIMIT = 500

export default function Audit() {
  const { t } = useTranslation()
  const [entity, setEntity] = useState('')
  const [userId, setUserId] = useState('')
  const [search, setSearch] = useState('')

  // Unfiltered list (cached) supplies the filter options; the filtered list comes from the server.
  const all = useAudit({ limit: LIMIT })
  const filtersOn = !!(entity || userId)
  const filtered = useAudit(
    { limit: LIMIT, entity: entity || undefined, user_id: userId ? Number(userId) : undefined },
    { enabled: filtersOn, keepPrevious: true },
  )
  const q = filtersOn ? filtered : all

  const entities = useMemo(
    () =>
      Array.from(new Set((all.data ?? []).map((r) => r.entity)))
        .sort()
        .map((e) => ({ value: e, label: e })),
    [all.data],
  )
  const users = useMemo(() => {
    const m = new Map<number, string>()
    for (const r of all.data ?? []) if (r.user_id !== null) m.set(r.user_id, r.user_name ?? `#${r.user_id}`)
    return Array.from(m, ([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label))
  }, [all.data])

  const rows = useMemo(() => {
    const s = search.trim().toLowerCase()
    const list = q.data ?? []
    if (!s) return list
    return list.filter((r) =>
      [r.action, r.entity, r.entity_id, r.reason, r.user_name].some(
        (v) => v !== null && String(v).toLowerCase().includes(s),
      ),
    )
  }, [q.data, search])

  const narrowed = filtersOn || !!search.trim()

  return (
    <>
      <PageHeader title={t('nav.audit')} icon={ScrollText} description={t('audit.description')} />
      <AuditIntegrityStrip />
      <SectionCard
        title={t('nav.audit')}
        description={
          q.data
            ? `${t('audit.count', { shown: rows.length, total: q.data.length })}${q.data.length >= LIMIT ? ` · ${t('audit.limitNote', { limit: LIMIT })}` : ''}`
            : undefined
        }
        bodyClassName="p-0"
        actions={
          <>
            <Input
              type="search"
              aria-label={t('audit.search')}
              placeholder={t('audit.search')}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-60"
            />
            <Select
              aria-label={t('audit.entity')}
              className="w-44"
              placeholder={t('audit.allEntities')}
              options={entities}
              value={entity}
              onChange={(e) => setEntity(e.target.value)}
            />
            <Select
              aria-label={t('audit.user')}
              className="w-48"
              placeholder={t('audit.allUsers')}
              options={users}
              value={userId}
              onChange={(e) => setUserId(e.target.value)}
            />
          </>
        }
      >
        {q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : q.isLoading || !q.data ? (
          <SkeletonTable rows={8} cols={6} />
        ) : rows.length === 0 ? (
          <EmptyState icon={ScrollText} title={narrowed ? t('audit.emptyFiltered') : t('audit.emptyTitle')} />
        ) : (
          <div className="max-h-[70vh] overflow-y-auto">
            <AuditTable rows={rows} />
          </div>
        )}
      </SectionCard>
    </>
  )
}
