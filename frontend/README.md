# MedRelay frontend

Vite 7, React 19, TypeScript (strict) and Tailwind CSS v4 (`@tailwindcss/vite`). Data comes from the FastAPI
backend through TanStack Query; UI strings come from i18next in English and Tamil. Exact versions are pinned in
`package.json` (`.npmrc` sets `save-exact=true`).

## Commands

Run them from `frontend/`.

```powershell
npm ci                 # install the locked dependencies
npm run dev            # http://localhost:5173; /api is proxied to http://127.0.0.1:8000
npm run typecheck      # tsc, 0 errors required
npm run lint           # ESLint (typescript-eslint, react-hooks, jsx-a11y), 0 errors and 0 warnings
npm run format         # Prettier (src/**/*.{ts,tsx,css} and the e2e specs); format:check only checks
npm test               # Vitest (jsdom)
npm run build          # tsc, then vite build to dist/ (the backend serves it in production)
```

The browser end-to-end tests live in `../e2e` (see `../e2e/README.md`).

## Folder map

| Path | What |
|---|---|
| `src/main.tsx` | Entry: fonts, global CSS, i18n, providers and the router |
| `src/app/` | `routes.tsx` (lazy routes), `nav.ts` (sidebar groups), `guards.tsx` (auth and permission guards), `providers.tsx` |
| `src/api/client.ts` | `api.get/post/put/patch/postForm`, `ApiError(status, detail)`, `errorMessage(e)`, file downloads |
| `src/api/types/` | Types of the `/api/v1` contract, one module per API area (`common`, `proposals`, `impact`, ...); import them from `@/api/types` |
| `src/api/hooks/` | TanStack Query hooks, one module per API area, plus `queryKeys.ts`, `invalidation.ts` (cache rules), `options.ts` and `files.ts`; import them from `@/api/hooks` |
| `src/stores/` | Zustand stores: `auth.ts` (token, user, `useCan`, `hasPermission`), `ui.ts` (theme, sidebar), `copilot.ts`, `tour.ts` |
| `src/i18n/` | i18next set-up (`index.ts`, `setLanguage`) and the shared strings (`en.ts`, `ta.ts`) |
| `src/lib/` | Shared helpers: `format.ts` (INR, numbers, dates, days), `utils.ts` (`cn`) |
| `src/components/ui/` | Primitives: Button, Card, Badge, Input, Textarea, Label, Select, Slider, Tabs, Dialog, Drawer, Popover, Toast, Skeleton, Tooltip, Spinner, EmptyState, ErrorState |
| `src/components/layout/` | `AppShell`, `Sidebar`, `TopBar`, `AlertsBell`, `UserMenu`, `CommandPalette` |
| `src/components/*.tsx` | Shared domain components: `RiskChip`, `CoverRibbon`, `KpiCard`, `WhyPanel`, `ConstraintChecklist`, `EntityName`, `NetworkMap`, `PageHeader`, `SectionCard`, `DataTable`, `ConfirmDialog`, `SimulatedRibbon` |
| `src/components/<feature>/` | Feature components and their strings: `command`, `studio`, `transfers`, `routing`, `procurement`, `expiry`, `forecast`, `models`, `impact`, `whatif`, `sim`, `data`, `trace`, `copilot`, `methodology`, `admin`, `tour`, `login` |
| `src/pages/` | One default-exported component per route |
| `src/test/setup.ts` | Vitest set-up: jest-dom matchers, English strings, cleanup, and the browser APIs jsdom lacks |

## Conventions

- **Numbers come from the API.** No hard-coded KPIs or example numbers; every figure is read through a hook.
- **Simulated data.** `AppShell` and the login page render `<SimulatedRibbon/>`; a new full-page layout must render it too.
- **Risk is never colour alone.** Show levels with `<RiskChip/>` (icon and text label), and use risk colours only where
  risk exists.
- **Every data view has three states:** a skeleton while loading, an `EmptyState` and an `ErrorState` with retry.
- **Components.** Give components with several props a named props type (`type XProps = {...}`) and aim for less
  than about 200 lines per component; define sub-components at module scope and move data logic into a hook or a
  helper next to it. Shared helpers live in `src/lib/`
  (formatting) or next to the feature that owns them.
- **Strings.** All UI text goes through `t('...')` in English and Tamil. Shared keys live in `src/i18n/en.ts` and
  `ta.ts`; a feature registers its own namespaced keys at import time from its `i18n.ts` module (with `addStrings`
  from `components/admin/addStrings.ts`), so lazy pages load their strings with their chunk.
- **Accessibility.** 44 px touch targets (`Button` sizes), visible focus rings (global `:focus-visible`), labelled
  charts and regions, a keyboard path for every action; ESLint `jsx-a11y` runs on every file except tests.
- **Motion.** 150-250 ms ease-out, one purposeful motion per screen; `prefers-reduced-motion` is handled in
  `index.css`.
- **Permissions.** Gate actions with `useCan('perm')` and the API's `allowed_actions`; destructive actions go through
  `ConfirmDialog` (`requireReason` for Reject).

## Gates

A change is ready when `npm run lint`, `npm run format:check`, `npm run typecheck`, `npm test` and `npm run build` all
pass. The TypeScript compiler runs in strict mode with `noUnusedLocals`, `noUnusedParameters`, `noImplicitReturns` and
`noImplicitOverride`, and `npm run build` runs it first, so deploy builds enforce it too.
