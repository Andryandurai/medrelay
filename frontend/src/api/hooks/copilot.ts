// Copilot: answer language, questions, and examples.
import { useMutation, useQuery } from '@tanstack/react-query'
import { api } from '../client'
import type { CopilotAnswer, CopilotAskIn, CopilotExamples, CopilotLang } from '../types'
import { queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'
import { useLang } from './insights'

/** Copilot language: the UI language (en | ta); anything else falls back to en. */
export function useCopilotLang(): CopilotLang {
  return useLang() === 'ta' ? 'ta' : 'en'
}

/** mutate({ question, lang }): POST /copilot/ask (read-only, RBAC-scoped; question 1..500 characters). */
export function useCopilotAsk() {
  return useMutation({
    mutationKey: ['copilot', 'ask'],
    mutationFn: (body: CopilotAskIn) => api.post<CopilotAnswer>('/copilot/ask', body),
  })
}

/** GET /copilot/examples?lang=: role examples + "from your data" questions (defaults to the UI language). */
export function useCopilotExamples(lang?: CopilotLang, opts?: QueryOpts) {
  const ui = useCopilotLang()
  const l = lang ?? ui
  return useQuery({
    queryKey: qk.copilotExamples(l),
    queryFn: () => api.get<CopilotExamples>('/copilot/examples', { lang: l }),
    staleTime: 5 * 60_000,
    ...queryDefaults(opts),
  })
}
