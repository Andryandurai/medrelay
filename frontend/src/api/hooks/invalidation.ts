// Cache invalidation after mutations. Workflow actions (approve, reject, edit, create, dispatch, receive, cancel)
// refresh proposals, transfers, risks, dashboard, procurement, facilities, inventory, alerts, audit, routing, trace and
// what-if; simulation advance, reset and scenarios, engine recompute and applying an upload refresh everything;
// settings and medicine edits also refresh impact, trace and methodology (their numbers depend on the parameters).
import { useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import type { Proposal } from '../types'
import { qk } from './queryKeys'

/** Domains touched by a transfer-workflow action. */
const WORKFLOW_DOMAINS = [
  'proposals',
  'transfers',
  'risks',
  'dashboard',
  'procurement',
  'facilities',
  'inventory',
  'availability',
  'forecasts',
  'expiry',
  'alerts',
  'audit',
  'explanations',
  'briefing',
  'routing',
  'trace',
  'whatif',
  // a dispatch or receipt changes the replay's starting state (batches, pending shipments)
  'impact',
]

/** Domains whose numbers depend on engine parameters / medicine attributes (settings or VED edits). */
export const PARAM_DOMAINS = ['impact', 'trace', 'methodology', 'audit']

export function invalidateWorkflow(qc: QueryClient) {
  return Promise.all(WORKFLOW_DOMAINS.map((d) => qc.invalidateQueries({ queryKey: [d] })))
}

/** Sim advance / reset / scenario and engine recompute change everything. */
export function invalidateAll(qc: QueryClient) {
  return qc.invalidateQueries()
}

/** A transfer-workflow mutation: caches the returned proposal, then refreshes every workflow domain. */
export function useWorkflowMutation<TVars>(fn: (vars: TVars) => Promise<Proposal>) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: (p) => {
      if (p && typeof p.id === 'number') qc.setQueryData(qk.proposal(p.id), p)
      return invalidateWorkflow(qc)
    },
  })
}
