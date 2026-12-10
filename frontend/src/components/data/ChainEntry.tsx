// ChainEntryPanel: the hash-chain entry of one audit row (GET /audit/chain/{audit_id}), shown when an Audit-log row is
// expanded: previous hash, stored hash, the hash recomputed now from the canonical payload (match or not), and the
// payload itself so anyone can recompute SHA-256(prev_hash || payload) by hand. Fetches only when mounted.
import { useTranslation } from 'react-i18next'
import { Check, Link2, X } from 'lucide-react'
import { errorMessage, isApiError } from '@/api/client'
import { useAuditChainEntry } from '@/api/hooks'
import { SkeletonText } from '@/components/ui/skeleton'
import { HashValue } from './AuditIntegrity'
import './i18n'

export function ChainEntryPanel({ auditId }: { auditId: number }) {
  const { t } = useTranslation()
  const q = useAuditChainEntry(auditId)
  if (q.isLoading) return <SkeletonText lines={2} className="mt-3" />
  if (q.isError || !q.data)
    return (
      <p className="mt-3 text-xs text-muted">
        {isApiError(q.error) && q.error.status === 404 ? t('dataTrust.chain.notChained') : errorMessage(q.error)}
      </p>
    )
  const e = q.data
  return (
    <section aria-label={t('dataTrust.chain.title')} className="mt-3 rounded-lg border border-line bg-surface p-3">
      <h4 className="flex items-center gap-2 text-xs font-semibold tracking-wider text-subtle uppercase">
        <Link2 className="size-4" aria-hidden />
        {t('dataTrust.chain.title')}
      </h4>
      <dl className="mt-2 grid gap-x-4 gap-y-2 text-xs sm:grid-cols-3">
        <div>
          <dt className="text-subtle">{t('dataTrust.chain.prev')}</dt>
          <dd>
            <HashValue hash={e.prev_hash} label={t('dataTrust.chain.prev')} />
          </dd>
        </div>
        <div>
          <dt className="text-subtle">{t('dataTrust.chain.stored')}</dt>
          <dd>
            <HashValue hash={e.hash} label={t('dataTrust.chain.stored')} />
          </dd>
        </div>
        <div>
          <dt className="text-subtle">{t('dataTrust.chain.recomputed')}</dt>
          <dd>
            <HashValue hash={e.recomputed_hash} label={t('dataTrust.chain.recomputed')} />
          </dd>
        </div>
      </dl>
      <p
        className={
          e.matches
            ? 'mt-2 flex items-center gap-1.5 text-xs text-ink'
            : 'mt-2 flex items-center gap-1.5 text-xs font-medium text-critical-fg'
        }
      >
        {e.matches ? (
          <Check className="size-4 shrink-0 text-low-fg" aria-hidden />
        ) : (
          <X className="size-4 shrink-0 text-critical-fg" aria-hidden />
        )}
        {e.matches ? t('dataTrust.chain.matches') : t('dataTrust.chain.differs')}
      </p>
      <details className="mt-2">
        <summary className="inline-flex min-h-9 cursor-pointer items-center text-xs font-medium text-brand-ink pointer-coarse:min-h-11">
          {t('dataTrust.chain.payload')}
        </summary>
        <pre className="mt-1 max-h-48 overflow-auto rounded-lg bg-surface-2 p-3 font-mono text-[11px] leading-4 break-all whitespace-pre-wrap">
          {e.canonical_payload}
        </pre>
        <p className="mt-1 font-mono text-[11px] text-subtle">{e.algorithm}</p>
      </details>
    </section>
  )
}
