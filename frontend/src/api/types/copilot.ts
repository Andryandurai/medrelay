// Copilot: questions, answers, cards, and examples.
import type { Role } from './common'

export type CopilotLang = 'en' | 'ta'
export type CopilotAskIn = { question: string; lang: CopilotLang }

export type CopilotCardType = 'risk' | 'proposal' | 'availability' | 'expiry' | 'procurement' | 'briefing'

export type CopilotCard = {
  type: CopilotCardType | string
  title: string
  fields: { label: string; value: string }[]
  /** In-app route, e.g. /medicine/2/3, /redistribution?proposal=3, /availability?medicine=3&near=2 */
  link: string | null
}

export type CopilotToolCall = {
  name: string
  args: Record<string, unknown>
  n_results: number
  ms: number
  denied?: 'scope' | 'permission' | string
}

export type CopilotEntityMatch = {
  id: number
  code: string
  name: string
  label: string | null
  match: string
  score: number
  role?: string | null
}

export type CopilotEntities = {
  facilities: CopilotEntityMatch[]
  medicines: CopilotEntityMatch[]
  ambiguous: unknown[]
  level: string | null
  horizon_days: number | null
  budget_inr: number | null
  statuses: string[] | null
  ids: Record<string, unknown>
  own_facility: boolean
}

export type CopilotAnswer = {
  question: string
  lang: CopilotLang
  intent: string
  confidence: number
  alternatives: { intent: string; confidence?: number; score?: number }[] | unknown[]
  entities: CopilotEntities
  method: 'RULES' | 'LLM'
  text: string
  cards: CopilotCard[]
  tools_used: CopilotToolCall[]
  suggestions: string[]
  guard: { ok: boolean; numbers: string[]; unknown: string[] }
  /** error 'clinical' = AI answer withheld (clinical content); rules answer shown. */
  llm: { attempted: boolean; error?: string | null } & Record<string, unknown>
  sim_date: string
  run_id: string | null
  data: 'SIMULATED' | string
  ms: number
}

export type CopilotExamples = {
  role: Role
  lang: CopilotLang
  examples: string[]
  from_your_data: string[]
  by_role: Partial<Record<Role, string[]>>
}
