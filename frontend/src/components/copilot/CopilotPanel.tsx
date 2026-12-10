// CopilotPanel: "Ask MedRelay", a calm chat-like panel inside the right-side Drawer (CopilotHost in
// CopilotLauncher.tsx lazy-loads it; the drawer already shows the title and a close button, and its body scrolls).
// Contract (shared step): props { initialQuestion?, onClose }; `export function CopilotPanel` AND a default export.
// The host re-mounts the panel for each new question (key = nonce): initialQuestion is asked once per nonce.
//
// What it shows (every value from the API):
// - a scope note (read-only, scoped to the signed-in role, clinical questions refused, questions logged) and
//   "Method notes" (how it works, the documented offline accuracy incl. the weak blind-paraphrase result, the clinical
//   detector's gaps, the guard's limits, no conversation memory, AI phrasing on/off from GET /sim/state);
// - with no conversation yet: suggested questions from GET /copilot/examples for the caller's role, in the answer
//   language ("Try asking" + "From your data");
// - the conversation (components/copilot/history.ts: short, in-session, owner-scoped): question, answer text + cards
//   with links (a link closes the drawer and navigates), "How I answered" and follow-up chips (ExchangeView.tsx);
// - a sticky composer: answer-language radio group (EN | தமிழ்; defaults to the UI language), a 500-character
//   question box (Tamil IME safe: Enter while composing never sends), Ask (disabled while waiting).
// Accessibility: focus goes to the question box on open and after a chip, retry or clear; an sr-only live region
// announces "Looking it up…" and then the answer text; native <details> disclosures; 44 px targets.
// Motion: only the answer fade-in (ExchangeView) and the skeleton shimmer; scrolling is instant under reduced motion.
import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronRight, Eraser, Info, SendHorizontal, ShieldCheck } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { useCopilotAsk, useCopilotExamples, useCopilotLang, useSimState } from '@/api/hooks'
import type { CopilotLang } from '@/api/types'
import { useAuth } from '@/stores/auth'
import { useCopilot } from '@/stores/copilot'
import { formatDate, formatPercent } from '@/lib/format'
import { cn, prefersReducedMotion } from '@/lib/utils'
import { Button } from '../ui/button'
import { Input } from '../ui/input'
import { SkeletonText } from '../ui/skeleton'
import './i18n'
import { COPILOT_EVAL } from './evaluation'
import { ExchangeView, QuestionChip } from './ExchangeView'
import { MAX_EXCHANGES, normalizeAnswer, useCopilotHistory, type Exchange } from './history'

export type CopilotPanelProps = { initialQuestion?: string; onClose: () => void }

/** Same limit as the API (POST /copilot/ask: question 1..500 characters). */
export const MAX_QUESTION_CHARS = 500
const EMPTY: Exchange[] = []
const isText = (v: unknown): v is string => typeof v === 'string' && v.trim() !== ''

function LangToggle({ value, onChange }: { value: CopilotLang; onChange: (l: CopilotLang) => void }) {
  const { t } = useTranslation()
  const labelId = useId()
  const refs = useRef<(HTMLButtonElement | null)[]>([])
  const opts: { code: CopilotLang; label: string }[] = [
    { code: 'en', label: 'EN' },
    { code: 'ta', label: 'தமிழ்' },
  ]
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const keys = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End']
    if (!keys.includes(e.key)) return
    e.preventDefault()
    const target: CopilotLang = e.key === 'Home' ? 'en' : e.key === 'End' ? 'ta' : value === 'en' ? 'ta' : 'en'
    onChange(target)
    refs.current[target === 'en' ? 0 : 1]?.focus()
  }
  return (
    <div className="flex items-center gap-2">
      <span id={labelId} className="text-xs text-muted">
        {t('copilot.answerLang')}
      </span>
      {/* role="radio", not buttons: E2E finds the top-bar language buttons by the names "English" / "தமிழ்". */}
      {/* eslint-disable-next-line jsx-a11y/interactive-supports-focus -- focus sits on the radios inside (roving tabindex); their arrow keys bubble to onKey */}
      <div
        role="radiogroup"
        aria-labelledby={labelId}
        onKeyDown={onKey}
        className="inline-flex items-center gap-0.5 rounded-lg border border-line bg-surface-2 p-0.5"
      >
        {opts.map((o, i) => {
          const on = value === o.code
          return (
            <button
              key={o.code}
              ref={(el) => {
                refs.current[i] = el
              }}
              type="button"
              role="radio"
              aria-checked={on}
              tabIndex={on ? 0 : -1}
              lang={o.code}
              onClick={() => onChange(o.code)}
              className={cn(
                'min-h-10 min-w-11 rounded-md px-2.5 text-sm font-medium transition-colors duration-150 ease-out pointer-coarse:min-h-11',
                on ? 'bg-brand-soft text-brand-ink' : 'text-muted hover:text-ink',
              )}
            >
              {o.label}
            </button>
          )
        })}
      </div>
    </div>
  )
}

function ScopeNote() {
  const { t } = useTranslation()
  const user = useAuth((s) => s.user)
  const scope =
    user?.scope === 'FACILITY' && user.facility_name
      ? t('copilot.scopeFacility', { facility: user.facility_name })
      : t('copilot.scopeNetwork', { title: user?.title || user?.role || '' })
  return (
    <div className="flex items-start gap-2.5 rounded-lg border border-line bg-surface-2 px-3 py-2.5 text-xs leading-5 text-muted">
      <ShieldCheck className="mt-0.5 size-4 shrink-0 text-subtle" aria-hidden />
      <p>
        {scope} {t('copilot.clinicalRule')} {t('copilot.readOnly')}
      </p>
    </div>
  )
}

function CopilotMethodNotes() {
  const { t, i18n } = useTranslation()
  const sim = useSimState()
  const llm = sim.data?.llm_enabled
  const e = COPILOT_EVAL
  return (
    <details className="group rounded-lg border border-line">
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 rounded-lg px-3 text-sm font-medium select-none hover:bg-surface-2 [&::-webkit-details-marker]:hidden">
        <Info className="size-4 shrink-0 text-subtle" aria-hidden />
        <span>{t('copilot.methodNotes')}</span>
        <ChevronRight
          className="ml-auto size-4 shrink-0 text-subtle transition-transform duration-150 group-open:rotate-90"
          aria-hidden
        />
      </summary>
      <div className="border-t border-line px-3 py-3 text-xs leading-5 text-muted">
        <ul className="list-disc space-y-2 pl-4">
          <li>{t('copilot.notes.how')}</li>
          <li>
            {t('copilot.notes.accuracy', {
              date: formatDate(e.date, i18n.language),
              nIn: e.inDistribution.n,
              inAcc: formatPercent(e.inDistribution.intentAccuracy, 1),
              nBlind: e.blind.n,
              blindAcc: formatPercent(e.blind.intentAccuracy, 1),
              blindOk: e.blind.correct,
            })}
          </li>
          <li>{t('copilot.notes.clinical', { refused: e.clinicalBlind.refused, n: e.clinicalBlind.n })}</li>
          <li>{t('copilot.notes.guard')}</li>
          <li>{t('copilot.notes.memory')}</li>
          {typeof llm === 'boolean' && <li>{llm ? t('copilot.notes.aiOn') : t('copilot.notes.aiOff')}</li>}
        </ul>
        <p className="mt-2 text-[11px] text-subtle">{t('copilot.notes.source')}</p>
      </div>
    </details>
  )
}

function Examples({ lang, busy, onAsk }: { lang: CopilotLang; busy: boolean; onAsk: (q: string) => void }) {
  const { t } = useTranslation()
  const q = useCopilotExamples(lang)
  const tryId = useId()
  const dataId = useId()
  const examples = Array.isArray(q.data?.examples) ? q.data.examples.filter(isText) : []
  const fromData = Array.isArray(q.data?.from_your_data) ? q.data.from_your_data.filter(isText) : []
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink">{t('copilot.intro')}</p>
      {q.isPending ? (
        <div>
          <SkeletonText lines={4} />
          <span className="sr-only">{t('common.loading')}</span>
        </div>
      ) : q.isError ? (
        <p className="text-sm text-muted">{t('copilot.examplesError')}</p>
      ) : (
        <>
          {examples.length > 0 && (
            <section aria-labelledby={tryId}>
              <h3 id={tryId} className="text-[11px] font-semibold tracking-wider text-subtle uppercase">
                {t('copilot.tryTitle')}
              </h3>
              <ul className="mt-1.5 space-y-1.5">
                {examples.map((s, i) => (
                  <li key={`${i}-${s}`}>
                    <QuestionChip q={s} lang={lang} disabled={busy} onAsk={onAsk} />
                  </li>
                ))}
              </ul>
            </section>
          )}
          {fromData.length > 0 && (
            <section aria-labelledby={dataId}>
              <h3 id={dataId} className="text-[11px] font-semibold tracking-wider text-subtle uppercase">
                {t('copilot.fromData')}
              </h3>
              <p className="mt-0.5 text-xs text-muted">{t('copilot.fromDataHint')}</p>
              <ul className="mt-1.5 space-y-1.5">
                {fromData.map((s, i) => (
                  <li key={`${i}-${s}`}>
                    <QuestionChip q={s} lang={lang} disabled={busy} onAsk={onAsk} />
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  )
}

export function CopilotPanel({ initialQuestion, onClose }: CopilotPanelProps) {
  const { t } = useTranslation()
  const user = useAuth((s) => s.user)
  const ownerKey = user ? `${user.id}:${user.email}` : 'anonymous'
  const uiLang = useCopilotLang()
  const langChoice = useCopilotHistory((s) => s.langChoice)
  const lang: CopilotLang = langChoice ?? uiLang
  const owner = useCopilotHistory((s) => s.owner)
  const storeItems = useCopilotHistory((s) => s.items)
  const items = owner === ownerKey ? storeItems : EMPTY
  const busy = items.some((x) => x.status === 'pending')
  const sim = useSimState()
  const { mutateAsync } = useCopilotAsk()
  const [text, setText] = useState('')
  const [fresh, setFresh] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLOListElement>(null)
  const inputId = useId()
  const hintId = useId()
  const counterId = useId()

  useEffect(() => {
    useCopilotHistory.getState().ensureOwner(ownerKey)
  }, [ownerKey])

  // The request outlives the panel (closing the drawer does not cancel it): results go to the history store.
  const run = useCallback(
    async (id: string, question: string, l: CopilotLang) => {
      try {
        const answer = normalizeAnswer(await mutateAsync({ question, lang: l }))
        if (!answer) {
          useCopilotHistory.getState().fail(id, 'badAnswer')
          return
        }
        useCopilotHistory.getState().resolve(id, answer)
        setFresh(id)
      } catch (e) {
        useCopilotHistory.getState().fail(id, errorMessage(e))
      }
    },
    [mutateAsync],
  )

  const askQuestion = useCallback(
    (q: string) => {
      const question = q.trim().slice(0, MAX_QUESTION_CHARS)
      if (!question) return
      const id = useCopilotHistory.getState().start(ownerKey, question, lang)
      void run(id, question, lang)
    },
    [ownerKey, lang, run],
  )

  /** Chips (examples, suggestions, "Ask again"): ask, then keep the keyboard in the question box. */
  const askFromChip = useCallback(
    (q: string) => {
      askQuestion(q)
      inputRef.current?.focus({ preventScroll: true })
    },
    [askQuestion],
  )

  const retry = useCallback(
    (x: Exchange) => {
      useCopilotHistory.getState().retrying(x.id)
      void run(x.id, x.question, x.lang)
      inputRef.current?.focus({ preventScroll: true })
    },
    [run],
  )

  const clear = () => {
    useCopilotHistory.getState().clear()
    setFresh(null)
    inputRef.current?.focus({ preventScroll: true })
  }

  // Focus the question box once the lazy panel is in (the Drawer focused its close button before the chunk loaded).
  useEffect(() => {
    inputRef.current?.focus({ preventScroll: true })
  }, [])

  // initialQuestion (palette "Ask MedRelay: …", openWith(q)): ask it once per nonce, also across StrictMode re-runs
  // and Suspense re-mounts.
  const askedRef = useRef(false)
  useEffect(() => {
    if (askedRef.current) return
    askedRef.current = true
    if (!initialQuestion?.trim()) return
    const nonce = useCopilot.getState().nonce
    const h = useCopilotHistory.getState()
    if (h.lastNonce === nonce) return
    h.markNonce(nonce)
    askQuestion(initialQuestion)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once on mount by design (the host re-keys per question)
  }, [])

  // Keep the newest exchange in view: its question while waiting, the start of the answer when it arrives.
  const last = items[items.length - 1]
  const lastKey = last ? `${last.id}:${last.status}` : ''
  const firstScroll = useRef(true)
  useEffect(() => {
    if (!last) return
    const el = listRef.current?.querySelector<HTMLElement>(`[data-exchange="${last.id}"]`)
    const behavior: ScrollBehavior = firstScroll.current || prefersReducedMotion() ? 'auto' : 'smooth'
    firstScroll.current = false
    el?.scrollIntoView?.({ block: last.status === 'pending' ? 'nearest' : 'start', behavior })
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on the newest exchange and its status
  }, [lastKey])

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const q = text.trim()
    if (busy || !q) return
    askQuestion(q)
    setText('')
  }

  // Tamil (and other) IMEs: Enter that commits a composition must not send the question.
  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' && (e.nativeEvent.isComposing || e.keyCode === 229)) e.preventDefault()
  }

  const near = text.length > MAX_QUESTION_CHARS - 100
  const answerLang = last?.status === 'done' ? last.answer?.lang : undefined

  return (
    <div className="flex min-h-full flex-col">
      <div className="flex-1 space-y-4 p-4">
        <ScopeNote />
        <CopilotMethodNotes />
        {items.length === 0 ? (
          <Examples lang={lang} busy={busy} onAsk={askFromChip} />
        ) : (
          <section aria-label={t('copilot.conversation')}>
            <div className="mb-3 flex items-center justify-between gap-2">
              <p className="text-xs text-subtle">{t('copilot.kept', { max: MAX_EXCHANGES })}</p>
              <Button variant="ghost" size="sm" className="min-h-11 shrink-0 text-muted" onClick={clear}>
                <Eraser className="size-4" aria-hidden />
                {t('copilot.clear')}
              </Button>
            </div>
            <ol ref={listRef} aria-busy={busy || undefined} className="space-y-6">
              {items.map((x, i) => (
                <ExchangeView
                  key={x.id}
                  x={x}
                  latest={i === items.length - 1}
                  busy={busy}
                  fresh={x.id === fresh}
                  currentSimDate={sim.data?.current_sim_date}
                  onAsk={askFromChip}
                  onRetry={retry}
                  onNavigate={onClose}
                />
              ))}
            </ol>
          </section>
        )}
      </div>

      <div role="status" aria-live="polite" className="sr-only">
        {!last ? null : last.status === 'pending' ? (
          t('copilot.thinking')
        ) : last.status === 'error' ? (
          t('copilot.error')
        ) : (
          <>
            {t('copilot.answered')}: <span lang={answerLang}>{last.answer?.text}</span>
          </>
        )}
      </div>

      <form
        onSubmit={onSubmit}
        className="sticky bottom-0 z-10 space-y-2 border-t border-line bg-surface px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <LangToggle value={lang} onChange={(l) => useCopilotHistory.getState().setLang(l)} />
          <p id={hintId} className="hidden text-xs text-subtle sm:block">
            {t('copilot.sendHint')}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label htmlFor={inputId} className="sr-only">
            {t('copilot.inputLabel')}
          </label>
          <Input
            ref={inputRef}
            id={inputId}
            value={text}
            onChange={(e) => setText(e.target.value.slice(0, MAX_QUESTION_CHARS))}
            onKeyDown={onKeyDown}
            maxLength={MAX_QUESTION_CHARS}
            lang={lang}
            placeholder={t('copilot.placeholder')}
            autoComplete="off"
            enterKeyHint="send"
            aria-describedby={near ? `${hintId} ${counterId}` : hintId}
            className={cn('flex-1', lang === 'ta' && 'leading-[1.7]')}
          />
          <Button
            type="submit"
            size="icon"
            disabled={busy || !text.trim()}
            aria-label={t('copilot.send')}
            title={t('copilot.send')}
          >
            <SendHorizontal className="size-5" aria-hidden />
          </Button>
        </div>
        {near && (
          <p id={counterId} className="text-right text-xs text-muted tabular-nums">
            {t('copilot.counter', { n: text.length, max: MAX_QUESTION_CHARS })}
          </p>
        )}
      </form>
    </div>
  )
}

export default CopilotPanel
