// Insights: the UI language for generated text, explanations, briefings, alerts, and the dashboard.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../client'
import type { AlertFilters, AlertOut, BriefingOut, DashboardOut, ExplanationOut, Lang, SubjectType } from '../types'
import { queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'

/** Current UI language for explanation/briefing requests (the UI ships EN + TA). */
export function useLang(): Lang {
  const { i18n } = useTranslation()
  const l = (i18n.resolvedLanguage || i18n.language || 'en').slice(0, 2)
  return l === 'ta' || l === 'hi' ? l : 'en'
}

/** Explanation in the current UI language (pass `lang` to override). */
export function useExplanation(
  subjectType: SubjectType | undefined,
  subjectId: string | number | undefined | null,
  lang?: Lang,
  opts?: QueryOpts,
) {
  const uiLang = useLang()
  const l = lang ?? uiLang
  const ready = !!subjectType && subjectId !== undefined && subjectId !== null && subjectId !== ''
  return useQuery({
    queryKey: qk.explanation(subjectType ?? 'risk', subjectId ?? '', l),
    queryFn: () =>
      api.get<ExplanationOut>(`/explanations/${subjectType}/${encodeURIComponent(String(subjectId))}`, { lang: l }),
    staleTime: 5 * 60_000,
    ...queryDefaults(opts, ready),
  })
}

/** Daily AI briefing in the current UI language (perm briefing:read). */
export function useBriefing(lang?: Lang, opts?: QueryOpts) {
  const uiLang = useLang()
  const l = lang ?? uiLang
  return useQuery({
    queryKey: qk.briefing(l),
    queryFn: () => api.get<BriefingOut>('/briefing', { lang: l }),
    ...queryDefaults(opts),
  })
}

export const useAlerts = (filters: AlertFilters = { limit: 50 }, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.alerts(filters),
    queryFn: () => api.get<AlertOut[]>('/alerts', filters),
    refetchInterval: 60_000,
    ...queryDefaults(opts),
  })

export function useMarkAlertRead() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.post<AlertOut>(`/alerts/${id}/read`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['alerts'] }),
  })
}

export const useDashboardSummary = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.dashboard(),
    queryFn: () => api.get<DashboardOut>('/dashboard/summary'),
    ...queryDefaults(opts),
  })
