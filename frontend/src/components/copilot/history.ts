// Copilot conversation history: a short in-session log of questions and answers that survives closing the drawer, the
// panel's re-mount for each new question (key = nonce) and page reloads in the same tab (sessionStorage).
// - Owner-scoped: every exchange belongs to the signed-in identity; a different user (demo quick-switch, logout) never
//   sees it (cleared on identity change, and ignored when the owner key differs).
// - Capped at MAX_EXCHANGES (oldest dropped). An exchange left 'pending' by a reload becomes 'error' (interrupted).
// - Answers are snapshots: each keeps its sim_date so the panel can label it when the simulation has moved on.
// Shape: { owner, items: Exchange[], langChoice, lastNonce, ensureOwner, start, resolve, fail, retrying, clear,
//          setLang, markNonce }. Also exports normalizeAnswer (validates an API response before it is stored).
import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'
import type { CopilotAnswer, CopilotCard, CopilotLang, CopilotToolCall } from '@/api/types'
import { onIdentityChange } from '@/stores/auth'

export const MAX_EXCHANGES = 8

export type Exchange = {
  id: string
  question: string
  lang: CopilotLang
  status: 'pending' | 'done' | 'error'
  answer?: CopilotAnswer
  /** Error message (API detail) or one of the sentinel keys 'interrupted' | 'badAnswer'. */
  error?: string
}

type HistoryState = {
  owner: string | null
  items: Exchange[]
  /** The answer language the user picked in the panel (null = follow the UI language). */
  langChoice: CopilotLang | null
  /** The copilot store's nonce whose initialQuestion was already asked (avoids asking twice on a re-mount). */
  lastNonce: number | null
  ensureOwner: (owner: string) => void
  start: (owner: string, question: string, lang: CopilotLang) => string
  resolve: (id: string, answer: CopilotAnswer) => void
  fail: (id: string, error: string) => void
  retrying: (id: string) => void
  clear: () => void
  setLang: (lang: CopilotLang) => void
  markNonce: (nonce: number) => void
}

let seq = 0
const newId = () => `q${Date.now().toString(36)}${(seq++).toString(36)}`

export const useCopilotHistory = create<HistoryState>()(
  persist(
    (set, get) => ({
      owner: null,
      items: [],
      langChoice: null,
      lastNonce: null,
      ensureOwner: (owner) => {
        if (get().owner !== owner) set({ owner, items: [] })
      },
      start: (owner, question, lang) => {
        const id = newId()
        const base = get().owner === owner ? get().items : []
        const items = [...base, { id, question, lang, status: 'pending' as const }].slice(-MAX_EXCHANGES)
        set({ owner, items })
        return id
      },
      resolve: (id, answer) =>
        set((s) => ({
          items: s.items.map((x) => (x.id === id ? { ...x, status: 'done', answer, error: undefined } : x)),
        })),
      fail: (id, error) =>
        set((s) => ({
          items: s.items.map((x) => (x.id === id ? { ...x, status: 'error', error, answer: undefined } : x)),
        })),
      retrying: (id) =>
        set((s) => ({ items: s.items.map((x) => (x.id === id ? { ...x, status: 'pending', error: undefined } : x)) })),
      clear: () => set({ items: [] }),
      setLang: (lang) => set({ langChoice: lang }),
      markNonce: (nonce) => set({ lastNonce: nonce }),
    }),
    {
      name: 'mr-copilot',
      storage: createJSONStorage(() => sessionStorage),
      partialize: (s) => ({ owner: s.owner, items: s.items, langChoice: s.langChoice }),
      // A request cannot survive a reload: show it as interrupted (with "Try again") instead of a spinner forever.
      merge: (persisted, current) => {
        const p = (persisted ?? {}) as Partial<HistoryState>
        const items = Array.isArray(p.items)
          ? p.items
              .filter((x): x is Exchange => !!x && typeof x.id === 'string' && typeof x.question === 'string')
              .map((x) => (x.status === 'pending' ? { ...x, status: 'error' as const, error: 'interrupted' } : x))
              .slice(-MAX_EXCHANGES)
          : []
        return {
          ...current,
          owner: typeof p.owner === 'string' ? p.owner : null,
          items,
          langChoice: p.langChoice === 'en' || p.langChoice === 'ta' ? p.langChoice : null,
        }
      },
    },
  ),
)

// Another identity must never see this conversation (demo quick-switch, logout, login as someone else).
onIdentityChange(() => useCopilotHistory.setState({ owner: null, items: [], lastNonce: null }))

const arr = <T>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : [])

/**
 * Validates and normalises a POST /copilot/ask response (lists default to [], entities/guard/llm to empty shapes).
 * Returns null when it is not an answer at all (e.g. an HTML error page or a list), so the panel shows an error state
 * instead of crashing.
 */
export function normalizeAnswer(raw: unknown): CopilotAnswer | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  const a = raw as Partial<CopilotAnswer> & Record<string, unknown>
  if (typeof a.text !== 'string') return null
  const ent = (a.entities && typeof a.entities === 'object' ? a.entities : {}) as Partial<CopilotAnswer['entities']>
  const guard = (a.guard && typeof a.guard === 'object' ? a.guard : {}) as Partial<CopilotAnswer['guard']>
  const llm = (a.llm && typeof a.llm === 'object' ? a.llm : { attempted: false }) as CopilotAnswer['llm']
  return {
    question: typeof a.question === 'string' ? a.question : '',
    lang: a.lang === 'ta' ? 'ta' : 'en',
    intent: typeof a.intent === 'string' ? a.intent : 'help',
    confidence: typeof a.confidence === 'number' ? a.confidence : 0,
    alternatives: arr(a.alternatives),
    entities: {
      facilities: arr(ent.facilities),
      medicines: arr(ent.medicines),
      ambiguous: arr(ent.ambiguous),
      level: ent.level ?? null,
      horizon_days: ent.horizon_days ?? null,
      budget_inr: ent.budget_inr ?? null,
      statuses: Array.isArray(ent.statuses) ? ent.statuses : null,
      ids: ent.ids && typeof ent.ids === 'object' ? ent.ids : {},
      own_facility: !!ent.own_facility,
    },
    method: a.method === 'LLM' ? 'LLM' : 'RULES',
    text: a.text,
    cards: arr<CopilotCard>(a.cards).filter((c) => !!c && typeof c === 'object' && typeof c.title === 'string'),
    tools_used: arr<CopilotToolCall>(a.tools_used).filter(
      (c) => !!c && typeof c === 'object' && typeof c.name === 'string',
    ),
    suggestions: arr<unknown>(a.suggestions).filter((s): s is string => typeof s === 'string' && s.trim() !== ''),
    guard: { ok: guard.ok !== false, numbers: arr(guard.numbers), unknown: arr(guard.unknown) },
    llm,
    sim_date: typeof a.sim_date === 'string' ? a.sim_date : '',
    run_id: typeof a.run_id === 'string' ? a.run_id : null,
    data: typeof a.data === 'string' ? a.data : 'SIMULATED',
    ms: typeof a.ms === 'number' ? a.ms : 0,
  }
}
