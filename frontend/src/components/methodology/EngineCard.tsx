// EngineCard ("How it works", GET /methodology engines[]): one engine as a card: name, technique, formulas (via
// <Formula/>), assumptions, how it is checked, the live numbers of the latest run (rendered generically from the
// `live` object with the API's own field names: top-level numbers as stat chips, nested objects as small
// key/value tables, lists joined) and a "Used on" link to the page where the engine's output appears.
// Optional `extra` renders an engine-specific line under the live numbers (e.g. the selected outbreak detector).
// Props: engine (MethodologyEngine), extra?: ReactNode.
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowUpRight } from 'lucide-react'
import type { MethodologyEngine } from '@/api/types'
import { buttonClasses } from '@/components/ui/button'
import { formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'
import { Formula } from './Formula'

/** Where each engine's output is used in the UI. */
export const ENGINE_PAGES: Record<string, string> = {
  forecasting: '/models',
  risk: '/',
  expiry: '/expiry',
  optimisation: '/redistribution',
  procurement: '/procurement',
  signals: '/models',
  explanations: '/redistribution',
  impact: '/impact',
  governance: '/data',
}

/** Compact number: integers with grouping, decimals with up to 4 significant digits. */
export function liveNumber(v: number): string {
  if (Number.isInteger(v)) return formatNumber(v)
  const a = Math.abs(v)
  return formatNumber(v, a >= 100 ? 1 : a >= 10 ? 2 : a >= 1 ? 3 : 4)
}

function Scalar({ v }: { v: unknown }) {
  const { t } = useTranslation()
  if (typeof v === 'number') return <>{Number.isFinite(v) ? liveNumber(v) : '—'}</>
  if (typeof v === 'boolean') return <>{v ? t('methodology.yes') : t('methodology.no')}</>
  if (v === null || v === undefined || v === '') return <>—</>
  if (Array.isArray(v)) return <>{v.map((x) => (typeof x === 'number' ? liveNumber(x) : String(x))).join(', ')}</>
  if (typeof v === 'object') {
    // Third level and deeper: a compact one-line rendering.
    return (
      <>
        {Object.entries(v as Record<string, unknown>)
          .map(([k, x]) => `${k} ${typeof x === 'number' ? liveNumber(x) : typeof x === 'object' ? '…' : String(x)}`)
          .join(' · ')}
      </>
    )
  }
  return <>{String(v)}</>
}

export function LiveValues({ live }: { live: Record<string, unknown> }) {
  const entries = Object.entries(live ?? {})
  const scalars = entries.filter(([, v]) => v === null || typeof v !== 'object' || Array.isArray(v))
  const groups = entries.filter(([, v]) => v !== null && typeof v === 'object' && !Array.isArray(v)) as [
    string,
    Record<string, unknown>,
  ][]
  return (
    <div className="space-y-2">
      {scalars.length > 0 && (
        <dl className="flex flex-wrap gap-1.5">
          {scalars.map(([k, v]) => (
            <div key={k} className="max-w-full min-w-0 rounded-md border border-line bg-surface px-2 py-1">
              <dt className="font-mono text-[11px] text-subtle">{k}</dt>
              {/* Long unbroken values (e.g. the 64-hex audit chain head) wrap instead of widening a phone screen. */}
              <dd className="text-sm font-semibold tabular-nums [overflow-wrap:anywhere]">
                <Scalar v={v} />
              </dd>
            </div>
          ))}
        </dl>
      )}
      {groups.map(([k, obj]) => (
        <div key={k} className="rounded-md border border-line">
          <p className="border-b border-line bg-surface-2/60 px-2 py-1 font-mono text-[11px] text-subtle">{k}</p>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 px-2 py-1.5 text-xs">
            {Object.entries(obj).map(([kk, vv]) => (
              <div key={kk} className="contents">
                <dt className="font-mono text-subtle">{kk}</dt>
                <dd className="min-w-0 tabular-nums [overflow-wrap:anywhere]">
                  <Scalar v={vv} />
                </dd>
              </div>
            ))}
          </dl>
        </div>
      ))}
    </div>
  )
}

function List({ title, items }: { title: string; items: string[] }) {
  if (!items?.length) return null
  return (
    <div>
      <h4 className="mb-1 text-xs font-semibold tracking-wide text-subtle uppercase">{title}</h4>
      <ul className="list-disc space-y-1 pl-5 text-sm leading-6 text-muted marker:text-subtle">
        {items.map((s, i) => (
          <li key={i}>{s}</li>
        ))}
      </ul>
    </div>
  )
}

export function EngineCard({
  engine,
  extra,
  className,
}: {
  engine: MethodologyEngine
  extra?: ReactNode
  className?: string
}) {
  const { t } = useTranslation()
  const to = ENGINE_PAGES[engine.key]
  const headingId = `engine-${engine.key}-title`
  return (
    <article
      id={`engine-${engine.key}`}
      aria-labelledby={headingId}
      className={cn(
        'flex scroll-mt-20 flex-col gap-4 rounded-xl border border-line bg-surface p-5 shadow-card',
        className,
      )}
    >
      <header>
        <h3 id={headingId} className="text-base font-semibold">
          {engine.name}
        </h3>
        <p className="mt-1 text-sm leading-6 text-muted">
          <span className="sr-only">{t('methodology.technique')}: </span>
          {engine.technique}
        </p>
      </header>
      {engine.formulas?.length > 0 && (
        <div>
          <h4 className="mb-1.5 text-xs font-semibold tracking-wide text-subtle uppercase">
            {t('methodology.formulas')}
          </h4>
          <div className="space-y-1.5">
            {engine.formulas.map((f, i) => (
              <Formula key={i} text={f} />
            ))}
          </div>
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <List title={t('methodology.assumptions')} items={engine.assumptions} />
        <List title={t('methodology.validation')} items={engine.validation} />
      </div>
      {Object.keys(engine.live ?? {}).length > 0 && (
        <div>
          <h4 className="text-xs font-semibold tracking-wide text-subtle uppercase">{t('methodology.live')}</h4>
          <p className="mb-1.5 text-xs text-subtle">{t('methodology.liveHint')}</p>
          <LiveValues live={engine.live} />
        </div>
      )}
      {extra}
      {to && (
        <div className="mt-auto pt-1">
          <Link
            to={to}
            className={buttonClasses('ghost', 'md', '-ml-3 h-auto min-h-11 text-left whitespace-normal text-brand-ink')}
          >
            {t('methodology.usedOn', { page: t(`methodology.pages.${engine.key}`, { defaultValue: to }) })}
            <ArrowUpRight className="size-4" aria-hidden />
          </Link>
        </div>
      )}
    </article>
  )
}
