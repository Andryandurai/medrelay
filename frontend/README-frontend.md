# MedRelay frontend: conventions

Vite 7 + React 19 + TypeScript + Tailwind v4 (`@tailwindcss/vite`). Exact versions are pinned in `package.json`
(no `^`/`~`; `.npmrc` has `save-exact=true`). Do not add packages without agreeing it first: `node_modules` is shared.

```powershell
cd frontend
npm run dev        # http://localhost:5173, proxies /api -> http://127.0.0.1:8000
npm run build      # tsc (zero errors required) + vite build -> dist/
npx vitest run     # unit tests (jsdom)
```

## Rules (from CLAUDE.md / plan Section 12)
- Every number comes from the API (`src/api/hooks.ts`). No hard-coded KPIs or example numbers.
- The SIMULATED DATA ribbon is already in `AppShell` and `Login`; any new full-page layout must render `<SimulatedRibbon/>`.
- Risk colour only where risk exists; risk levels are always shown with `<RiskChip/>` (icon + text label).
- Every data view has a skeleton (loading), an `EmptyState` and an `ErrorState` (with retry).
- UI strings come from i18n (`t('...')`) in EN + Tamil. Add keys to BOTH `src/i18n/en.ts` and `src/i18n/ta.ts`
  (page-specific keys under a page namespace, e.g. `expiry.*`). Explanations/briefings are fetched with `lang=`.
- Motion 150-250 ms ease-out, one purposeful motion per screen; `prefers-reduced-motion` is handled in `index.css`.
- 44 px touch targets (`Button` md/lg/icon), visible focus rings (global `:focus-visible`), aria labels on charts.

## Where things live
| Path | What |
|---|---|
| `src/api/types.ts` | Types mirroring `docs/API.md` exactly |
| `src/api/client.ts` | `api.get/post/put/patch`, `ApiError(status, detail)`, `errorMessage(e)`, `downloadFile`, `openFileInNewTab` |
| `src/api/hooks.ts` | TanStack Query hooks for every endpoint + `qk` query keys + invalidation helpers |
| `src/stores/auth.ts` | `useAuth` (token, user, login, logout, switchDemoAccount), `useCan(perm)`, `hasPermission` |
| `src/stores/ui.ts` | theme (dark class on `<html>`), sidebar collapse, mobile drawer |
| `src/i18n/` | i18next setup, `en.ts`, `ta.ts`, `setLanguage('en'|'ta')` |
| `src/app/` | `routes.tsx` (lazy routes), `nav.ts` (sidebar groups), `guards.tsx`, `providers.tsx` |
| `src/components/ui/` | Primitives: Button, Card, Badge, Input/Textarea/Label, Select, Slider, Tabs/TabPanel, Dialog, Drawer, Popover, Toast (`toast.success/error/info`), Skeleton/SkeletonText/SkeletonTable, Tooltip, EmptyState, ErrorState, Spinner. Barrel: `@/components/ui` |
| `src/components/` | Domain components (props documented at the top of each file): `RiskChip`, `CoverRibbon`, `KpiCard`, `WhyPanel`, `ConstraintChecklist`, `FacilityName`/`MedicineName` (`EntityName.tsx`), `NetworkMap` (lazy-load it), `PageHeader`, `SectionCard`, `DataTable`, `ConfirmDialog`, `SimulatedRibbon` |
| `src/components/layout/` | `AppShell`, `Sidebar`, `TopBar` (sim date chip, +1 day, language, theme), `AlertsBell`, `UserMenu` (demo quick-switch) |
| `src/lib/format.ts` | `formatINR` (Indian grouping, `compact` L/Cr), `formatNumber`, `formatDays`, `formatDayRange`, `formatPercent`, `formatDate`, `formatShortDate`, `formatDateTime`, `formatMinutes`, `formatKm`, `daysBetween` |
| `src/pages/` | One default-exported component per route |

## Hook names (`src/api/hooks.ts`)
Queries: `useHealth`, `useMe`, `useDemoAccounts`, `useEngineRuns`, `useSettings`, `useFacilities`, `useFacility(id)`,
`useMedicines`, `useInventory(f)`, `useAvailability(f)`, `useSimState`, `useForecast(fid, mid, historyDays)`,
`useRisks(f)`, `useExpiry(f)`, `useModelMetrics`, `useProposals(f)`, `useProposal(id)`, `useProposalCheck(id, qty)`,
`useTransfers(status?)`, `useProcurementSuggestions(f)`, `usePurchaseOrders`, `useExplanation(type, id)`,
`useBriefing()`, `useAlerts(f)`, `useDashboardSummary`, `useAudit(f)`.
Mutations: `useRecompute`, `useUpdateSettings`, `useUpdateMedicine`, `useSimAdvance` (`mutate(days)`),
`useSimScenario` (`{key, active}`), `useSimReset`, `useEditProposal` (`{id, qty}`), `useApproveProposal` (`id`),
`useRejectProposal` (`{id, reason}`), `useCreateProposal`, `useDispatchTransfer` (`id`), `useReceiveTransfer`
(`{id, received_qty?}`), `useCreatePurchaseOrder`, `useMarkAlertRead`, `useRunImpact` (`days`).
Files: `downloadTransferNote(id)`, `downloadPurchaseOrderPdf(id, pdfUrl?)`, `previewPurchaseOrderPdf(id, pdfUrl?)`.
Workflow mutations invalidate proposals/transfers/risks/dashboard/procurement/facilities/inventory/alerts/audit;
sim advance/reset/scenario and recompute invalidate everything. Query options: `{enabled, keepPrevious, refetchInterval, ...}`.

Errors: `ApiError.status` 409 = failed constraint / invalid transition (show `detail` in a toast: `toast.error(err)`),
403 = not allowed (hide the button with `useCan` or `proposal.allowed_actions`).

## How to add a page
1. Replace (or create) `src/pages/<Name>.tsx` with a default export; start with `<PageHeader title=... icon=... />`.
2. New route? Add it to `src/app/routes.tsx` (lazy import) and, if it belongs in the sidebar, to `src/app/nav.ts`
   (with `perm` if it needs a permission). Add the nav label to `en.ts` + `ta.ts`.
3. Use hooks from `@/api/hooks`, primitives from `@/components/ui`, and domain components from `@/components/*`.
4. Gate actions with `useCan('perm')` and the API's `allowed_actions`; destructive actions go through `ConfirmDialog`
   (`requireReason` for Reject).
5. Add a small Vitest test next to the file (`*.test.tsx`) when there is logic worth pinning down.
