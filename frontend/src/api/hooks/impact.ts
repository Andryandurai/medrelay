// Impact replay and the what-if risk view.
import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { api } from '../client'
import type { ImpactOut, ImpactRunParams, WhatIfOut, WhatIfParams } from '../types'
import { isId, queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'

/** Normalises impact params: replications is explicit (1 = fast first view), sensitivity only when true. */
function impactQuery(p: ImpactRunParams) {
  return { days: p.days ?? 90, replications: p.replications, sensitivity: p.sensitivity ? true : undefined }
}

/**
 * POST /sim/impact (perm impact:run) as a mutation. mutate(90) = 90 days with replications=1 (fast first view);
 * mutate({ days: 90, replications: 20 }) for the uncertainty view (~7-45 s on the first call, then cached
 * server-side); add sensitivity: true for the tornado (~20-40 s).
 */
export function useRunImpact() {
  return useMutation({
    mutationKey: ['impact', 'run'],
    mutationFn: (arg: number | ImpactRunParams) => {
      const p: ImpactRunParams = typeof arg === 'number' ? { days: arg, replications: 1 } : arg
      return api.post<ImpactOut>('/sim/impact', undefined, impactQuery(p))
    },
  })
}

/**
 * POST /sim/impact as a cached query (key ['impact', days, replications, sensitivity]): the server caches by
 * (run, state, days, replications, sensitivity), so re-reading is cheap after the first call. Pass replications
 * explicitly. Never retried (a replay is heavy). Disabled when params is undefined.
 */
export const useImpact = (params: ImpactRunParams | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.impact(params?.days ?? 90, params?.replications ?? 1, !!params?.sensitivity),
    queryFn: () => api.post<ImpactOut>('/sim/impact', undefined, impactQuery(params as ImpactRunParams)),
    staleTime: 10 * 60_000,
    retry: false,
    ...queryDefaults(opts, !!params && Number.isFinite(params.replications)),
  })

/**
 * GET /whatif/risk (any role; pharmacists own facility only): baseline vs scenario for one series (~20 ms).
 * Keeps the previous result while sliders move. Disabled until facility_id and medicine_id are set.
 */
export const useWhatIfRisk = (params: WhatIfParams | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.whatIf(params ?? ({ facility_id: -1, medicine_id: -1 } as WhatIfParams)),
    queryFn: () => api.get<WhatIfOut>('/whatif/risk', params),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
    ...queryDefaults(opts, !!params && isId(params.facility_id) && isId(params.medicine_id)),
  })
