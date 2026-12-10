// Network and simulation: facilities, medicines, inventory, availability, and the simulation clock and scenarios.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../client'
import type {
  AvailabilityFilters,
  AvailabilityRow,
  FacilityDetail,
  FacilitySummary,
  InventoryFilters,
  InventoryRow,
  Medicine,
  MedicinePatch,
  SimAdvanceOut,
  SimScenarioOut,
  SimStateOut,
} from '../types'
import { isId, queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'
import { invalidateAll, PARAM_DOMAINS } from './invalidation'

export const useFacilities = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.facilities(),
    queryFn: () => api.get<FacilitySummary[]>('/facilities'),
    ...queryDefaults(opts),
  })

export const useFacility = (id: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.facility(id ?? -1),
    queryFn: () => api.get<FacilityDetail>(`/facilities/${id}`),
    ...queryDefaults(opts, isId(id)),
  })

export const useMedicines = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.medicines(),
    queryFn: () => api.get<Medicine[]>('/medicines'),
    staleTime: 5 * 60_000,
    ...queryDefaults(opts),
  })

export function useUpdateMedicine() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ...patch }: MedicinePatch & { id: number }) => api.patch<Medicine>(`/medicines/${id}`, patch),
    onSuccess: () =>
      Promise.all(['medicines', 'procurement', ...PARAM_DOMAINS].map((d) => qc.invalidateQueries({ queryKey: [d] }))),
  })
}

export const useInventory = (filters: InventoryFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.inventory(filters),
    queryFn: () => api.get<InventoryRow[]>('/inventory', filters),
    ...queryDefaults(opts),
  })

/** Nearest shareable stock for a medicine, sorted by travel time. Disabled until medicine_id is set. */
export const useAvailability = (filters: AvailabilityFilters, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.availability(filters),
    queryFn: () => api.get<AvailabilityRow[]>('/availability', filters),
    ...queryDefaults(opts, isId(filters.medicine_id)),
  })

export const useSimState = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.simState(), queryFn: () => api.get<SimStateOut>('/sim/state'), ...queryDefaults(opts) })

/** mutate(days) with days 1..30 (perm sim:control). Invalidates everything. */
export function useSimAdvance() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: ['sim', 'advance'],
    mutationFn: (days: number) => api.post<SimAdvanceOut>('/sim/advance', undefined, { days }),
    onSuccess: (data) => {
      qc.setQueryData(qk.simState(), data.state)
      return invalidateAll(qc)
    },
  })
}

/** mutate({ key: "fever_outbreak", active: true }) (perm sim:control). Invalidates everything. */
export function useSimScenario() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: ['sim', 'scenario'],
    mutationFn: ({ key, active }: { key: string; active: boolean }) =>
      api.post<SimScenarioOut>(`/sim/scenarios/${encodeURIComponent(key)}`, undefined, { active }),
    onSuccess: (data) => {
      qc.setQueryData(qk.simState(), data.state)
      return invalidateAll(qc)
    },
  })
}

/** Re-copies the seed DB (Scenario 0). Invalidates everything. */
export function useSimReset() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: ['sim', 'reset'],
    mutationFn: () => api.post<SimStateOut>('/sim/reset'),
    onSuccess: (state) => {
      qc.setQueryData(qk.simState(), state)
      return invalidateAll(qc)
    },
  })
}
