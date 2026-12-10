// Provenance (/trace): the run, inputs, parameters, and steps behind a number.
import { useQuery } from '@tanstack/react-query'
import { api } from '../client'
import type { TraceOut, TraceSubjectType } from '../types'
import { queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'

/**
 * GET /trace/{subject_type}/{subject_id}: which run, inputs, parameters and steps produced a number.
 * subject_type risk | proposal | expiry | suggestion (ids from their lists) | forecast (id "facility_id:medicine_id").
 * Usually rendered by <TraceButton/> / <TraceDrawer/> (components/trace), which fetch only when opened.
 */
export const useTrace = (
  subjectType: TraceSubjectType | undefined,
  subjectId: string | number | undefined | null,
  opts?: QueryOpts,
) =>
  useQuery({
    queryKey: qk.trace(subjectType ?? 'risk', String(subjectId ?? '')),
    queryFn: () => api.get<TraceOut>(`/trace/${subjectType}/${encodeURIComponent(String(subjectId))}`),
    ...queryDefaults(opts, !!subjectType && subjectId !== undefined && subjectId !== null && subjectId !== ''),
  })
