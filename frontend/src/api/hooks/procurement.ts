// Procurement suggestions and purchase orders.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../client'
import type { ProcurementFilters, ProcurementOut, PurchaseOrderIn, PurchaseOrderOut } from '../types'
import { queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'

export const useProcurementSuggestions = (filters: ProcurementFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.procurement(filters),
    queryFn: () => api.get<ProcurementOut>('/procurement/suggestions', filters),
    placeholderData: keepPreviousData,
    ...queryDefaults(opts),
  })

export function useCreatePurchaseOrder() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: PurchaseOrderIn) => api.post<PurchaseOrderOut>('/procurement/po', body),
    onSuccess: () =>
      Promise.all(
        ['procurement', 'dashboard', 'audit', 'alerts', 'impact'].map((d) => qc.invalidateQueries({ queryKey: [d] })),
      ),
  })
}

export const usePurchaseOrders = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.purchaseOrders(),
    queryFn: () => api.get<PurchaseOrderOut[]>('/procurement/pos'),
    ...queryDefaults(opts),
  })
