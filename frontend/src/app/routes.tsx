// Router: lazy routes for every screen. Login is public; everything else sits behind RequireAuth
// inside the AppShell. Audit needs audit:read, Settings needs settings:manage. /methodology ("How it works") is open
// to every role; /data ("Data & trust") is open too (the page gates its upload/audit parts by permission; the nav
// item shows only with upload:manage or audit:read).
import { lazy, Suspense, type ReactNode } from 'react'
import { createBrowserRouter, RouterProvider, useRouteError } from 'react-router-dom'
import { AppShell } from '@/components/layout/AppShell'
import { SimulatedRibbon } from '@/components/SimulatedRibbon'
import { Spinner } from '@/components/ui/spinner'
import { ErrorState } from '@/components/ui/states'
import { RequireAuth, RequirePermission } from './guards'

const Login = lazy(() => import('@/pages/Login'))
const CommandCentre = lazy(() => import('@/pages/CommandCentre'))
const Facility = lazy(() => import('@/pages/Facility'))
const MedicineDetail = lazy(() => import('@/pages/MedicineDetail'))
const Redistribution = lazy(() => import('@/pages/Redistribution'))
const Transfers = lazy(() => import('@/pages/Transfers'))
const Availability = lazy(() => import('@/pages/Availability'))
const Expiry = lazy(() => import('@/pages/Expiry'))
const Procurement = lazy(() => import('@/pages/Procurement'))
const ScenarioLab = lazy(() => import('@/pages/ScenarioLab'))
const Impact = lazy(() => import('@/pages/Impact'))
const Models = lazy(() => import('@/pages/Models'))
const Audit = lazy(() => import('@/pages/Audit'))
const Settings = lazy(() => import('@/pages/Settings'))
const Methodology = lazy(() => import('@/pages/Methodology'))
const Data = lazy(() => import('@/pages/Data'))
const NotFound = lazy(() => import('@/pages/NotFound'))

export function PageFallback() {
  return (
    <div className="flex min-h-[40vh] items-center justify-center">
      <Spinner size={28} />
    </div>
  )
}

const withSuspense = (node: ReactNode) => <Suspense fallback={<PageFallback />}>{node}</Suspense>

/** Route-level error boundary (render error or a lazy chunk that failed to load, e.g. after a redeploy):
 * keeps the SIMULATED DATA ribbon and offers a full reload instead of React Router's default screen. */
export function PageError() {
  const error = useRouteError()
  return <ErrorState error={error} onRetry={() => window.location.reload()} />
}

export function RouteError() {
  const error = useRouteError()
  return (
    <div className="min-h-dvh bg-canvas pt-[var(--mr-ribbon-h)]">
      <SimulatedRibbon />
      <ErrorState error={error} onRetry={() => window.location.reload()} />
    </div>
  )
}

export const router = createBrowserRouter([
  { path: '/login', element: withSuspense(<Login />), errorElement: <RouteError /> },
  {
    element: <RequireAuth />,
    errorElement: <RouteError />,
    children: [
      {
        element: <AppShell />,
        children: [
          {
            // A page that crashes shows the error inside the shell (sidebar, ribbon and top bar stay usable).
            errorElement: <PageError />,
            children: [
              { index: true, element: withSuspense(<CommandCentre />) },
              { path: 'facilities/:id', element: withSuspense(<Facility />) },
              { path: 'medicine/:facilityId/:medicineId', element: withSuspense(<MedicineDetail />) },
              { path: 'redistribution', element: withSuspense(<Redistribution />) },
              { path: 'transfers', element: withSuspense(<Transfers />) },
              { path: 'availability', element: withSuspense(<Availability />) },
              { path: 'expiry', element: withSuspense(<Expiry />) },
              { path: 'procurement', element: withSuspense(<Procurement />) },
              { path: 'time-machine', element: withSuspense(<ScenarioLab />) },
              { path: 'impact', element: withSuspense(<Impact />) },
              { path: 'models', element: withSuspense(<Models />) },
              { path: 'methodology', element: withSuspense(<Methodology />) },
              { path: 'data', element: withSuspense(<Data />) },
              {
                path: 'audit',
                element: withSuspense(
                  <RequirePermission perm="audit:read">{withSuspense(<Audit />)}</RequirePermission>,
                ),
              },
              {
                path: 'settings',
                element: withSuspense(
                  <RequirePermission perm="settings:manage">{withSuspense(<Settings />)}</RequirePermission>,
                ),
              },
              { path: '*', element: withSuspense(<NotFound />) },
            ],
          },
        ],
      },
    ],
  },
])

export function AppRouter() {
  return <RouterProvider router={router} />
}
