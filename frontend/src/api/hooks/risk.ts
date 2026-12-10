// Stockout risk and expiry.
import { useQuery } from '@tanstack/react-query'
import { api } from '../client'
import type { ExpiryFilters, ExpiryOut, RiskFilters, RiskRow } from '../types'
import { queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'

export const useRisks = (filters: RiskFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.risks(filters),
    queryFn: () => api.get<RiskRow[]>('/risks', filters),
    ...queryDefaults(opts),
  })

export const useExpiry = (filters: ExpiryFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.expiry(filters),
    queryFn: () => api.get<ExpiryOut>('/expiry', { horizon: 90, ...filters }),
    ...queryDefaults(opts),
  })
