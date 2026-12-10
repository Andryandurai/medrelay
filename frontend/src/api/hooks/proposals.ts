// Transfer proposals: list, detail, live constraint check, workflow actions, alternatives, and solver statistics.
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { api } from '../client'
import type {
  CheckOut,
  Proposal,
  ProposalAlternative,
  ProposalCreateIn,
  ProposalFilters,
  SolverStatsOut,
} from '../types'
import { isId, queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'
import { useWorkflowMutation } from './invalidation'

/** status may be one status or several (sent as a comma list). */
export const useProposals = (filters: ProposalFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.proposals(filters),
    queryFn: () => api.get<Proposal[]>('/proposals', filters),
    ...queryDefaults(opts),
  })

export const useProposal = (id: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.proposal(id ?? -1),
    queryFn: () => api.get<Proposal>(`/proposals/${id}`),
    ...queryDefaults(opts, isId(id)),
  })

/** Live constraint re-check for an edited quantity (nothing is saved). */
export const useProposalCheck = (id: number | undefined, qty: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.proposalCheck(id ?? -1, qty ?? -1),
    queryFn: () => api.get<CheckOut>(`/proposals/${id}/check`, { qty }),
    placeholderData: keepPreviousData,
    staleTime: 10_000,
    ...queryDefaults(opts, isId(id) && isId(qty) && qty > 0),
  })

/** mutate({ id, qty }); 409 if any constraint fails. */
export const useEditProposal = () =>
  useWorkflowMutation(({ id, qty }: { id: number; qty: number }) => api.patch<Proposal>(`/proposals/${id}`, { qty }))

/** mutate(id); 409 if a check fails now. */
export const useApproveProposal = () =>
  useWorkflowMutation((id: number) => api.post<Proposal>(`/proposals/${id}/approve`))

/** mutate({ id, reason }); reason is required. */
export const useRejectProposal = () =>
  useWorkflowMutation(({ id, reason }: { id: number; reason: string }) =>
    api.post<Proposal>(`/proposals/${id}/reject`, { reason }),
  )

/** mutate({ medicine_id, from_facility_id, to_facility_id, qty }) (source USER). */
export const useCreateProposal = () =>
  useWorkflowMutation((body: ProposalCreateIn) => api.post<Proposal>('/proposals', body))

/** GET /proposals/{id}/alternatives: donors not chosen, and why (redacted rows for pharmacists). */
export const useProposalAlternatives = (id: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.proposalAlternatives(id ?? -1),
    queryFn: () => api.get<ProposalAlternative[]>(`/proposals/${id}/alternatives`),
    ...queryDefaults(opts, isId(id)),
  })

/** GET /proposals/solver-stats (ADMIN, OFFICER, AUDITOR, WAREHOUSE; pharmacists 403): CP-SAT vs greedy. */
export const useSolverStats = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.solverStats(),
    queryFn: () => api.get<SolverStatsOut>('/proposals/solver-stats'),
    ...queryDefaults(opts),
  })
