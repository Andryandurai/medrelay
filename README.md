# MedRelay — stop essential-medicine stockouts before they happen

> **All data in this project is simulated.** Facilities, people, stock and consumption are fictional. No patient data,
> no real hospital records. Impact figures are simulated outcomes on simulated data.

**Live demo:** https://medrelay-4rir.onrender.com — one-click demo accounts and a 3-minute guided demo on the login page
(the free server may take ~1 minute to wake up on the first visit).

**Challenge:** The Last-Mile Healthcare Crisis: Preventing Essential Medicine Stockouts Before They Happen · **Event:** PromptWars × Technical Community University

---

## Chosen vertical

**Societal Benefit — public-health supply chains.** MedRelay is a decision-support platform for a district health
network (one drug warehouse, a district hospital, community health centres and primary health centres) that keeps
essential medicines available where patients need them, while cutting waste from expiry.

## The problem: root challenge, user needs, core objectives

**Root challenge.** A patient needs an essential medicine and the pharmacy shelf is empty, while a facility a few
kilometres away holds the same medicine unused, sometimes close to expiry. Nobody can **see** network-wide stock,
**predict** shortages early enough, or **coordinate** a safe transfer in time.

**User needs.**

| User | Needs |
|---|---|
| District Drug Officer / Supply Officer | One view of risk across facilities; safe, explainable transfer and purchase decisions; budget control |
| Facility pharmacists | Early warning for their own stock; a simple way to request, dispatch and receive transfers |
| Warehouse manager | Lead-time-aware purchase planning; cold-chain awareness |
| Auditor | A trustworthy record of who approved what and why |

**Core objectives** (each implemented, tested and traced in
[`docs/PROBLEM-STATEMENT-COVERAGE.md`](docs/PROBLEM-STATEMENT-COVERAGE.md)):
1. **Predict** which medicine runs out where and when, with confidence ranges.
2. **Find** surplus and stock that will expire unused.
3. **Recommend** safe transfers that respect shelf life, cold chain, distance and the donor's own safety stock.
4. **Plan** purchases for what transfers cannot cover, with lead times and a budget.
5. **Explain** every recommendation, and keep **people in charge**: authorised roles approve; everything is audited.

## Approach and logic

MedRelay is built around one loop: **See → Predict → Decide → Explain → Approve and act → Learn.**

- **Forecast demand per facility × medicine.** Medicine demand at small centres is mostly zero days with occasional
  bursts, so each series is classified (ADI/CV²) and candidate models are backtested on rolling origins
  (Holt-Winters, simple exponential smoothing, moving average, seasonal naïve, Croston-SBA, TSB). Prediction bands
  (P10/P50/P90) come from backtest residuals with split-conformal calibration.
- **Turn forecasts into stockout risk.** A 1,000-path Monte Carlo simulation over 60 days, including incoming
  shipments, gives the probability of a stockout within 7/14/30 days and a stockout-date range, not a single guess.
- **Project expiry first-expiry-first-out (FEFO)** to see exactly which units will expire unused and their ₹ value.
- **Compute what each facility can safely share** — never its own safety stock.
- **Optimise transfers** with Google OR-Tools CP-SAT: minimise VED-weighted shortfall, expected waste and trip cost,
  subject to shelf life on arrival, usable-before-expiry, cold chain, distance and minimum-quantity constraints.
  Every proposal carries a constraint checklist and the alternatives the optimiser rejected, with the binding reason.
- **Plan procurement after transfers** with a max–min policy and safety stock z·σ·√L, prioritised V → E → D and ABC
  under a budget.
- **Explain with facts first:** a facts object → templates (English/Tamil) → an optional Gemini rewrite behind a
  numeric guard that rejects any number not present in the facts (a membership check: it does not prove which fact a
  number belongs to, so cards and tables are always built from the data directly).
- **Human in the loop:** engines only propose. Officers/admins approve (with a value threshold), pharmacists dispatch
  and receive, and every transition is written to a tamper-evident, hash-chained audit log.

## How the solution works

```mermaid
flowchart LR
  U[Officers · Pharmacists · Warehouse · Auditor] -->|HTTPS + JWT| SPA[React + TypeScript app]
  SPA -->|REST /api/v1| API[FastAPI · role + facility scoping · audit · security headers]
  API --> P
  subgraph P[Engine pipeline, run per simulated day]
    V[Validate data quality] --> F[Forecast] --> R[Monte Carlo risk] --> E[FEFO expiry] --> S[Surplus] --> SP[Outbreak signals] --> O[CP-SAT transfers] --> PR[Procurement] --> X[Explain] --> N[Alerts]
  end
  API --> DB[(SQLite, seeded + pre-computed at build)]
  API --> SIM[Simulator: district network · demand · time machine · scenarios · impact]
  X -. optional, guarded .-> G[Gemini API]
```

1. **Data.** A simulated district (13 facilities, 20 essential medicines from India's NLEM 2022, 365 days of history,
   batches with expiry, routes, lead times) is generated deterministically and stored in SQLite. The challenge's own
   example (Facilities A/B/C × Medicines X/Y/Z) is reproduced exactly as **Scenario 0**.
2. **Pipeline.** Ten engine steps run in order (above). Every output is tagged with its engine run id, so any number on
   screen can be traced back to the run that produced it (`GET /api/v1/trace/...`).
3. **Workflow.** A proposal moves PROPOSED → APPROVED → DISPATCHED → IN_TRANSIT → RECEIVED → CLOSED; each step re-checks
   constraints against current stock, updates the stock ledger and writes the audit log. Transfer notes and purchase
   orders are generated as PDFs.
4. **Learn.** A time machine advances simulated days; a scenario lab injects a fever outbreak, a supplier delay, a
   flood, a cold-chain failure or a data gap; an impact simulator replays 90 days under three policies (reactive
   ordering, static max–min, MedRelay) with identical demand.
5. **Interface.** Command Centre (KPIs, Network Pulse map, AI briefing), Medicine detail (forecast band, stockout
   marker, "Why" panel, what-if sliders, backtest), Redistribution Studio (checklist, alternatives considered,
   approve/reject), Transfers board and trip plan, Expiry Radar, Procurement planner, Time Machine & Scenario Lab,
   Impact (with 20-replication intervals on request), Models (calibration, outbreak detectors), How it works (every
   engine with live numbers), Data & trust (uploads, data quality, audit-chain verification), Audit, and the
   **Ask MedRelay** copilot (Ctrl + /) — in English or Tamil, light or dark.

**Try it in 3 minutes:** open the live demo → *Start guided demo*, or sign in as **Admin** → Facility A is critical on
Medicine X (stockout in ~4 days) → open it to see the forecast and *Why* → Redistribution Studio shows **B → A** using
B's soon-expiring batch, with every constraint ticked → switch to **Officer** and approve → **Pharmacist B** dispatches,
**Pharmacist A** receives → Time Machine +7 days: A never runs out → Impact compares 90 simulated days of policies.

## Assumptions

- **Simulated data only.** Facility names, people, coordinates (inside a fictional district in Tamil Nadu), stock,
  consumption and costs are fictional. Unit costs and pack sizes are simulated.
- **Medicine catalogue:** 20 items from India's NLEM 2022; 13 were checked against the NLEM text, the rest from best
  knowledge (listed in `docs/DECISIONS.md`).
- **Demand model:** negative-binomial daily demand × facility size × weekday × season (fever/respiratory rise Oct–Dec,
  diarrhoea rise Apr–Jun) × occasional simulated outbreaks; the Scenario 0 series use the challenge's stated rates.
- **Supply:** the warehouse replenishes facilities monthly with a 7-day lead time and is replenished by suppliers with
  simulated lead times; the district warehouse supplies the network and is not itself a transfer donor or receiver.
- **Policy defaults** (editable in Settings): 95 % service level (z = 1.65), 14-day redistribution horizon, 60 km
  maximum transfer distance, 15 days minimum shelf life on arrival, 4 h maximum cold-chain transit, ₹50,000 officer
  approval threshold.
- **The time machine applies only routine replenishment;** MedRelay's proposals and purchase orders still need human
  approval, so advancing days without approving shows new risks building up — by design.
- **AI is optional.** Without an API key, explanations come from templates and the copilot uses rule-based language
  understanding; with a Gemini key, wording is AI-assisted but numbers are still guarded. No clinical advice and no
  therapeutic substitution are ever given.
- **Deployment:** one container with SQLite (single instance). The free hosting tier has a small CPU share, so heavy
  simulations (time machine, recompute, impact replications) take longer online than locally.

## Evaluation focus areas

| Area | What MedRelay does | Evidence |
|---|---|---|
| **Problem statement alignment** | Every line of the challenge is traced to a feature, endpoint, screen, test and measured number: **20 MET, 1 PARTIAL** core rows; the executable matrix passes **13/13** checks on a fresh seed. The challenge's example table is reproduced exactly and its expected outcomes are asserted: A critical on X with proposal B→A, B critical on Y with A→B, C's near-expiry Z offered to B, no donor below safety stock | [`docs/PROBLEM-STATEMENT-COVERAGE.md`](docs/PROBLEM-STATEMENT-COVERAGE.md), `scripts/verify_problem_statement.py`, `backend/app/tests/problem_statement/` |
| **Code quality** | Layered, modular backend (`api/` routers · `engines/` pipeline steps with one `run_step(ctx)` contract · `services/` workflow · `sim/` simulator · `db/` models · `core/` config, auth, middleware); **mypy: 0 errors in 96 files**; **ruff: 0 findings**, with the complexity cap (C901, at most 15) and module, class and package docstrings enforced; **`ruff format`** and **Prettier** checked in CI; **ESLint** (typescript-eslint, react-hooks, jsx-a11y): 0 errors, 0 warnings; bandit: no high/medium issues in application code; strict TypeScript; a shared UI design system; every design decision recorded | [`docs/evaluation/code-quality.md`](docs/evaluation/code-quality.md), [`ARCHITECTURE.md`](ARCHITECTURE.md), [`CONTRIBUTING.md`](CONTRIBUTING.md), [`frontend/README.md`](frontend/README.md), [`docs/DECISIONS.md`](docs/DECISIONS.md), [`docs/API.md`](docs/API.md) |
| **Security** | argon2 password hashing; JWT (HS256 with exp/iss/aud checks; a random secret if none is configured); **login rate limiting** (429 + Retry-After); role-based permissions **and** facility scoping on every endpoint; **Content-Security-Policy** with hashed inline script (0 violations in a real browser) plus security headers; 3 MB body limit; errors never leak internals; non-root container; demo accounts only in demo mode; validated CSV uploads; hash-chained audit log with verification; LLM numeric guard and no personal data sent to any provider. Scans: pip-audit **0 known vulnerabilities**, secrets scan of the full history clean | [`docs/evaluation/security.md`](docs/evaluation/security.md) (threat model), `scripts/security_scan.ps1`, `backend/app/core/` |
| **Efficiency** | Vectorised NumPy Monte Carlo; CP-SAT with time limits and a greedy fallback; database and engine outputs pre-computed at image build; SQL indexes and trimmed payloads (e.g. the risk list decoded JSON **941 KB → 23 KB**); gzip (e.g. `/risks` **143 KB → 10 KB** on the wire); immutable caching of hashed assets; lazy-loaded map and charts | [`docs/evaluation/efficiency.md`](docs/evaluation/efficiency.md), `scripts/bench_api.py` |
| **Testing** | **1,321 backend tests** (unit, property-based with Hypothesis, API, engine integration, Scenario 0 end to end, an **access-control matrix of 73 routes × 7 principals**, the named quality tests); backend coverage **96.6 % of lines, 89.7 % of branches** (measured on 9 Dec 2026, before the newest test folders were added; CI measures coverage again on every push and fails below 90 %); **191 frontend tests** (Vitest, 44 files; 88.8 % of lines, CI gate 86 %); **34 Playwright end-to-end tests** in a real browser, run locally (demo script, role permissions, every page, the copilot, model, what-if, trip-plan and data-trust screens in English, Tamil, dark mode and at phone width, and an axe-core accessibility audit of every route); live smoke test; **CI** on every push (ruff lint and format, mypy, bandit, pip-audit, pytest + coverage gate; ESLint, Prettier, type-check, Vitest + coverage gate, build, npm audit) | [`docs/evaluation/testing.md`](docs/evaluation/testing.md), `.github/workflows/ci.yml`, `e2e/tests/`, `scripts/smoke.py` |
| **Accessibility** | **axe-core: 0 WCAG 2.0 / 2.1 / 2.2 A and AA violations on 124 page audits** (login and every route, admin and pharmacist, light and dark, English and Tamil, in a real browser; part of the local Playwright suite, last run on 10 Dec 2026, not in CI); ESLint jsx-a11y with 0 warnings, checked by CI on every push; WCAG 2.2 AA contrast for the colour tokens; risk shown by icon + text, never colour alone; keyboard use with visible focus, including the maps; a title and an `h1` on every page; reduced-motion fallbacks for every animation; text summaries for charts; 44 px touch targets; English and Tamil | [`docs/ACCESSIBILITY.md`](docs/ACCESSIBILITY.md), `e2e/tests/a11y.spec.ts`, `frontend/src/index.css` |

## Technical depth (measured on the simulated seed; methods and limitations in [`docs/engines/`](docs/engines/))

| Engine | Technique | Result |
|---|---|---|
| Forecasting | Per-series choice among six models gated by demand class (class default kept unless another is ≥ 5 % better), rolling-origin backtests, pinball loss / CRPS, one-sided split-conformal calibration, Diebold-Mariano test | On unseen days (walk-forward holdout): beats seasonal naïve by a median **21.5 %** (92 % of series positive); P90 coverage **0.884 → 0.900** with calibration. Honest negatives: per-series selection only ties a simpler per-class rule; the significance test is indicative (about a 10 % test at nominal 5 %) |
| Stockout risk | 1,000-path Monte Carlo, incoming stock included | Probability + date range (P10–P90) per facility × medicine |
| Redistribution | OR-Tools CP-SAT with greedy baseline on the same data; "alternatives considered" with binding reasons | CP-SAT objective **11.5 % lower** than greedy (31 vs 48 trips), but not better on everything: 392 vs 391 units unmet, 7 vs 5 units of waste |
| Trip bundling | OR-Tools pickup-and-delivery vehicle routing | Multi-stop trips with savings vs one trip per transfer |
| Outbreak signal | Four detectors (Kulldorff space-time scan, CUSUM, EWMA, cluster rule) scored on simulated ground truth; best F1 selected | **EWMA** selected: precision 0.92, recall 1.00; stored rows (EWMA + rule) 0.85 / 1.00. In-sample (one seed, 5 outbreaks); the scan's null is slightly anti-conservative (look-ahead removed in review) |
| Impact | 90-day counterfactual replay, 3 policies, same demand (common random numbers), 20 replications | vs static max–min: **−18.25 stockout days** (95 % CI −20.4 to −16.1), better in 20 of 20 replications, at about **₹3,258 of transport per stockout day avoided** (the baselines spend nothing on transport). The gain comes from transfers; the forecast step alone is slightly worse at 90 days |
| Copilot | Read-only tools, rule-based EN/Tamil understanding, optional guarded Gemini | Intent accuracy **0.978** on questions phrased like the examples, but only **0.68** on blind paraphrases; 2 of 6 blind clinical paraphrases refused (keyword detector) |
| Audit trust | SHA-256 hash-chained audit log + HMAC-signed checkpoint receipt kept outside the system | Any edited or deleted row breaks verification at that id; a full rewrite by someone with database access is caught only with the receipt |

## Demo accounts (password `Demo@12345`, demo mode only)

The password is public on purpose, so that anyone can try the demo: the six people are fictional and all data is
simulated. The accounts work only while `DEMO_MODE=true`; with `DEMO_MODE=false`, demo sign-in is refused (403), demo tokens
issued earlier are rejected (401) and the demo-cards endpoint returns 404. The token signing key (`JWT_SECRET`) comes from the platform's secret store (on
Render it is generated). Security model: [`docs/evaluation/security.md`](docs/evaluation/security.md); reporting a
vulnerability: [`SECURITY.md`](SECURITY.md).

| Login | Persona | Shows |
|---|---|---|
| admin@medrelay.demo | Dr. Kavya Raman, District Drug Officer | Everything; approvals above threshold; time machine; scenario lab; impact; audit |
| officer@medrelay.demo | Arun Prakash, District Supply Officer | Approves transfers under the threshold; procurement planner; AI briefing |
| pharmacist.a@medrelay.demo | Fathima S., Facility A (District HQ Hospital) | Medicine X critical; requests transfers; confirms receipt |
| pharmacist.b@medrelay.demo | Ravi K., Facility B (CHC) | Donor side: near-expiry X batch; dispatches; Y critical |
| warehouse@medrelay.demo | Selvi M., Warehouse Manager | Warehouse stock, lead times, purchase orders |
| auditor@medrelay.demo | N. Iyer, Auditor | Read-only everything + full audit log |

## Run locally (Windows, no Docker needed)

```powershell
copy .env.example .env          # DEMO_MODE=true; GEMINI_API_KEY optional
scripts\dev.ps1                 # venv, install, seed, API on :8000 + Vite on :5173
```

Tests: `scripts\test.ps1`; coverage: `scripts\coverage.ps1`; security scans: `scripts\security_scan.ps1`;
problem-statement checks: `python scripts/verify_problem_statement.py`; end to end: see `e2e/README.md`; smoke test
against any deployment: `python scripts/smoke.py <URL>`. With Docker:
`docker build -t medrelay . && docker run -p 8080:8080 medrelay`. On Linux or macOS, the setup steps are in
[`CONTRIBUTING.md`](CONTRIBUTING.md).

## Testing

| Layer | Tests | Command (after the setup above) |
|---|---|---|
| Backend: unit, property-based (Hypothesis), API, engine integration, Scenario 0 end to end and the access-control matrix (73 routes × 7 principals) | 1,321 | `cd backend && python -m pytest app/tests -q` |
| Frontend components (Vitest and Testing Library) | 191 | `cd frontend && npm ci && npx vitest run --coverage` |
| Browser end to end (Playwright on the installed Microsoft Edge, local only), including the axe-core accessibility audit | 34 | `cd e2e && npm ci && npx playwright test`, with the app served on :8000 (see [`e2e/README.md`](e2e/README.md)) |

The commands run on Windows, Linux and macOS (bash, zsh, cmd or PowerShell 7). On Windows, `scripts\test.ps1` runs
every gate in one go and `scripts\coverage.ps1` reports backend branch coverage. CI (`.github/workflows/ci.yml`)
runs the backend gates, the suite under branch coverage (at least 90 %) and the frontend checks (ESLint with the
jsx-a11y rules, Vitest with at least 86 % of lines) on every push. Playwright, with its axe-core accessibility sweep,
is a local step: it drives the installed Microsoft Edge against the served app.
Strategy, results and known gaps: [`docs/evaluation/testing.md`](docs/evaluation/testing.md).

## Deploy

One container serves the app and the API. The live demo runs on **Render** from `render.yaml` (Docker, free plan,
health check, generated JWT secret, auto-deploy on every push) — see [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).

## Project structure

```
backend/app/   api/v1 (routers) · engines (pipeline steps, explain, copilot) · services (transfers, PDF, audit, uploads)
               sim (network, demand, history, scenarios, time machine, impact) · db (models, seed) · core (config, auth,
               RBAC, middleware) · tests
frontend/src/  pages · components (design system, map, charts, Why panel, checklist) · api (typed client + hooks) · i18n (EN/TA)
e2e/           Playwright end-to-end tests
docs/          problem-statement coverage, evaluation evidence (evaluation/), engine write-ups (engines/), API, decisions, change log
```

How the code is organised, the layers and the extension contracts: [`ARCHITECTURE.md`](ARCHITECTURE.md). Setup,
commands, product rules and quality gates for changes: [`CONTRIBUTING.md`](CONTRIBUTING.md). Reporting a
vulnerability: [`SECURITY.md`](SECURITY.md).

## Limitations and future work

Single-instance SQLite (PostgreSQL-ready schema); free-tier hosting is slow for heavy simulations; uploads accept CSV
(not .xlsx); Tamil wording should be reviewed by a native speaker; real inventory data would come in through the CSV
upload path; future: Hindi UI, notifications, supplier reliability tracking, multi-district scale.

## License

MIT — see [LICENSE](LICENSE).
