// System: health, engine runs, recompute, and the engine parameters (settings).
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../client'
import type { EngineRun, HealthOut, SettingsIn, SettingsOut } from '../types'
import { queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'
import { invalidateAll, PARAM_DOMAINS } from './invalidation'

export const useHealth = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.health(), queryFn: () => api.get<HealthOut>('/health'), ...queryDefaults(opts) })

export const useEngineRuns = (limit = 20, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.engineRuns(limit),
    queryFn: () => api.get<EngineRun[]>('/engine/runs', { limit }),
    ...queryDefaults(opts),
  })

export function useRecompute() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: ['engine', 'recompute'],
    mutationFn: () => api.post<EngineRun>('/engine/recompute'),
    onSuccess: () => invalidateAll(qc),
  })
}

export const useSettings = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.settings(), queryFn: () => api.get<SettingsOut>('/settings'), ...queryDefaults(opts) })

/** PUT /settings with a partial params record, e.g. { officer_approval_threshold_inr: 50000 }. */
export function useUpdateSettings() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (params: SettingsIn) => api.put<SettingsOut>('/settings', params),
    onSuccess: (data) => {
      qc.setQueryData(qk.settings(), data)
      return Promise.all(PARAM_DOMAINS.map((d) => qc.invalidateQueries({ queryKey: [d] })))
    },
  })
}
