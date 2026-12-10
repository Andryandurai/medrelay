// Audit log and the hash-chained audit trail: verification, chain entries, and checkpoints.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../client'
import type {
  AuditChainEntry,
  AuditCheckpointOut,
  AuditFilters,
  AuditOut,
  AuditReceipt,
  AuditVerifyOut,
} from '../types'
import { isId, queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'

/** Audit log (perm audit:read). */
export const useAudit = (filters: AuditFilters = { limit: 200 }, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.audit(filters),
    queryFn: () => api.get<AuditOut[]>('/audit', filters),
    ...queryDefaults(opts),
  })

/** GET /audit/verify (perm audit:read) as a query: chain status on page load. */
export const useAuditVerify = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.auditVerify(),
    queryFn: () => api.get<AuditVerifyOut>('/audit/verify'),
    ...queryDefaults(opts),
  })

/**
 * mutate() or mutate(receipt): GET /audit/verify[?head_id&head_hash&mac] on demand (the "Verify integrity" and
 * "Verify with receipt" buttons). A receipt-less result also refreshes useAuditVerify's cache.
 */
export function useVerifyAudit() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: ['audit', 'verify'],
    mutationFn: (receipt?: AuditReceipt) =>
      api.get<AuditVerifyOut>(
        '/audit/verify',
        receipt ? { head_id: receipt.head_id, head_hash: receipt.head_hash, mac: receipt.mac } : undefined,
      ),
    onSuccess: (data, receipt) => {
      if (!receipt) qc.setQueryData(qk.auditVerify(), data)
    },
  })
}

/** GET /audit/chain/{audit_id}: canonical payload, prev hash, hash, recomputed hash, matches. */
export const useAuditChainEntry = (auditId: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.auditChain(auditId ?? -1),
    queryFn: () => api.get<AuditChainEntry>(`/audit/chain/${auditId}`),
    staleTime: 5 * 60_000,
    ...queryDefaults(opts, isId(auditId)),
  })

/** POST /audit/checkpoint (perm audit:read): signs the head; the response is the receipt to keep OUTSIDE MedRelay. */
export function useSignCheckpoint() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: ['audit', 'checkpoint'],
    mutationFn: () => api.post<AuditCheckpointOut>('/audit/checkpoint'),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['audit'] }),
  })
}
