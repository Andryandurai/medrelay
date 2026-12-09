// TanStack Query hooks for EVERY endpoint in docs/API.md.
// Naming: queries `use<Thing>` / `use<Things>`, mutations `use<Verb><Thing>`.
// Invalidation: workflow mutations (approve/reject/edit/create/dispatch/receive) refresh proposals,
// transfers, risks, dashboard, procurement, facilities, inventory, alerts and audit; sim advance/reset/
// scenario and engine recompute refresh EVERYTHING.
import { keepPreviousData, useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api, downloadFile, openFileInNewTab, type Query } from './client'
import type {
  AlertFilters,
  AlertOut,
  AuditFilters,
  AuditOut,
  AvailabilityFilters,
  AvailabilityRow,
  BriefingOut,
  CheckOut,
  DashboardOut,
  DemoAccount,
  EngineRun,
  ExpiryFilters,
  ExpiryOut,
  ExplanationOut,
  FacilityDetail,
  FacilitySummary,
  ForecastOut,
  HealthOut,
  ImpactOut,
  InventoryFilters,
  InventoryRow,
  Lang,
  Medicine,
  MedicinePatch,
  ModelsOut,
  ProcurementFilters,
  ProcurementOut,
  Proposal,
  ProposalCreateIn,
  ProposalFilters,
  PurchaseOrderIn,
  PurchaseOrderOut,
  RiskFilters,
  RiskRow,
  SettingsIn,
  SettingsOut,
  SimAdvanceOut,
  SimScenarioOut,
  SimStateOut,
  SubjectType,
  User,
} from './types'

/** Options every query hook accepts. `keepPrevious` keeps showing old data while new filters load. */
export type QueryOpts = {
  enabled?: boolean
  staleTime?: number
  gcTime?: number
  refetchInterval?: number | false
  retry?: boolean | number
  keepPrevious?: boolean
}

function o(opts: QueryOpts | undefined, condition = true) {
  const { keepPrevious, enabled, ...rest } = opts ?? {}
  return {
    ...rest,
    enabled: condition && (enabled ?? true),
    ...(keepPrevious ? { placeholderData: keepPreviousData } : {}),
  }
}

/** Query keys. The first segment is the "domain" used for invalidation. */
export const qk = {
  health: () => ['health'] as const,
  me: () => ['auth', 'me'] as const,
  demoAccounts: () => ['auth', 'demo-accounts'] as const,
  engineRuns: (limit: number) => ['engine', 'runs', limit] as const,
  settings: () => ['settings'] as const,
  facilities: () => ['facilities'] as const,
  facility: (id: number) => ['facilities', id] as const,
  medicines: () => ['medicines'] as const,
  inventory: (f: InventoryFilters) => ['inventory', f] as const,
  availability: (f: AvailabilityFilters) => ['availability', f] as const,
  simState: () => ['sim', 'state'] as const,
  forecast: (facilityId: number, medicineId: number, historyDays: number) =>
    ['forecasts', facilityId, medicineId, historyDays] as const,
  risks: (f: RiskFilters) => ['risks', f] as const,
  expiry: (f: ExpiryFilters) => ['expiry', f] as const,
  models: () => ['models', 'metrics'] as const,
  proposals: (f: ProposalFilters) => ['proposals', 'list', f] as const,
  proposal: (id: number) => ['proposals', 'detail', id] as const,
  proposalCheck: (id: number, qty: number) => ['proposals', 'check', id, qty] as const,
  transfers: (status?: string) => ['transfers', status ?? 'all'] as const,
  procurement: (f: ProcurementFilters) => ['procurement', 'suggestions', f] as const,
  purchaseOrders: () => ['procurement', 'pos'] as const,
  explanation: (type: SubjectType, id: string | number, lang: Lang) =>
    ['explanations', type, String(id), lang] as const,
  briefing: (lang: Lang) => ['briefing', lang] as const,
  alerts: (f: AlertFilters) => ['alerts', f] as const,
  dashboard: () => ['dashboard'] as const,
  audit: (f: AuditFilters) => ['audit', f] as const,
}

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
]

export function invalidateWorkflow(qc: QueryClient) {
  return Promise.all(WORKFLOW_DOMAINS.map((d) => qc.invalidateQueries({ queryKey: [d] })))
}

/** Sim advance / reset / scenario and engine recompute change everything. */
export function invalidateAll(qc: QueryClient) {
  return qc.invalidateQueries()
}

/** Current UI language for explanation/briefing requests (the UI ships EN + TA). */
export function useLang(): Lang {
  const { i18n } = useTranslation()
  const l = (i18n.resolvedLanguage || i18n.language || 'en').slice(0, 2)
  return l === 'ta' || l === 'hi' ? l : 'en'
}

const isId = (v: number | undefined | null): v is number => typeof v === 'number' && Number.isFinite(v)

// ------------------------------------------------------------------ Foundation
export const useHealth = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.health(), queryFn: () => api.get<HealthOut>('/health'), ...o(opts) })

export const useMe = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.me(), queryFn: () => api.get<User>('/auth/me'), ...o(opts) })

export const useDemoAccounts = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.demoAccounts(),
    queryFn: () => api.get<DemoAccount[]>('/auth/demo-accounts', undefined),
    staleTime: 5 * 60_000,
    retry: false,
    ...o(opts),
  })

export const useEngineRuns = (limit = 20, opts?: QueryOpts) =>
  useQuery({ queryKey: qk.engineRuns(limit), queryFn: () => api.get<EngineRun[]>('/engine/runs', { limit }), ...o(opts) })

export function useRecompute() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: ['engine', 'recompute'],
    mutationFn: () => api.post<EngineRun>('/engine/recompute'),
    onSuccess: () => invalidateAll(qc),
  })
}

export const useSettings = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.settings(), queryFn: () => api.get<SettingsOut>('/settings'), ...o(opts) })

/** PUT /settings with a partial params record, e.g. { officer_approval_threshold_inr: 50000 }. */
export function useUpdateSettings() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (params: SettingsIn) => api.put<SettingsOut>('/settings', params),
    onSuccess: (data) => {
      qc.setQueryData(qk.settings(), data)
      return qc.invalidateQueries({ queryKey: ['audit'] })
    },
  })
}

// ------------------------------------------------------------------ Simulation
export const useFacilities = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.facilities(), queryFn: () => api.get<FacilitySummary[]>('/facilities'), ...o(opts) })

export const useFacility = (id: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.facility(id ?? -1),
    queryFn: () => api.get<FacilityDetail>(`/facilities/${id}`),
    ...o(opts, isId(id)),
  })

export const useMedicines = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.medicines(),
    queryFn: () => api.get<Medicine[]>('/medicines'),
    staleTime: 5 * 60_000,
    ...o(opts),
  })

export function useUpdateMedicine() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ...patch }: MedicinePatch & { id: number }) => api.patch<Medicine>(`/medicines/${id}`, patch),
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: ['medicines'] }),
        qc.invalidateQueries({ queryKey: ['procurement'] }),
        qc.invalidateQueries({ queryKey: ['audit'] }),
      ]),
  })
}

export const useInventory = (filters: InventoryFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.inventory(filters),
    queryFn: () => api.get<InventoryRow[]>('/inventory', filters as Query),
    ...o(opts),
  })

/** Nearest shareable stock for a medicine, sorted by travel time. Disabled until medicine_id is set. */
export const useAvailability = (filters: AvailabilityFilters, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.availability(filters),
    queryFn: () => api.get<AvailabilityRow[]>('/availability', filters as Query),
    ...o(opts, isId(filters.medicine_id)),
  })

export const useSimState = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.simState(), queryFn: () => api.get<SimStateOut>('/sim/state'), ...o(opts) })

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

// ------------------------------------------------------------------ Engines I
export const useForecast = (
  facilityId: number | undefined,
  medicineId: number | undefined,
  historyDays = 120,
  opts?: QueryOpts,
) =>
  useQuery({
    queryKey: qk.forecast(facilityId ?? -1, medicineId ?? -1, historyDays),
    queryFn: () => api.get<ForecastOut>(`/forecasts/${facilityId}/${medicineId}`, { history_days: historyDays }),
    ...o(opts, isId(facilityId) && isId(medicineId)),
  })

export const useRisks = (filters: RiskFilters = {}, opts?: QueryOpts) =>
  useQuery({ queryKey: qk.risks(filters), queryFn: () => api.get<RiskRow[]>('/risks', filters as Query), ...o(opts) })

export const useExpiry = (filters: ExpiryFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.expiry(filters),
    queryFn: () => api.get<ExpiryOut>('/expiry', { horizon: 90, ...filters } as Query),
    ...o(opts),
  })

export const useModelMetrics = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.models(), queryFn: () => api.get<ModelsOut>('/models/metrics'), ...o(opts) })

// ------------------------------------------------------------------ Engines II
/** status may be one status or several (sent as a comma list). */
export const useProposals = (filters: ProposalFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.proposals(filters),
    queryFn: () => api.get<Proposal[]>('/proposals', filters as Query),
    ...o(opts),
  })

export const useProposal = (id: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.proposal(id ?? -1),
    queryFn: () => api.get<Proposal>(`/proposals/${id}`),
    ...o(opts, isId(id)),
  })

/** Live constraint re-check for an edited quantity (nothing is saved). */
export const useProposalCheck = (id: number | undefined, qty: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.proposalCheck(id ?? -1, qty ?? -1),
    queryFn: () => api.get<CheckOut>(`/proposals/${id}/check`, { qty }),
    placeholderData: keepPreviousData,
    staleTime: 10_000,
    ...o(opts, isId(id) && isId(qty) && qty > 0),
  })

function useWorkflowMutation<TVars>(fn: (vars: TVars) => Promise<Proposal>) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: (p) => {
      if (p && typeof p.id === 'number') qc.setQueryData(qk.proposal(p.id), p)
      return invalidateWorkflow(qc)
    },
  })
}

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

/** Transfers = proposals in lifecycle states after PROPOSED (default: all of them). */
export const useTransfers = (status?: string, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.transfers(status),
    queryFn: () => api.get<Proposal[]>('/transfers', { status }),
    ...o(opts),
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

/** Saves the transfer note PDF (GET /transfers/{id}/note.pdf). */
export function downloadTransferNote(id: number) {
  return downloadFile(`/transfers/${id}/note.pdf`, `MedRelay-transfer-${id}.pdf`)
}

export const useDownloadTransferNote = () => useMutation({ mutationFn: (id: number) => downloadTransferNote(id) })

export const useProcurementSuggestions = (filters: ProcurementFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.procurement(filters),
    queryFn: () => api.get<ProcurementOut>('/procurement/suggestions', filters as Query),
    placeholderData: keepPreviousData,
    ...o(opts),
  })

export function useCreatePurchaseOrder() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: PurchaseOrderIn) => api.post<PurchaseOrderOut>('/procurement/po', body),
    onSuccess: () =>
      Promise.all(['procurement', 'dashboard', 'audit', 'alerts'].map((d) => qc.invalidateQueries({ queryKey: [d] }))),
  })
}

export const usePurchaseOrders = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.purchaseOrders(), queryFn: () => api.get<PurchaseOrderOut[]>('/procurement/pos'), ...o(opts) })

/** Saves a PO PDF. Pass the PO id (and optionally its pdf_url). */
export function downloadPurchaseOrderPdf(id: number, pdfUrl?: string) {
  return downloadFile(pdfUrl || `/procurement/po/${id}.pdf`, `MedRelay-PO-${id}.pdf`)
}

/** Opens a PO PDF in a new tab (preview). */
export function previewPurchaseOrderPdf(id: number, pdfUrl?: string) {
  return openFileInNewTab(pdfUrl || `/procurement/po/${id}.pdf`)
}

export const useDownloadPurchaseOrderPdf = () =>
  useMutation({ mutationFn: ({ id, pdfUrl }: { id: number; pdfUrl?: string }) => downloadPurchaseOrderPdf(id, pdfUrl) })

// ------------------------------------------------------------------ Insights
/** Explanation in the current UI language (pass `lang` to override). */
export function useExplanation(
  subjectType: SubjectType | undefined,
  subjectId: string | number | undefined | null,
  lang?: Lang,
  opts?: QueryOpts,
) {
  const uiLang = useLang()
  const l = lang ?? uiLang
  const ready = !!subjectType && subjectId !== undefined && subjectId !== null && subjectId !== ''
  return useQuery({
    queryKey: qk.explanation(subjectType ?? 'risk', subjectId ?? '', l),
    queryFn: () =>
      api.get<ExplanationOut>(`/explanations/${subjectType}/${encodeURIComponent(String(subjectId))}`, { lang: l }),
    staleTime: 5 * 60_000,
    ...o(opts, ready),
  })
}

/** Daily AI briefing in the current UI language (perm briefing:read). */
export function useBriefing(lang?: Lang, opts?: QueryOpts) {
  const uiLang = useLang()
  const l = lang ?? uiLang
  return useQuery({ queryKey: qk.briefing(l), queryFn: () => api.get<BriefingOut>('/briefing', { lang: l }), ...o(opts) })
}

export const useAlerts = (filters: AlertFilters = { limit: 50 }, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.alerts(filters),
    queryFn: () => api.get<AlertOut[]>('/alerts', filters as Query),
    refetchInterval: 60_000,
    ...o(opts),
  })

export function useMarkAlertRead() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.post<AlertOut>(`/alerts/${id}/read`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['alerts'] }),
  })
}

export const useDashboardSummary = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.dashboard(), queryFn: () => api.get<DashboardOut>('/dashboard/summary'), ...o(opts) })

/** Audit log (perm audit:read). */
export const useAudit = (filters: AuditFilters = { limit: 200 }, opts?: QueryOpts) =>
  useQuery({ queryKey: qk.audit(filters), queryFn: () => api.get<AuditOut[]>('/audit', filters as Query), ...o(opts) })

// ------------------------------------------------------------------ Later (integration wave)
/** mutate(90): POST /sim/impact?days=90 replays simulated days under three policies (perm impact:run). */
export function useRunImpact() {
  return useMutation({
    mutationFn: (days: number) => api.post<ImpactOut>('/sim/impact', undefined, { days }),
  })
}
