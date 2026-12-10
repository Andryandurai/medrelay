// Data quality: issues and the per-facility summary.
import { useQuery } from '@tanstack/react-query'
import { api } from '../client'
import type { QualityFilters, QualityIssue, QualitySummary } from '../types'
import { queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'

/** GET /quality/issues?severity=&facility_id=&kind=&limit= (severity may be a comma list). */
export const useQualityIssues = (filters: QualityFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.qualityIssues(filters),
    queryFn: () => api.get<QualityIssue[]>('/quality/issues', filters),
    ...queryDefaults(opts),
  })

/** GET /quality/summary: counts + per-facility trust scores (lowest first) and the formula text. */
export const useQualitySummary = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.qualitySummary(),
    queryFn: () => api.get<QualitySummary>('/quality/summary'),
    ...queryDefaults(opts),
  })
