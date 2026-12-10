// One question + answer of the copilot conversation (used by CopilotPanel).
// <ExchangeView x latest busy fresh currentSimDate onAsk onRetry onNavigate/>:
// - the question (right), then the answer: header (MedRelay · method badge · question type · simulated sim date),
//   the text in the answer language, calm notes (clinical refusal, out-of-scope data, close call, older sim date),
//   result cards by type with their API fields and an "Open" link (onNavigate closes the drawer), the
//   "How I answered" disclosure (method, intent + confidence + other readings, recognised entities, every read-only
//   tool with args / results / ms / denied, numeric guard, AI phrasing outcome, sim date + run), and on the latest
//   answer the follow-up suggestions as chips (close call: the runner-up reading, "Did you mean …", sits right under
//   the close-call note; ambiguous medicine: the chips are the choices).
// - pending: skeleton lines; error: message + "Try again".
// Every value comes from the POST /copilot/ask response. Risk colours appear only on risk-level field values (with an
// icon and the API's own word) and on the guard's pass/fail line; every other note is neutral with an icon.
// The only motion is the fade-in of an answer that arrived while the panel was open (`fresh`); reduced-motion safe.
import { useId, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import {
  Activity,
  ArrowRightLeft,
  ArrowUpRight,
  CalendarClock,
  ChevronRight,
  ClipboardList,
  CornerDownRight,
  History,
  Lock,
  MapPin,
  MessageSquareText,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  ShieldX,
  ShoppingCart,
  Split,
  TriangleAlert,
  type LucideIcon,
} from 'lucide-react'
import type { CopilotAnswer, CopilotCard, CopilotEntityMatch, CopilotToolCall, Level } from '@/api/types'
import { levelIcon, levelTone } from '@/components/RiskChip'
import { Badge } from '@/components/ui/badge'
import { Button, buttonClasses } from '@/components/ui/button'
import { SkeletonText } from '@/components/ui/skeleton'
import { formatDate, formatINR, formatNumber } from '@/lib/format'
import { safeInternalPath } from '@/lib/safePath'
import { cn } from '@/lib/utils'
import type { Exchange } from './history'

/** Risk-level words the API writes into card fields (explain/render.py LEVEL_WORDS, EN + TA). */
const LEVEL_WORDS: Record<string, Level> = {
  critical: 'CRITICAL',
  high: 'HIGH',
  medium: 'MEDIUM',
  low: 'LOW',
  'மிக அதிக': 'CRITICAL',
  அதிக: 'HIGH',
  நடுத்தர: 'MEDIUM',
  குறைந்த: 'LOW',
}
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

const CARD_ICON: Record<string, LucideIcon> = {
  risk: Activity,
  proposal: ArrowRightLeft,
  availability: MapPin,
  expiry: CalendarClock,
  procurement: ShoppingCart,
  briefing: ClipboardList,
}

const INTENTS = new Set([
  'availability',
  'risk',
  'proposals',
  'expiry',
  'procurement',
  'briefing',
  'explain',
  'search_medicine',
  'clinical',
  'help',
])
const TOOLS = new Set([
  'nearest_availability',
  'get_risk',
  'list_proposals',
  'expiry_at_risk',
  'procurement_summary',
  'district_briefing',
  'explain',
  'search_medicine',
])

/** Only in-app routes ("/medicine/2/3", "/redistribution?proposal=4"); anything else is not rendered as a link. */
export function safeLink(link: unknown): string | null {
  return safeInternalPath(link)
}

/** True when the parser's top reading was a close call and the runner-up reading is offered as the first suggestion. */
export function isCloseCall(a: CopilotAnswer): boolean {
  return a.confidence > 0 && a.confidence < 0.6 && a.alternatives.length > 0 && a.suggestions.length > 0
}

function useIntentLabel() {
  const { t } = useTranslation()
  return (intent: string) => (INTENTS.has(intent) ? t(`copilot.intent.${intent}`) : intent)
}

export function QuestionChip({
  q,
  lang,
  prefix,
  disabled,
  onAsk,
}: {
  q: string
  lang?: string
  prefix?: string
  disabled?: boolean
  onAsk: (q: string) => void
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => onAsk(q)}
      className={cn(
        'flex min-h-11 w-full items-start gap-2 rounded-lg border border-line bg-surface px-3 py-2.5 text-left text-sm leading-5 text-ink',
        'transition-colors duration-150 ease-out hover:border-line-strong hover:bg-surface-2 disabled:opacity-50',
      )}
    >
      <CornerDownRight className="mt-0.5 size-4 shrink-0 text-subtle" aria-hidden />
      <span className="min-w-0 break-words">
        {prefix && <span className="font-semibold">{prefix} </span>}
        <span lang={lang}>{q}</span>
      </span>
    </button>
  )
}

function Note({ icon: Icon, children, className }: { icon: LucideIcon; children: ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        'mt-2 flex items-start gap-2 rounded-lg bg-surface-2 px-3 py-2 text-xs leading-5 text-muted',
        className,
      )}
    >
      <Icon className="mt-0.5 size-3.5 shrink-0" aria-hidden />
      <div className="min-w-0">{children}</div>
    </div>
  )
}

function LetterBadge({ label, kind }: { label: string; kind: 'facility' | 'medicine' }) {
  return (
    <span
      aria-hidden
      className={cn(
        'inline-flex size-5 shrink-0 items-center justify-center rounded text-[11px] font-bold',
        kind === 'facility' ? 'bg-brand text-brand-fg' : 'bg-ink text-canvas',
      )}
    >
      {label}
    </span>
  )
}

function FieldValue({ value, lang }: { value: string; lang: string }) {
  const level = LEVEL_WORDS[value.trim().toLowerCase()]
  if (level) {
    const Icon = levelIcon[level]
    return (
      <Badge tone={levelTone[level]} className="font-semibold">
        <Icon className="size-3" aria-hidden strokeWidth={2.5} />
        {value}
      </Badge>
    )
  }
  if (ISO_DATE.test(value.trim())) return <time dateTime={value.trim()}>{formatDate(value.trim(), lang)}</time>
  return <>{value}</>
}

function AnswerCard({ card, lang, onNavigate }: { card: CopilotCard; lang: string; onNavigate: () => void }) {
  const { t } = useTranslation()
  const titleId = useId()
  const known = card.type in CARD_ICON
  const Icon = CARD_ICON[card.type] ?? MessageSquareText
  const link = safeLink(card.link)
  const fields = Array.isArray(card.fields) ? card.fields : []
  return (
    <li>
      <article aria-labelledby={titleId} className="rounded-xl border border-line bg-surface p-3 shadow-card">
        <div className="flex items-start gap-2.5">
          <span className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg bg-surface-2 text-muted">
            <Icon className="size-4" aria-hidden />
          </span>
          <div className="min-w-0 flex-1">
            <p className="text-[11px] font-semibold tracking-wider text-subtle uppercase">
              {t(`copilot.card.${known ? card.type : 'other'}`)}
            </p>
            <h4 id={titleId} lang={lang} className="text-sm leading-5 font-semibold break-words">
              {card.title}
            </h4>
          </div>
        </div>
        {fields.length > 0 && (
          <dl lang={lang} className="mt-2.5 grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1.5 text-sm">
            {fields.map((f, i) => (
              <div key={i} className="contents">
                <dt className="min-w-0 text-muted">{String(f?.label ?? '')}</dt>
                <dd className="text-right font-medium break-words tabular-nums">
                  <FieldValue value={String(f?.value ?? '')} lang={lang} />
                </dd>
              </div>
            ))}
          </dl>
        )}
        {link && (
          <div className="mt-2.5 flex justify-end">
            <Link
              to={link}
              onClick={onNavigate}
              aria-label={t('copilot.openCard', { what: card.title })}
              className={buttonClasses('ghost', 'md', 'px-3 text-brand-ink')}
            >
              {t('copilot.open')}
              <ArrowUpRight className="size-4" aria-hidden />
            </Link>
          </div>
        )}
      </article>
    </li>
  )
}

function HowRow({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <section>
      <h5 className="text-[11px] font-semibold tracking-wider text-subtle uppercase">{label}</h5>
      <div className="mt-1 space-y-1">{children}</div>
    </section>
  )
}

function EntityRow({ kind, m }: { kind: 'facility' | 'medicine'; m: CopilotEntityMatch }) {
  const { t } = useTranslation()
  const role = m.role === 'from' ? t('copilot.how.roleFrom') : m.role === 'to' ? t('copilot.how.roleTo') : null
  return (
    <li className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
      <span className="text-muted">{t(`copilot.how.${kind}`)}:</span>
      {m.label && <LetterBadge label={m.label} kind={kind} />}
      <span className="font-medium">{m.name}</span>
      {m.code && <code className="font-mono text-xs text-muted">{m.code}</code>}
      <span className="text-xs text-muted">
        · {t('copilot.how.matched', { m: m.match, s: formatNumber(m.score, 2) })}
        {role && ` · ${role}`}
      </span>
    </li>
  )
}

type Ambiguous = { match?: string; candidates?: { name?: string; code?: string }[] }

function Entities({ a }: { a: CopilotAnswer }) {
  const { t } = useTranslation()
  const e = a.entities
  const rows: ReactNode[] = []
  e.facilities.forEach((f, i) => rows.push(<EntityRow key={`f${i}`} kind="facility" m={f} />))
  e.medicines.forEach((m, i) => rows.push(<EntityRow key={`m${i}`} kind="medicine" m={m} />))
  ;(e.ambiguous as Ambiguous[]).forEach((x, i) => {
    const names = (Array.isArray(x?.candidates) ? x.candidates : []).map((c) => c?.name ?? c?.code ?? '?')
    rows.push(
      <li key={`a${i}`}>
        <span className="text-muted">{t('copilot.how.ambiguous', { m: x?.match ?? '' })}:</span> {names.join(' / ')}
      </li>,
    )
  })
  if (e.level)
    rows.push(
      <li key="level">
        <span className="text-muted">{t('copilot.how.level')}:</span>{' '}
        <code className="font-mono text-xs">{e.level}</code>
      </li>,
    )
  if (typeof e.horizon_days === 'number')
    rows.push(
      <li key="horizon">
        <span className="text-muted">{t('copilot.how.horizon')}:</span>{' '}
        {t('copilot.how.horizonDays', { count: e.horizon_days })}
      </li>,
    )
  if (typeof e.budget_inr === 'number')
    rows.push(
      <li key="budget">
        <span className="text-muted">{t('copilot.how.budget')}:</span> {formatINR(e.budget_inr)}
      </li>,
    )
  if (e.statuses?.length)
    rows.push(
      <li key="status">
        <span className="text-muted">{t('copilot.how.statuses')}:</span>{' '}
        <code className="font-mono text-xs">{e.statuses.join(', ')}</code>
      </li>,
    )
  const ids = Object.entries(e.ids ?? {})
  if (ids.length)
    rows.push(
      <li key="ids">
        <span className="text-muted">{t('copilot.how.ids')}:</span>{' '}
        <code className="font-mono text-xs">{ids.map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(', ')}</code>
      </li>,
    )
  if (e.own_facility)
    rows.push(
      <li key="own">
        <span className="text-muted">{t('copilot.how.own')}:</span> {t('copilot.how.yes')}
      </li>,
    )
  return rows.length ? <ul className="space-y-1">{rows}</ul> : <p className="text-muted">{t('copilot.how.none')}</p>
}

function ToolList({ tools, clinical }: { tools: CopilotToolCall[]; clinical: boolean }) {
  const { t } = useTranslation()
  if (!tools.length)
    return <p className="text-muted">{clinical ? t('copilot.how.noToolsClinical') : t('copilot.how.noTools')}</p>
  return (
    <ol className="space-y-2">
      {tools.map((c, i) => {
        const denied = c.denied
          ? c.denied === 'scope' || c.denied === 'permission'
            ? t(`copilot.how.denied.${c.denied}`)
            : t('copilot.how.denied.other', { reason: String(c.denied) })
          : null
        return (
          <li key={i} className="rounded-lg bg-surface-2 p-2.5">
            <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
              <span className="text-xs text-subtle tabular-nums">{i + 1}.</span>
              <code className="font-mono text-xs font-semibold text-ink">{c.name}</code>
              {TOOLS.has(c.name) && <span className="text-xs text-muted">{t(`copilot.tool.${c.name}`)}</span>}
              <span className="ml-auto text-xs whitespace-nowrap text-muted tabular-nums">
                {t('copilot.how.results', { count: Number(c.n_results) || 0 })} ·{' '}
                {t('copilot.how.ms', { ms: formatNumber(c.ms, 1) })}
              </span>
            </div>
            {denied && (
              <p className="mt-1.5 inline-flex items-center gap-1 rounded-full border border-line-strong bg-surface px-2 py-0.5 text-xs font-medium text-ink">
                <Lock className="size-3" aria-hidden />
                {denied}
              </p>
            )}
            <p className="mt-1.5 text-[11px] text-subtle">{t('copilot.how.args')}</p>
            <pre className="mt-0.5 overflow-x-auto rounded bg-surface px-2 py-1 font-mono text-[11px] leading-4 break-all whitespace-pre-wrap text-ink">
              {JSON.stringify(c.args ?? {})}
            </pre>
          </li>
        )
      })}
    </ol>
  )
}

function GuardResult({ a }: { a: CopilotAnswer }) {
  const { t } = useTranslation()
  const g = a.guard
  if (!g.ok)
    return (
      <p className="flex items-start gap-1.5 font-medium text-critical-fg">
        <ShieldX className="mt-0.5 size-4 shrink-0" aria-hidden />
        {t('copilot.how.guardFail', { list: g.unknown.join(', ') })}
      </p>
    )
  if (!g.numbers.length) return <p className="text-muted">{t('copilot.how.guardNone')}</p>
  return (
    <>
      <p className="flex items-start gap-1.5 font-medium text-low-fg">
        <ShieldCheck className="mt-0.5 size-4 shrink-0" aria-hidden />
        {t('copilot.how.guardOk', { count: g.numbers.length })}
      </p>
      <p className="font-mono text-xs break-words text-muted">{g.numbers.join(' · ')}</p>
    </>
  )
}

function aiOutcome(a: CopilotAnswer, t: (k: string, o?: Record<string, unknown>) => string): string {
  const llm = (a.llm ?? { attempted: false }) as {
    attempted?: boolean
    error?: string | null
    guard?: { ok?: boolean; unknown?: unknown[] }
  }
  if (a.method === 'LLM') return t('copilot.how.aiUsed')
  if (!llm.attempted) return t('copilot.how.aiNot')
  if (llm.error === 'clinical') return t('copilot.how.aiClinical')
  if (llm.guard && llm.guard.ok === false)
    return t('copilot.how.aiGuard', { list: (Array.isArray(llm.guard.unknown) ? llm.guard.unknown : []).join(', ') })
  return t('copilot.how.aiError', { error: llm.error ?? '?' })
}

function HowIAnswered({ a }: { a: CopilotAnswer }) {
  const { t, i18n } = useTranslation()
  const intentLabel = useIntentLabel()
  const alts = (a.alternatives as { intent?: string; score?: number }[]).filter(
    (x) => x && typeof x.intent === 'string',
  )
  const tools = a.tools_used
  return (
    <details className="group mt-3 rounded-lg border border-line">
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 rounded-lg px-3 text-sm font-medium select-none hover:bg-surface-2 [&::-webkit-details-marker]:hidden">
        <ChevronRight
          className="size-4 shrink-0 text-subtle transition-transform duration-150 group-open:rotate-90"
          aria-hidden
        />
        <span>{t('copilot.how.title')}</span>
        <span className="ml-auto text-xs font-normal text-muted tabular-nums">
          {tools.length ? t('copilot.how.tools', { count: tools.length }) : t('copilot.how.noToolsShort')} ·{' '}
          {t('copilot.how.ms', { ms: formatNumber(a.ms, 1) })}
        </span>
      </summary>
      <div className="space-y-4 border-t border-line px-3 py-3 text-sm">
        <HowRow label={t('copilot.how.method')}>
          <p>
            <code className="mr-1 rounded bg-surface-2 px-1.5 py-0.5 font-mono text-xs font-semibold">{a.method}</code>
            {a.method === 'LLM' ? t('copilot.how.llm') : t('copilot.how.rules')}
          </p>
        </HowRow>
        <HowRow label={t('copilot.how.intent')}>
          <p>
            <code className="mr-1 rounded bg-surface-2 px-1.5 py-0.5 font-mono text-xs font-semibold">{a.intent}</code>
            {intentLabel(a.intent)} · {t('copilot.how.confidence', { c: a.confidence.toFixed(2) })}
          </p>
          {alts.length > 0 && (
            <p className="text-muted">
              {t('copilot.how.alternatives')}:{' '}
              {alts
                .map(
                  (x) =>
                    `${intentLabel(x.intent!)} (${t('copilot.how.score', { s: formatNumber(x.score ?? null, 2) })})`,
                )
                .join(', ')}
            </p>
          )}
          <p className="text-xs text-subtle">{t('copilot.how.confidenceNote')}</p>
        </HowRow>
        <HowRow label={t('copilot.how.entities')}>
          <Entities a={a} />
        </HowRow>
        <HowRow label={t('copilot.how.tools')}>
          <ToolList tools={tools} clinical={a.intent === 'clinical'} />
        </HowRow>
        <HowRow label={t('copilot.how.guard')}>
          <GuardResult a={a} />
        </HowRow>
        <HowRow label={t('copilot.how.ai')}>
          <p>{aiOutcome(a, t)}</p>
        </HowRow>
        <HowRow label={t('copilot.how.context')}>
          <p className="text-muted">
            {t('copilot.how.contextValue', {
              date: formatDate(a.sim_date, i18n.language),
              run: a.run_id ?? '—',
              ms: formatNumber(a.ms, 1),
              data: a.data,
            })}
          </p>
        </HowRow>
      </div>
    </details>
  )
}

function AnswerView({
  x,
  a,
  latest,
  busy,
  currentSimDate,
  onAsk,
  onNavigate,
}: {
  x: Exchange
  a: CopilotAnswer
  latest: boolean
  busy: boolean
  currentSimDate?: string
  onAsk: (q: string) => void
  onNavigate: () => void
}) {
  const { t, i18n } = useTranslation()
  const intentLabel = useIntentLabel()
  const ta = a.lang === 'ta'
  const clinical = a.intent === 'clinical'
  const denied = a.tools_used.some((c) => !!c.denied)
  const closeCall = isCloseCall(a)
  const ambiguous = a.entities.ambiguous.length > 0 && a.cards.length === 0
  const stale = !!currentSimDate && !!a.sim_date && a.sim_date !== currentSimDate
  // Close call: the runner-up reading ("Did you mean") sits right under its note; the rest are "Ask next".
  const next = closeCall ? a.suggestions.slice(1) : a.suggestions
  return (
    <>
      <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
        <span className="font-semibold text-ink">{t('copilot.medrelay')}</span>
        <Badge tone="outline" title={t(`copilot.methodHint.${a.method}`)}>
          {t(`copilot.method.${a.method}`)}
        </Badge>
        <Badge tone="neutral">{intentLabel(a.intent)}</Badge>
        {a.sim_date && (
          <span className="ml-auto text-[11px] text-subtle">
            {t('copilot.simulated', { date: formatDate(a.sim_date, i18n.language) })}
          </span>
        )}
      </div>
      <p className="sr-only">{t('copilot.answered')}:</p>
      <p
        lang={a.lang}
        className={cn('mt-1.5 text-sm whitespace-pre-line text-ink', ta ? 'leading-[1.7]' : 'leading-6')}
      >
        {a.text}
      </p>
      {clinical && <Note icon={ShieldAlert}>{t('copilot.clinicalNote')}</Note>}
      {denied && <Note icon={Lock}>{t('copilot.deniedNote')}</Note>}
      {closeCall && (
        <Note icon={Split}>
          {t('copilot.closeCall', { intent: intentLabel(a.intent), conf: a.confidence.toFixed(2) })}
        </Note>
      )}
      {closeCall && latest && (
        <div className="mt-2">
          <QuestionChip
            q={a.suggestions[0]}
            lang={a.lang}
            prefix={t('copilot.didYouMean')}
            disabled={busy}
            onAsk={onAsk}
          />
        </div>
      )}
      {stale && (
        <Note icon={History}>
          <p>
            {t('copilot.stale', {
              date: formatDate(a.sim_date, i18n.language),
              now: formatDate(currentSimDate, i18n.language),
            })}
          </p>
          <Button
            variant="ghost"
            size="sm"
            className="-ml-2 min-h-11 text-brand-ink"
            disabled={busy}
            onClick={() => onAsk(x.question)}
          >
            <RotateCcw className="size-4" aria-hidden />
            {t('copilot.askAgain')}
          </Button>
        </Note>
      )}
      {a.cards.length > 0 && (
        <ul aria-label={t('copilot.cards')} className="mt-3 space-y-2">
          {a.cards.map((c, i) => (
            <AnswerCard key={i} card={c} lang={a.lang} onNavigate={onNavigate} />
          ))}
        </ul>
      )}
      <HowIAnswered a={a} />
      {latest && next.length > 0 && (
        <div className="mt-3">
          <p className="text-[11px] font-semibold tracking-wider text-subtle uppercase">
            {ambiguous ? t('copilot.whichOne') : t('copilot.next')}
          </p>
          <ul className="mt-1.5 space-y-1.5">
            {next.map((s, i) => (
              <li key={`${i}-${s}`}>
                <QuestionChip q={s} lang={a.lang} disabled={busy} onAsk={onAsk} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  )
}

export function ExchangeView({
  x,
  latest,
  busy,
  fresh,
  currentSimDate,
  onAsk,
  onRetry,
  onNavigate,
}: {
  x: Exchange
  latest: boolean
  busy: boolean
  fresh?: boolean
  currentSimDate?: string
  onAsk: (q: string) => void
  onRetry: (x: Exchange) => void
  onNavigate: () => void
}) {
  const { t } = useTranslation()
  const errorText =
    x.error === 'interrupted' ? t('copilot.interrupted') : x.error === 'badAnswer' ? t('copilot.badAnswer') : x.error
  return (
    <li data-exchange={x.id} className="scroll-mt-3">
      <div className="flex justify-end">
        <p className="max-w-[85%] rounded-2xl rounded-br-md bg-surface-2 px-3 py-2 text-sm leading-6 break-words text-ink">
          <span className="sr-only">{t('copilot.youAsked')}: </span>
          <span lang={x.lang}>{x.question}</span>
        </p>
      </div>
      <div className={cn('mt-2 border-l-2 border-line pl-3', fresh && x.status === 'done' && 'animate-fade-in')}>
        {x.status === 'pending' && (
          <div className="py-1">
            <SkeletonText lines={3} />
            <p className="mt-2 text-xs text-muted">{t('copilot.thinking')}</p>
          </div>
        )}
        {x.status === 'error' && (
          <div className="rounded-lg border border-line bg-surface-2 p-3 text-sm">
            <p className="flex items-center gap-2 font-medium text-ink">
              <TriangleAlert className="size-4 shrink-0 text-muted" aria-hidden />
              {t('copilot.error')}
            </p>
            {errorText && <p className="mt-1 break-words text-muted">{errorText}</p>}
            <Button variant="outline" className="mt-2" disabled={busy} onClick={() => onRetry(x)}>
              <RotateCcw className="size-4" aria-hidden />
              {t('common.retry')}
            </Button>
          </div>
        )}
        {x.status === 'done' && x.answer && (
          <AnswerView
            x={x}
            a={x.answer}
            latest={latest}
            busy={busy}
            currentSimDate={currentSimDate}
            onAsk={onAsk}
            onNavigate={onNavigate}
          />
        )}
      </div>
    </li>
  )
}
