// Transfers: the board, dispatch, receipt, cancellation, and today's trip plan.
import { useQuery } from '@tanstack/react-query'
import { api } from '../client'
import type { Proposal, RoutingPlanOut } from '../types'
import { queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'
import { useWorkflowMutation } from './invalidation'

/** Transfers = proposals in lifecycle states after PROPOSED (default: all of them). */
export const useTransfers = (status?: string, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.transfers(status),
    queryFn: () => api.get<Proposal[]>('/transfers', { status }),
    ...queryDefaults(opts),
  })

export const useDispatchTransfer = () =>
  useWorkflowMutation((id: number) => api.post<Proposal>(`/transfers/${id}/dispatch`))

/** mutate({ id, received_qty? }) */
export const useReceiveTransfer = () =>
  useWorkflowMutation(({ id, received_qty }: { id: number; received_qty?: number }) =>
    api.post<Proposal>(`/transfers/${id}/receive`, received_qty === undefined ? {} : { received_qty }),
  )

/** mutate({ id, reason }): APPROVED (or PROPOSED) -> CANCELLED; releases the reserved stock. Reason is required. */
export const useCancelTransfer = () =>
  useWorkflowMutation(({ id, reason }: { id: number; reason: string }) =>
    api.post<Proposal>(`/transfers/${id}/cancel`, { reason }),
  )

/** GET /routing/plan?include_proposed= (ADMIN, OFFICER, WAREHOUSE): today's multi-stop vehicle plan (computed on request). */
export const useRoutingPlan = (includeProposed = false, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.routingPlan(includeProposed),
    queryFn: () => api.get<RoutingPlanOut>('/routing/plan', { include_proposed: includeProposed }),
    ...queryDefaults(opts),
  })
