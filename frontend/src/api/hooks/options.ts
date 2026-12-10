// Options every query hook accepts, and the shared helpers that turn them into TanStack Query options.
import { keepPreviousData } from '@tanstack/react-query'

/** Options every query hook accepts. `keepPrevious` keeps showing old data while new filters load. */
export type QueryOpts = {
  enabled?: boolean
  staleTime?: number
  gcTime?: number
  refetchInterval?: number | false
  retry?: boolean | number
  keepPrevious?: boolean
}

/** Maps QueryOpts, plus an extra `condition` for enabling the query, to TanStack Query options. */
export function queryDefaults(opts: QueryOpts | undefined, condition = true) {
  const { keepPrevious, enabled, ...rest } = opts ?? {}
  return {
    ...rest,
    enabled: condition && (enabled ?? true),
    ...(keepPrevious ? { placeholderData: keepPreviousData } : {}),
  }
}

/** True for a usable numeric id (not undefined, null or NaN). */
export const isId = (v: number | undefined | null): v is number => typeof v === 'number' && Number.isFinite(v)
