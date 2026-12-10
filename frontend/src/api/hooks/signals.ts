// Demand signals and the detector comparison.
import { useQuery } from '@tanstack/react-query'
import { api } from '../client'
import type { SignalRow, SignalsEvalOut, SignalsFilters } from '../types'
import { queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'

/** GET /signals?kind=&since=&limit=: latest run's SPIKE / OUTBREAK signals, newest first. */
export const useSignals = (filters: SignalsFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.signals(filters),
    queryFn: () => api.get<SignalRow[]>('/signals', filters),
    ...queryDefaults(opts),
  })

/** GET /signals/eval: detector comparison (scan, CUSUM, EWMA, rule + the stored union). Any role. */
export const useSignalsEval = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.signalsEval(),
    queryFn: () => api.get<SignalsEvalOut>('/signals/eval'),
    ...queryDefaults(opts),
  })
