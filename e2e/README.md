# MedRelay end-to-end tests (Playwright)

Real browser, real backend, built SPA. Simulated data only. Uses the **installed Microsoft Edge**
(`channel: "msedge"`, headless, fresh temporary profile per run): no browser downloads, and it never
touches Edge windows you have open.

## Run (PowerShell, Windows)

```powershell
# 1. Build the SPA (the backend serves frontend/dist)
cd C:\Users\Andry\Projects\medrelay\frontend; npm run build

# 2. Start the backend from a fresh copy of the seed DB (Scenario 0)
cd C:\Users\Andry\Projects\medrelay\backend
Remove-Item data\medrelay.db* -ErrorAction SilentlyContinue
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 3. In another terminal
cd C:\Users\Andry\Projects\medrelay\e2e
npm install          # once; @playwright/test is pinned
npx playwright test  # all specs, one worker (they share one simulated world)
```

`MEDRELAY_URL` overrides the base URL (default `http://127.0.0.1:8000`). Every spec starts with
`POST /api/v1/sim/reset` as the demo admin (retried briefly: on Windows the reset can fail with a 500
while another request still holds the SQLite file).

## Specs

| Spec | What it checks |
| --- | --- |
| `tests/demo-flow.spec.ts` | Plan 9.1 steps 1-8: demo-card login, Command Centre (A critical on X, B critical on Y, KPIs, map markers, briefing, top risks), A x X forecast and Why drivers, Studio proposals B->A (X), A->B (Y), C->B (Z) with the constraint checklist, Officer approves (transfer note PDF downloads), Pharmacist B dispatches, Pharmacist A receives, audit log, Time Machine +7 days (A x X not CRITICAL), fever outbreak + 2 days (OUTBREAK signal), Impact (three policies or the not-available state). Writes the screenshots in `docs/screenshots/`. |
| `tests/rbac.spec.ts` | A pharmacist cannot approve (no button, API 403); an auditor cannot change anything (read-only UI, 403 on every write). |
| `tests/pages.spec.ts` | Every sidebar page for admin and Pharmacist A: no console errors, no error screen, no horizontal overflow at 1366 px; officer can reach Approve at 390 px; dark mode tiles and Tamil strings. |
| `tests/depth.spec.ts` | The depth screens, each checked against the API response the page received: copilot "Where can Facility A get Medicine X?" (availability answer, one card per API card); what-if on A x X (demand x1.5 raises P(stock-out within 7 days)); Studio "Alternatives considered" for B->A (X) (every other donor with its reason); Models calibration diagram and backtest viewer (plus the `/models?facility_id&medicine_id#backtest` deep link); How it works (one engine card per engine with live numbers); Data & trust (audit chain intact, stock_count template download, dry-run upload with a validation report, Apply disabled on errors); Impact (both baselines, then the 20-replication intervals); Transfers trip plan after the Scenario 0 approvals (vans, savings, baseline, optimality badge). Then the new screens for admin and Pharmacist A at 1366 and 390 px (no console errors, no overflow, trace and copilot drawers below the ribbon) and in dark mode + Tamil + reduced motion (no raw keys, nothing animating). Writes screenshots 11-18 in `docs/screenshots/`. |

Failures keep a screenshot and a trace in `test-results/` (git-ignored).
