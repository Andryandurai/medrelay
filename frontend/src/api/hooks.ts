// TanStack Query hooks for EVERY endpoint in docs/API.md, including the depth wave (docs/depth/*.md; sections
// "Depth wave" at the end of this file).
// Naming: queries `use<Thing>` / `use<Things>`, mutations `use<Verb><Thing>`.
// Invalidation: workflow mutations (approve/reject/edit/create/dispatch/receive) refresh proposals,
// transfers, risks, dashboard, procurement, facilities, inventory, alerts, audit, routing, trace and what-if;
// sim advance/reset/scenario, engine recompute and applying an upload refresh EVERYTHING; settings and
// medicine edits also refresh impact, trace and methodology (their numbers depend on the parameters).
import { keepPreviousData, useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api, downloadFile, isApiError, openFileInNewTab, type Query } from './client'
import type {
  AlertFilters,
  AlertOut,
  AuditChainEntry,
  AuditCheckpointOut,
  AuditFilters,
  AuditOut,
  AuditReceipt,
  AuditVerifyOut,
  BacktestOut,
  CopilotAnswer,
  CopilotAskIn,
  CopilotExamples,
  CopilotLang,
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
  ImpactRunParams,
  InventoryFilters,
  InventoryRow,
  Lang,
  Medicine,
  MedicinePatch,
  MethodologyOut,
  ModelsEvalFilters,
  ModelsEvalOut,
  ModelsOut,
  ProcurementFilters,
  ProcurementOut,
  Proposal,
  ProposalAlternative,
  ProposalCreateIn,
  ProposalFilters,
  PurchaseOrderIn,
  PurchaseOrderOut,
  QualityFilters,
  QualityIssue,
  QualitySummary,
  RiskFilters,
  RiskRow,
  RoutingPlanOut,
  SettingsIn,
  SettingsOut,
  SignalRow,
  SignalsEvalOut,
  SignalsFilters,
  SimAdvanceOut,
  SimScenarioOut,
  SimStateOut,
  SolverStatsOut,
  SubjectType,
  TraceOut,
  TraceSubjectType,
  UploadApplyOut,
  UploadEvaluation,
  UploadKind,
  UploadOut,
  UploadReport,
  UploadsFilters,
  User,
  WhatIfOut,
  WhatIfParams,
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
  // depth wave
  modelBacktest: (facilityId: number, medicineId: number) => ['models', 'backtest', facilityId, medicineId] as const,
  modelEval: (f: ModelsEvalFilters) => ['models', 'eval', f] as const,
  signals: (f: SignalsFilters) => ['signals', 'list', f] as const,
  signalsEval: () => ['signals', 'eval'] as const,
  qualityIssues: (f: QualityFilters) => ['quality', 'issues', f] as const,
  qualitySummary: () => ['quality', 'summary'] as const,
  proposalAlternatives: (id: number) => ['proposals', 'alternatives', id] as const,
  solverStats: () => ['optim', 'solver-stats'] as const,
  routingPlan: (includeProposed: boolean) => ['routing', 'plan', includeProposed] as const,
  copilotExamples: (lang: CopilotLang) => ['copilot', 'examples', lang] as const,
  impact: (days: number, replications: number, sensitivity: boolean) =>
    ['impact', days, replications, sensitivity] as const,
  whatIf: (p: WhatIfParams) => ['whatif', p] as const,
  auditVerify: () => ['audit', 'verify'] as const,
  auditChain: (id: number) => ['audit', 'chain', id] as const,
  uploads: (f: UploadsFilters) => ['uploads', 'list', f] as const,
  upload: (id: number) => ['uploads', 'detail', id] as const,
  uploadEvaluation: () => ['uploads', 'evaluation'] as const,
  trace: (type: TraceSubjectType, id: string) => ['trace', type, id] as const,
  methodology: () => ['methodology'] as const,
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
  'routing',
  'trace',
  'whatif',
  // a dispatch or receipt changes the replay's starting state (batches, pending shipments)
  'impact',
]

/** Domains whose numbers depend on engine parameters / medicine attributes (settings or VED edits). */
const PARAM_DOMAINS = ['impact', 'trace', 'methodology', 'audit']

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
      return Promise.all(PARAM_DOMAINS.map((d) => qc.invalidateQueries({ queryKey: [d] })))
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
      Promise.all(['medicines', 'procurement', ...PARAM_DOMAINS].map((d) => qc.invalidateQueries({ queryKey: [d] }))),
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
      Promise.all(['procurement', 'dashboard', 'audit', 'alerts', 'impact'].map((d) => qc.invalidateQueries({ queryKey: [d] }))),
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

// ------------------------------------------------------------------ Impact (integration wave + depth/impact)
/** Normalises impact params: replications is explicit (1 = fast first view), sensitivity only when true. */
function impactQuery(p: ImpactRunParams) {
  return { days: p.days ?? 90, replications: p.replications, sensitivity: p.sensitivity ? true : undefined }
}

/**
 * POST /sim/impact (perm impact:run) as a mutation. mutate(90) = 90 days with replications=1 (fast first view);
 * mutate({ days: 90, replications: 20 }) for the uncertainty view (~7-45 s on the first call, then cached
 * server-side); add sensitivity: true for the tornado (~20-40 s).
 */
export function useRunImpact() {
  return useMutation({
    mutationKey: ['impact', 'run'],
    mutationFn: (arg: number | ImpactRunParams) => {
      const p: ImpactRunParams = typeof arg === 'number' ? { days: arg, replications: 1 } : arg
      return api.post<ImpactOut>('/sim/impact', undefined, impactQuery(p))
    },
  })
}

/**
 * POST /sim/impact as a cached query (key ['impact', days, replications, sensitivity]): the server caches by
 * (run, state, days, replications, sensitivity), so re-reading is cheap after the first call. Pass replications
 * explicitly. Never retried (a replay is heavy). Disabled when params is undefined.
 */
export const useImpact = (params: ImpactRunParams | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.impact(params?.days ?? 90, params?.replications ?? 1, !!params?.sensitivity),
    queryFn: () => api.post<ImpactOut>('/sim/impact', undefined, impactQuery(params as ImpactRunParams)),
    staleTime: 10 * 60_000,
    retry: false,
    ...o(opts, !!params && Number.isFinite(params.replications)),
  })

/**
 * GET /whatif/risk (any role; pharmacists own facility only): baseline vs scenario for one series (~20 ms).
 * Keeps the previous result while sliders move. Disabled until facility_id and medicine_id are set.
 */
export const useWhatIfRisk = (params: WhatIfParams | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.whatIf(params ?? ({ facility_id: -1, medicine_id: -1 } as WhatIfParams)),
    queryFn: () => api.get<WhatIfOut>('/whatif/risk', params as unknown as Query),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
    ...o(opts, !!params && isId(params.facility_id) && isId(params.medicine_id)),
  })

// ------------------------------------------------------------------ Depth wave: forecast
/** GET /models/backtest/{f}/{m}: 4 rolling-origin folds, candidate scoreboard, DM test vs naive. */
export const useModelBacktest = (facilityId: number | undefined, medicineId: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.modelBacktest(facilityId ?? -1, medicineId ?? -1),
    queryFn: () => api.get<BacktestOut>(`/models/backtest/${facilityId}/${medicineId}`),
    staleTime: 5 * 60_000,
    ...o(opts, isId(facilityId) && isId(medicineId)),
  })

/** GET /models/eval: per-series quality (limit 1..1000, default 100). Pharmacists are pinned to their facility. */
export const useModelEval = (filters: ModelsEvalFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.modelEval(filters),
    queryFn: () => api.get<ModelsEvalOut>('/models/eval', filters as Query),
    staleTime: 5 * 60_000,
    ...o(opts),
  })

// ------------------------------------------------------------------ Depth wave: signals + data quality
/** GET /signals?kind=&since=&limit=: latest run's SPIKE / OUTBREAK signals, newest first. */
export const useSignals = (filters: SignalsFilters = {}, opts?: QueryOpts) =>
  useQuery({ queryKey: qk.signals(filters), queryFn: () => api.get<SignalRow[]>('/signals', filters as Query), ...o(opts) })

/** GET /signals/eval: detector comparison (scan, CUSUM, EWMA, rule + the stored union). Any role. */
export const useSignalsEval = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.signalsEval(), queryFn: () => api.get<SignalsEvalOut>('/signals/eval'), ...o(opts) })

/** GET /quality/issues?severity=&facility_id=&kind=&limit= (severity may be a comma list). */
export const useQualityIssues = (filters: QualityFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.qualityIssues(filters),
    queryFn: () => api.get<QualityIssue[]>('/quality/issues', filters as Query),
    ...o(opts),
  })

/** GET /quality/summary: counts + per-facility trust scores (lowest first) and the formula text. */
export const useQualitySummary = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.qualitySummary(), queryFn: () => api.get<QualitySummary>('/quality/summary'), ...o(opts) })

// ------------------------------------------------------------------ Depth wave: optimisation
/** GET /proposals/{id}/alternatives: donors not chosen, and why (redacted rows for pharmacists). */
export const useProposalAlternatives = (id: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.proposalAlternatives(id ?? -1),
    queryFn: () => api.get<ProposalAlternative[]>(`/proposals/${id}/alternatives`),
    ...o(opts, isId(id)),
  })

/** GET /proposals/solver-stats (ADMIN, OFFICER, AUDITOR, WAREHOUSE; pharmacists 403): CP-SAT vs greedy. */
export const useSolverStats = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.solverStats(), queryFn: () => api.get<SolverStatsOut>('/proposals/solver-stats'), ...o(opts) })

/** GET /routing/plan?include_proposed= (ADMIN, OFFICER, WAREHOUSE): today's multi-stop vehicle plan (computed on request). */
export const useRoutingPlan = (includeProposed = false, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.routingPlan(includeProposed),
    queryFn: () => api.get<RoutingPlanOut>('/routing/plan', { include_proposed: includeProposed }),
    ...o(opts),
  })

// ------------------------------------------------------------------ Depth wave: copilot
/** Copilot language: the UI language (en | ta); anything else falls back to en. */
export function useCopilotLang(): CopilotLang {
  return useLang() === 'ta' ? 'ta' : 'en'
}

/** mutate({ question, lang }): POST /copilot/ask (read-only, RBAC-scoped; question 1..500 characters). */
export function useCopilotAsk() {
  return useMutation({
    mutationKey: ['copilot', 'ask'],
    mutationFn: (body: CopilotAskIn) => api.post<CopilotAnswer>('/copilot/ask', body),
  })
}

/** GET /copilot/examples?lang=: role examples + "from your data" questions (defaults to the UI language). */
export function useCopilotExamples(lang?: CopilotLang, opts?: QueryOpts) {
  const ui = useCopilotLang()
  const l = lang ?? ui
  return useQuery({
    queryKey: qk.copilotExamples(l),
    queryFn: () => api.get<CopilotExamples>('/copilot/examples', { lang: l }),
    staleTime: 5 * 60_000,
    ...o(opts),
  })
}

// ------------------------------------------------------------------ Depth wave: governance (audit chain)
/** GET /audit/verify (perm audit:read) as a query: chain status on page load. */
export const useAuditVerify = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.auditVerify(), queryFn: () => api.get<AuditVerifyOut>('/audit/verify'), ...o(opts) })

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
    ...o(opts, isId(auditId)),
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

/** Saves a checkpoint receipt as JSON (head_id, head_hash, mac, algorithm). */
export function downloadReceipt(receipt: AuditCheckpointOut | AuditReceipt) {
  const blob = new Blob([JSON.stringify(receipt, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  try {
    const a = document.createElement('a')
    a.href = url
    a.download = `medrelay-audit-receipt-${receipt.head_id}.json`
    a.rel = 'noopener'
    document.body.appendChild(a)
    a.click()
    a.remove()
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 10_000)
  }
}

// ------------------------------------------------------------------ Depth wave: CSV uploads
/** Saves GET /uploads/templates/{kind} (header + 2 rows from current data; validates with 0 errors). */
export function downloadUploadTemplate(kind: UploadKind) {
  return downloadFile(`/uploads/templates/${kind}`, `medrelay-${kind}-template.csv`)
}

export const useDownloadUploadTemplate = () => useMutation({ mutationFn: (kind: UploadKind) => downloadUploadTemplate(kind) })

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
    },
  })
}

/** GET /uploads?limit=&kind= (upload:manage or audit:read): newest first. */
export const useUploads = (filters: UploadsFilters = { limit: 50 }, opts?: QueryOpts) =>
  useQuery({ queryKey: qk.uploads(filters), queryFn: () => api.get<UploadOut[]>('/uploads', filters as Query), ...o(opts) })

/** GET /uploads/{id}: the full report. */
export const useUpload = (id: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.upload(id ?? -1),
    queryFn: () => api.get<UploadReport>(`/uploads/${id}`),
    ...o(opts, isId(id)),
  })

/** GET /uploads/evaluation: validator error-injection results + outlier threshold sweep (deterministic per sim date). */
export const useUploadEvaluation = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.uploadEvaluation(),
    queryFn: () => api.get<UploadEvaluation>('/uploads/evaluation'),
    staleTime: 10 * 60_000,
    ...o(opts),
  })

// ------------------------------------------------------------------ Depth wave: provenance + methodology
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
    ...o(opts, !!subjectType && subjectId !== undefined && subjectId !== null && subjectId !== ''),
  })

/** GET /methodology: nine engine cards (technique, formulas, assumptions, validation, live numbers) + data volumes. */
export const useMethodology = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.methodology(),
    queryFn: () => api.get<MethodologyOut>('/methodology'),
    staleTime: 5 * 60_000,
    ...o(opts),
  })
