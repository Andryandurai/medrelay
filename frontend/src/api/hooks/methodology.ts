// Methodology: engine cards and data volumes.
import { useQuery } from '@tanstack/react-query'
import { api } from '../client'
import type { MethodologyOut } from '../types'
import { queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'

/** GET /methodology: nine engine cards (technique, formulas, assumptions, validation, live numbers) + data volumes. */
export const useMethodology = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.methodology(),
    queryFn: () => api.get<MethodologyOut>('/methodology'),
    staleTime: 5 * 60_000,
    ...queryDefaults(opts),
  })
