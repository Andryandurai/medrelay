# MedRelay end-to-end tests (Playwright)

Real browser, real backend, built SPA. Simulated data only. Uses the **installed Microsoft Edge**
(`channel: "msedge"`, headless, fresh temporary profile per run): no browser downloads, and it never
touches Edge windows you have open.

## Run (PowerShell, Windows)

From the repository root:

```powershell
# 0. Once: build the seed database (scripts\dev.ps1 from the repository root also does it)
cd backend; .venv\Scripts\python.exe -m app.db.seed_demo --out data\seed.db; cd ..

# 1. Build the SPA (the backend serves frontend/dist)
cd frontend; npm run build; cd ..

# 2. Start the backend from a fresh copy of the seed DB (Scenario 0)
cd backend
Remove-Item data\medrelay.db* -ErrorAction SilentlyContinue
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 3. In another terminal, from the repository root
cd e2e
npm install          # once; @playwright/test is pinned
npx playwright test  # all specs, one worker (they share one simulated world)
```

`MEDRELAY_URL` overrides the base URL (default `http://127.0.0.1:8000`). Every spec starts with
`POST /api/v1/sim/reset` as the demo admin (retried briefly: on Windows the reset can fail with a 500
while another request still holds the SQLite file).

## Specs

| Spec | What it checks |
| --- | --- |
| `tests/a11y.spec.ts` | Accessibility with axe-core (`@axe-core/playwright`): the login page and every navigation route, plus a facility, a medicine detail and the 404 page, for the admin and for Pharmacist A (who also sees the no-access page), in light and dark, English and Tamil (124 page audits). Each page must have zero WCAG 2.0, 2.1 and 2.2 level A and AA violations. |
| `tests/demo-flow.spec.ts` | Demo script steps 1-8: demo-card login, Command Centre (A critical on X, B critical on Y, KPIs, map markers, briefing, top risks), A x X forecast and Why drivers, Studio proposals B->A (X), A->B (Y), C->B (Z) with the constraint checklist, Officer approves (transfer note PDF downloads), Pharmacist B dispatches, Pharmacist A receives, audit log, Time Machine +7 days (A x X not CRITICAL), fever outbreak + 2 days (OUTBREAK signal), Impact (three policies or the not-available state). Writes the screenshots in `docs/screenshots/`. |
| `tests/rbac.spec.ts` | A pharmacist cannot approve (no button, API 403); an auditor cannot change anything (read-only UI, 403 on every write). |
| `tests/pages.spec.ts` | Every sidebar page for admin and Pharmacist A: no console errors, no error screen, no horizontal overflow at 1366 px; officer can reach Approve at 390 px; dark mode tiles and Tamil strings. |
| `tests/analytics-screens.spec.ts` | The analytics screens, each checked against the API response the page received: copilot "Where can Facility A get Medicine X?" (availability answer, one card per API card); what-if on A x X (demand x1.5 raises P(stock-out within 7 days)); Studio "Alternatives considered" for B->A (X) (every other donor with its reason); Models calibration diagram and backtest viewer (plus the `/models?facility_id&medicine_id#backtest` deep link); How it works (one engine card per engine with live numbers); Data & trust (audit chain intact, stock_count template download, dry-run upload with a validation report, Apply disabled on errors); Impact (both baselines, then the 20-replication intervals); Transfers trip plan after the Scenario 0 approvals (vans, savings, baseline, optimality badge). Then the same screens for admin and Pharmacist A at 1366 and 390 px (no console errors, no overflow, trace and copilot drawers below the ribbon) and in dark mode + Tamil + reduced motion (no raw keys, nothing animating). Writes screenshots 11-18 in `docs/screenshots/`. |

Failures keep a screenshot and a trace in `test-results/` (git-ignored).
