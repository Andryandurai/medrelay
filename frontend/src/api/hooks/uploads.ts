// CSV uploads: validate, apply, list, detail, and the validator evaluation.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, isApiError } from '../client'
import type { UploadApplyOut, UploadEvaluation, UploadKind, UploadOut, UploadReport, UploadsFilters } from '../types'
import { isId, queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'
import { invalidateAll } from './invalidation'

/**
 * mutate({ kind, file }): POST /uploads/{kind} (perm upload:manage) = validation only (dry run). Returns the full
 * report (rows, by_code, applicable). Nothing changes in stock until useApplyUpload.
 */
export function useUploadFile() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: ['uploads', 'validate'],
    mutationFn: ({ kind, file }: { kind: UploadKind; file: File | Blob }) => {
      const form = new FormData()
      form.append('file', file, file instanceof File ? file.name : `${kind}.csv`)
      return api.postForm<UploadReport>(`/uploads/${kind}`, form)
    },
    onSuccess: (report) => {
      qc.setQueryData(qk.upload(report.id), report)
      return Promise.all(['uploads', 'audit'].map((d) => qc.invalidateQueries({ queryKey: [d] })))
    },
  })
}

/**
 * mutate({ id, recompute? }): POST /uploads/{id}/apply (perm upload:manage). Success invalidates EVERYTHING (stock
 * moved; with recompute the engines ran). A 409 ("already applied or being applied", or data changed since
 * validation) refreshes the uploads instead, so the page can show the new status; the error is still thrown.
 * mutationKey starts with 'engine' so the top bar's "Engines running" bar shows while it runs.
 */
export function useApplyUpload() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: ['engine', 'upload-apply'],
    mutationFn: ({ id, recompute = false }: { id: number; recompute?: boolean }) =>
      api.post<UploadApplyOut>(`/uploads/${id}/apply`, undefined, { recompute }),
    onSuccess: () => invalidateAll(qc),
    onError: (e) => {
      if (isApiError(e) && e.status === 409) return qc.invalidateQueries({ queryKey: ['uploads'] })
      return undefined
    },
  })
}

/** GET /uploads?limit=&kind= (upload:manage or audit:read): newest first. */
export const useUploads = (filters: UploadsFilters = { limit: 50 }, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.uploads(filters),
    queryFn: () => api.get<UploadOut[]>('/uploads', filters),
    ...queryDefaults(opts),
  })

/** GET /uploads/{id}: the full report. */
export const useUpload = (id: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.upload(id ?? -1),
    queryFn: () => api.get<UploadReport>(`/uploads/${id}`),
    ...queryDefaults(opts, isId(id)),
  })

/** GET /uploads/evaluation: validator error-injection results + outlier threshold sweep (deterministic per sim date). */
export const useUploadEvaluation = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.uploadEvaluation(),
    queryFn: () => api.get<UploadEvaluation>('/uploads/evaluation'),
    staleTime: 10 * 60_000,
    ...queryDefaults(opts),
  })
