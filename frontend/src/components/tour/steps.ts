// Guided demo steps: route + data-tour target + copy keys (tour.s1..s8, tour.alternatives,
// tour.copilot in en.ts/ta.ts). The copy has no numbers: every number the judge reads comes from the page itself.
// 12 steps (what-if after Why, Models calibration before the copilot). Pages place the TOUR_IDS below as data-tour attributes (data-tour={TOUR_IDS.x}); a
// missing target never blocks the tour (the runner waits 4 s, tries the fallback, then shows a note).
// route(ctx) builds the page URL from the resolved Scenario 0 context; when something is missing it returns the
// page without the ids, and `needs` tells the runner to show the panel without a highlight.
import type { QueryClient } from '@tanstack/react-query'
import { api } from '@/api/client'
import { qk } from '@/api/hooks'
import type { FacilitySummary, Medicine, Proposal } from '@/api/types'

export type TourCtx = { facilityA: number | null; medicineX: number | null; proposalBA: number | null }

/** data-tour ids of the guided demo. Use the constant, not the string. */
export const TOUR_IDS = {
  /** Studio proposal detail: the "Alternatives considered" table (tour step 6). Owner: Studio page. */
  studioAlternatives: 'tour-studio-alternatives',
  /** Top-bar "Ask MedRelay" button (tour step 10). Owner: shared (CopilotLauncher). */
  copilotLauncher: 'tour-copilot-launcher',
  /** Models page: the calibration chart (tour step 11). Owner: Models page. */
  modelsCalibration: 'tour-models-calibration',
  /** Medicine detail: the what-if panel (tour step 5). Owner: Medicine page. */
  whatif: 'tour-whatif',
  /** Medicine detail: the backtest panel (reserved). Owner: Medicine page. */
  forecastBacktest: 'tour-forecast-backtest',
  /** Impact page: the uncertainty / paired panel (reserved). Owner: Impact page. */
  impactUncertainty: 'tour-impact-uncertainty',
  /** How it works page: the engine cards (reserved). Owner: Methodology page. */
  methodology: 'tour-methodology',
  /** Data & trust page: the audit-chain verify card (reserved). Owner: Data page. */
  auditVerify: 'tour-audit-verify',
} as const

export type TourStep = {
  /** data-tour target id (the owner page sets data-tour="<id>"). */
  target: string
  /** Tried when `target` is not on the page (e.g. the Scenario 0 card is hidden for this role). */
  fallback?: string
  route: (ctx: TourCtx) => string
  /** The step is only meaningful when this context value is known. */
  needs?: (keyof TourCtx)[]
  titleKey: string
  bodyKey: string
}

export const PROPOSAL_TRAIL = 'PROPOSED,APPROVED,DISPATCHED,IN_TRANSIT,RECEIVED'

const medicineRoute = (c: TourCtx) =>
  c.facilityA != null && c.medicineX != null ? `/medicine/${c.facilityA}/${c.medicineX}` : '/'
const studioRoute = (c: TourCtx) =>
  c.proposalBA != null ? `/redistribution?proposal=${c.proposalBA}&status=all` : '/redistribution'

export const TOUR_STEPS: TourStep[] = [
  { target: 'scenario0', fallback: 'kpis', route: () => '/', titleKey: 'tour.s1.title', bodyKey: 'tour.s1.body' },
  { target: 'network-pulse', route: () => '/', titleKey: 'tour.s2.title', bodyKey: 'tour.s2.body' },
  {
    target: 'forecast',
    route: medicineRoute,
    needs: ['facilityA', 'medicineX'],
    titleKey: 'tour.s3.title',
    bodyKey: 'tour.s3.body',
  },
  {
    target: 'why',
    route: medicineRoute,
    needs: ['facilityA', 'medicineX'],
    titleKey: 'tour.s4.title',
    bodyKey: 'tour.s4.body',
  },
  {
    target: TOUR_IDS.whatif,
    route: medicineRoute,
    needs: ['facilityA', 'medicineX'],
    titleKey: 'tour.whatif.title',
    bodyKey: 'tour.whatif.body',
  },
  { target: 'checks', route: studioRoute, needs: ['proposalBA'], titleKey: 'tour.s5.title', bodyKey: 'tour.s5.body' },
  {
    target: TOUR_IDS.studioAlternatives,
    fallback: 'checks',
    route: studioRoute,
    needs: ['proposalBA'],
    titleKey: 'tour.alternatives.title',
    bodyKey: 'tour.alternatives.body',
  },
  { target: 'approve', route: studioRoute, needs: ['proposalBA'], titleKey: 'tour.s6.title', bodyKey: 'tour.s6.body' },
  { target: 'transfers-board', route: () => '/transfers', titleKey: 'tour.s7.title', bodyKey: 'tour.s7.body' },
  { target: 'clock', route: () => '/time-machine', titleKey: 'tour.s8.title', bodyKey: 'tour.s8.body' },
  {
    target: TOUR_IDS.modelsCalibration,
    route: () => '/models',
    titleKey: 'tour.models.title',
    bodyKey: 'tour.models.body',
  },
  {
    target: TOUR_IDS.copilotLauncher,
    route: () => '/models',
    titleKey: 'tour.copilot.title',
    bodyKey: 'tour.copilot.body',
  },
]

/**
 * Resolves Facility A, Medicine X and the B -> A proposal for Medicine X through the shared query cache
 * (same keys as the pages, so nothing is fetched twice). Missing pieces stay null.
 */
export async function resolveTourCtx(qc: QueryClient): Promise<TourCtx> {
  const safe = async <T>(p: Promise<T>): Promise<T | null> => {
    try {
      return await p
    } catch {
      return null
    }
  }
  const [facilities, medicines] = await Promise.all([
    safe(qc.fetchQuery({ queryKey: qk.facilities(), queryFn: () => api.get<FacilitySummary[]>('/facilities') })),
    safe(
      qc.fetchQuery({
        queryKey: qk.medicines(),
        queryFn: () => api.get<Medicine[]>('/medicines'),
        staleTime: 5 * 60_000,
      }),
    ),
  ])
  const a = facilities?.find((f) => f.label === 'A') ?? null
  const x = medicines?.find((m) => m.label === 'X') ?? null
  let proposalBA: number | null = null
  if (x) {
    const filters = { status: PROPOSAL_TRAIL }
    const proposals = await safe(
      qc.fetchQuery({ queryKey: qk.proposals(filters), queryFn: () => api.get<Proposal[]>('/proposals', filters) }),
    )
    const pBA = (proposals ?? []).filter(
      (p) => p.medicine.id === x.id && p.from_facility.label === 'B' && p.to_facility.label === 'A',
    )
    proposalBA = (pBA.find((p) => p.status === 'PROPOSED') ?? pBA[0])?.id ?? null
  }
  return { facilityA: a?.id ?? null, medicineX: x?.id ?? null, proposalBA }
}
