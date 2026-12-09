# Judging parameter: Testing

Branch `params/testing` (from `574c525`). Written 9 Dec 2026, 22:35-23:50 IST. Simulated data only.

What a judge can check in a few minutes:

| Claim | Evidence (measured on this branch) | Reproduce |
|---|---|---|
| Every API route has a declared access policy, and the code enforces it for every role | **73 routes x 7 principals = 511 RBAC cases, 511 pass.** A new route without a policy entry fails the build. | `pytest app/tests/params_testing/test_rbac_matrix.py` |
| Pharmacists are confined to their own facility | 21 cross-facility probes (403 for an explicit other facility, 404 for hidden objects), each paired with a passing admin control request; list endpoints filtered | `pytest app/tests/params_testing/test_rbac_scope.py` |
| Every test named in plan Section 13 exists with real assertions | 9 / 9 names present (table in section 3) | `pytest app/tests/params_testing -k "scenario0_end_to_end or ledger_reconciles or redistribution_constraints or risk_monotonic or fefo_projection or procurement_after_transfers or numeric_guard or rbac_matrix or state_machine"` |
| Backend test suite | **1,160 tests** (547 before this package, 613 added): **1,160 passed, 0 failed, 0 skipped** in 9 min 38 s (final run, 9 Dec 2026 23:30-23:40 IST) | `python -m pytest app/tests -q -p no:cacheprovider -o addopts=""` (from `backend\`), `scripts\test.ps1`, or CI |
| Branch coverage of the backend | **96.6 % of lines, 89.7 % of branches** (coverage.py combined 95.0 %; before this package 95.9 % / 88.6 % / 94.3 %). Target was >= 85 % lines. | `scripts\coverage.ps1` |
| Continuous integration | `.github/workflows/ci.yml`: backend (ruff, pytest + coverage, bandit) and frontend (tsc, Vitest, build) on every push and pull request | GitHub Actions |

---

## 1. Test pyramid

| Layer | Tool | Count | Where |
|---|---|---|---|
| Unit (pure functions, no DB) | pytest | 340 | every `backend/app/tests/<slice>/` |
| Property-based | pytest + Hypothesis | 16 test functions (this package: 6-200 generated examples each) | `engines1`, `engines2`, `depth_optim`, `depth_copilot`, `params_testing` |
| Engine / database integration (real SQLite, synthetic world or the full Scenario-0 seed) | pytest | 126 | `engines1`, `engines2`, `sim`, `insights`, `depth_trust`, `params_testing` |
| API (FastAPI `TestClient`, real routing, auth and DB) | pytest | 676 (511 of them are the RBAC matrix) | every slice, `params_testing` |
| Scenario 0 end to end (problem statement table -> risks -> proposals -> approval -> dispatch -> receipt -> audit) | pytest | 2 | `params_testing/test_plan_section13.py::test_scenario0_end_to_end`, `depth_optim/test_seeded.py::test_plan_after_approving_scenario0` |
| Frontend component / unit | Vitest + Testing Library (jsdom) | 22 files, 88 `it`/`test` blocks | `frontend/src/**/*.test.ts(x)` |
| Browser end to end | Playwright on the installed Microsoft Edge | 3 specs, 9 tests (`demo-flow`, `rbac`, `pages`) | `e2e/tests/` (local only, see section 6) |

**Backend total: 1,160 collected tests** (`pytest app/tests --collect-only -q`). The layer split is a heuristic
over the collected items: Hypothesis-decorated -> property; uses a `TestClient` fixture -> API; uses a database
or seed fixture -> integration; otherwise unit. Some "unit" tests in the depth packages use module fixtures that
build small worlds, so the integration count is a lower bound.

### What the new package adds (`backend/app/tests/params_testing/`, 613 tests)

| File | Tests | What it proves |
|---|---|---|
| `test_rbac_matrix.py` | 513 | Plan `test_rbac_matrix`: every route x every principal; table <-> code guard consistency; no route without a policy |
| `test_rbac_scope.py` | 23 | Pharmacist facility scope: 21 cross-facility probes, list filtering, requester-may-cancel rule |
| `test_plan_section13.py` | 8 | The other eight plan Section 13 tests by name (Scenario 0 end to end through the API, Hypothesis properties) |
| `test_api_error_contract.py` | 44 | 404 / 422 / 409 error branches of 20 routers return JSON `{"detail"}`, never a 5xx; failed actions change nothing |
| `test_auth_tokens.py` | 11 | Forged, expired, unsigned (`alg=none`), wrong-secret, sub-less and unknown-user tokens -> 401; the JWT role claim is not trusted (DB role wins); login errors do not reveal which part was wrong |
| `test_pipeline_and_services.py` | 6 | Pipeline error paths (skipped / error / PARTIAL / FAILED, savepoint rollback, unrelated import errors re-raised) and transfer-service error branches (threshold, wrong facility, short receipt, auto-progress) |
| `test_trace_and_uploads.py` | 2 | `/trace` for all 5 subject types with pharmacist redaction; CSV upload round trip (template -> validate -> apply -> 409 on re-apply; broken rows; 413 oversize) |
| `test_app_shell.py` | 5 | SPA fallback serves the build and never a file outside it (4 path-traversal probes); unknown `/api/*` is a JSON 404; health degrades (sim_date null) instead of failing; seed CLI; Reset-demo copy incl. the Windows file-lock fallback |
| `test_procurement_po.py` | 1 | Purchase orders: 422 / 404 / 409 (budget, already ordered) branches, PO PDF, and the pharmacist scope on POs (no line for their facility -> not listed, PDF 404) |

All of them run on a seed built once per session by the real CLI (`python -m app.db.seed_demo --out <tmp>/seed.db`)
and copied per test, so they never touch `backend/data/`, and state-changing requests never leak between tests.

---

## 2. RBAC matrix (plan Section 13 `test_rbac_matrix`)

**Method.** `test_rbac_matrix.py` discovers every route the FastAPI app serves (`fastapi.routing.iter_route_contexts`,
so routes of included routers are expanded; `HEAD` folded into `GET`) and checks it against an explicit table,
`POLICY`, with one entry per `METHOD path`: who is allowed, how the API enforces it (`public`, `login`, `perm`,
`roles`, `handler`), the request to send, and a note. Three tests guard the table:

1. `test_every_route_has_a_policy` fails if the app serves a route that has no entry (or the table names a route
   that no longer exists). A new endpoint cannot ship without an access decision.
2. `test_policy_agrees_with_route_guards` walks each route's dependency tree and compares the table with the guard
   that actually protects it (`require_permission(p)` -> the roles holding `p` in `app.core.rbac.PERMISSIONS`;
   `require_roles(...)`; `get_current_user`). Public routes must have no login dependency; `handler` rules may only
   narrow the guard (facility, requester, either-of-two permissions), never widen it.
3. `test_rbac_matrix[route | principal]` sends the request as anonymous and as each of the 6 demo accounts
   (admin, officer, pharmacist A, pharmacist B, warehouse, auditor) and asserts: anonymous -> **401** on every
   non-public route; a disallowed account -> **403**; an allowed account -> never 401/403, never 5xx.

State-changing requests run on a fresh copy of the seed per case; read-only requests share one copy. Eight routes
deliberately use a harmless dummy id or out-of-range parameter for the allowed accounts (`POST /sim/advance?days=0`
and `POST /sim/impact?days=1` -> 422, `POST /procurement/po` with no suggestions -> 422, `POST /sim/scenarios/<unknown>`,
`POST /uploads/<unknown>/apply`, `GET /uploads/<unknown>`, `GET /audit/chain/1` and a PO PDF that does not exist
-> 404), so the matrix does not run a 90-day simulation or change real data; the guard runs before parameter
validation and the lookup, so these still prove the access decision. Dispatch and receive of a still-PROPOSED
transfer give 409 to the allowed accounts (wrong state, right person). The SPA shell is 404 for everyone when the
frontend is not built.

**Size and result (measured 9 Dec 2026, 22:47 IST): 73 routes x 7 principals = 511 cases, 511 passed**, plus the 2
table tests. Observed status codes: 310 x 200, 109 x 403, 65 x 401, 19 x 404, 4 x 409, 4 x 422, 0 x 5xx
(set `MEDRELAY_RBAC_REPORT=<file.json>` to dump the full observed matrix).

| Policy (number of routes) | anon | admin | officer | pharm. A | pharm. B | warehouse | auditor |
|---|---|---|---|---|---|---|---|
| Public: health, login, demo-account picker, OpenAPI / Swagger / ReDoc, SPA shell (8) | yes | yes | yes | yes | yes | yes | yes |
| Any logged-in user; pharmacists facility-scoped inside the handler (38) | 401 | yes | yes | yes | yes | yes | yes |
| Admin only: `sim:control`, `settings:manage`, `medicine:edit`, `impact:run`, `upload:manage` (8) | 401 | yes | 403 | 403 | 403 | 403 | 403 |
| `audit:read` (incl. checkpoint) and uploads history / detail / evaluation (7) | 401 | yes | 403 | 403 | 403 | 403 | yes |
| Approvers: proposal edit / approve / reject, transfer cancel, `engine:recompute`, `procurement:manage` (6) | 401 | yes | yes | 403 | 403 | 403 | 403 |
| `briefing:read`; solver stats (2) | 401 | yes | yes | 403 | 403 | yes | yes |
| `proposal:create` (1) | 401 | yes | yes | own facility | own facility | 403 | 403 |
| Routing plan (1) | 401 | yes | yes | 403 | 403 | yes | 403 |
| Dispatch the Scenario-0 transfer X: B -> A (permission + donor facility) (1) | 401 | yes | 403 | 403 | yes | 403 | 403 |
| Receive the same transfer (permission + receiving facility) (1) | 401 | yes | 403 | yes | 403 | 403 | 403 |

**Facility scope** (`test_rbac_scope.py`, 23 tests). Pharmacist A asking for Facility B: 403 on facility detail,
forecast, backtest, what-if, and the `facility_id` filter of inventory, risks, expiry, model evaluation and data
quality; 403 when requesting a transfer *to* another facility; **404** (deliberately hidden, so ids cannot be
probed) for a proposal, its check, alternatives, transfer note PDF, trace, explanation, alert, cancel, dispatch and
receive when Facility A is not a party. Every denial is paired with the same request by the admin, which succeeds,
so the 403/404 comes from the scope and not from a missing object. Lists (risks, inventory, model metrics, expiry,
quality issues, signals, alerts, procurement suggestions, proposals, transfers) never contain another facility.
The requester of a transfer request may cancel it; warehouse staff may not.

**Policy holes found: none.** Every route enforced exactly the declared policy, and no request returned a 5xx.
Observations recorded for the owners (not holes):

* Scope semantics differ by endpoint: risks/expiry/inventory/forecast return 403 for an explicit other
  `facility_id`, but `GET /procurement/suggestions?facility_id=<other>` silently returns the pharmacist's own
  facility and `GET /proposals?facility_id=<other>` returns only proposals between the two facilities. No data
  leaks, but docs/API.md states "403 for an explicit other facility_id" as a general rule.
* `GET /auth/demo-accounts` is public and returns the shared demo password while `DEMO_MODE=true`. This is by
  design (one-click demo login); with `DEMO_MODE=false` it returns 404 and demo logins are refused (403).
* `POST /audit/checkpoint` is a write gated by `audit:read`, so the read-only auditor can seal the audit hash
  chain. It changes no business data (documented in `docs/depth/trust.md`).
* `GET /api/v1/openapi.json`, `/api/v1/docs`, `/redoc` are public (API schema only, no data).
* 401 responses carry no `WWW-Authenticate: Bearer` header (RFC 7235 asks for one); clients are unaffected.

**Authentication** (`test_auth_tokens.py`): garbage, empty, wrong-secret, expired, `alg=none`, sub-less and
unknown-user tokens all get 401 on four representative routes; a pharmacist token re-signed with `role=ADMIN`
still acts as the pharmacist (the server reads the role from the database), so editing the JWT cannot escalate.

---

## 3. Plan Section 13 mapping

| Plan test (Section 13) | What it proves | This package (by name) | Also covered in the slices |
|---|---|---|---|
| `test_scenario0_end_to_end` | The problem statement's example produces the expected risks and proposals | `params_testing/test_plan_section13.py::test_scenario0_end_to_end` (API: risks A-X, B-Y critical, B-Z high; expiry B-X, C-Z -> TRANSFER; proposals X B->A, Y A->B, Z C->B with all checks; explanation; pharmacist/auditor 403 on approve; officer approves, pharmacist B dispatches, pharmacist A receives; stock +qty; audit actions; chain verifies; PDF; ledger) | `sim/test_seed.py::test_scenario0_stock_values`, `depth_optim/test_seeded.py::test_plan_after_approving_scenario0`, `engines2/test_redistribution.py` (Scenario-0 world) |
| `test_ledger_reconciles` (property) | Sum of ledger movements = on-hand stock per batch | `test_plan_section13.py::test_ledger_reconciles` (Hypothesis: random sequences of approve / dispatch / short or full receive / cancel / reject on the full seed; every batch reconciles, none negative) | `sim/test_seed.py::test_ledger_reconciles_after_seed`, `sim/test_review.py::test_ledger_reconciles_without_transfers_service` |
| `test_redistribution_constraints` (property) | Donor safety stock kept; usable before expiry; cold chain; distance; minimum quantity | `test_plan_section13.py::test_redistribution_constraints` (every engine proposal of the seed, re-derived from raw tables: route open and <= max km, donor position minus committed minus qty >= safety stock, batch shelf life on arrival >= minimum, qty <= usable before expiry, cold chain route/fridge/transit, minimum quantity) | `engines2/test_redistribution.py::test_redistribution_constraints_cpsat` and `_greedy` (Hypothesis instances) |
| `test_risk_monotonic` | More stock never increases stockout probability; more demand never decreases it | `test_plan_section13.py::test_risk_monotonic` (Hypothesis over stock, extra stock, rate, extra demand, spread; same random stream so the comparison is exact; P7 <= P14 <= P30) | `engines1/test_risk.py::test_risk_monotonic_in_stock`, `_in_demand`, `engines1/test_review_edges.py::test_risk_monotonic_property` |
| `test_fefo_projection` | Units at risk in expiry order; never negative; never above quantity | `test_plan_section13.py::test_fefo_projection` (Hypothesis, 120 examples: FEFO order, 0 <= at risk <= qty, used + at risk = qty, demand consumed once, zero demand -> everything at risk) | `engines1/test_expiry_surplus.py::test_fefo_projection_*` |
| `test_procurement_after_transfers` | Purchase quantity falls when transfers cover the need | `test_plan_section13.py::test_procurement_after_transfers` (Hypothesis, 200 examples on the max-min policy: quantity non-increasing in transfer cover; bounded reduction while still ordering; pack multiples) | `engines2/test_procurement.py::test_procurement_after_transfers` (Scenario-0 world, redistribution then procurement) |
| `test_numeric_guard` | An LLM text with an unknown number is rejected and the template is used | `test_plan_section13.py::test_numeric_guard` (guard accepts fact numbers, rejects 12; on the seed, a fabricated LLM rewrite of the A-X explanation is rejected and the exact template text is served) | `insights/test_numeric_guard.py` (6 tests) |
| `test_rbac_matrix` | Each role can and cannot reach each endpoint as specified | `params_testing/test_rbac_matrix.py::test_rbac_matrix` (511 cases) + guard tests + `test_rbac_scope.py` | `sim/test_review.py::test_rbac_matrix_and_audit` (9 routes), per-slice RBAC tests |
| `test_state_machine` | Only valid transitions are allowed; each is audited | `test_plan_section13.py::test_state_machine` (all 10 statuses x 6 actions = 60 combinations; refused ones raise `InvalidTransition` and change nothing; allowed ones write audit rows whose before/after follow `TRANSITIONS`) | `engines2/test_state_machine.py` |
| Playwright `demo-flow.spec` | Section 9.1 steps in a real browser | `e2e/tests/demo-flow.spec.ts` | local only |
| Playwright `rbac.spec` | A pharmacist cannot approve; an auditor cannot edit | `e2e/tests/rbac.spec.ts`; the API side is in the RBAC matrix above | local only |

---

## 4. Coverage

**Method.** `backend/.coveragerc`: `branch = True`, `source = app`, tests omitted, data file in `backend/tmp/`
(git-ignored), HTML in `backend/htmlcov/` (coverage.py writes a `*` `.gitignore` into it). `scripts\coverage.ps1`
runs the suite under coverage, prints the per-module table (lowest first) and writes the HTML report.

**Measured on this branch (9 Dec 2026, 22:39-23:19 IST).** *Before* = the existing 547 tests (base `574c525`)
under coverage. *After* = the same run combined (`coverage combine`, a union, identical to one run of the whole
suite) with the runs of the new package. 11,171 statements and 3,260 branches in `backend/app` (tests excluded).

| Package | Statements | Branches | Lines before | Lines after | Branches after | coverage.py "Cover" after |
|---|---|---|---|---|---|---|
| `app/api` (30 routers) | 1,606 | 348 | 97.1 % | 97.8 % | 87.4 % | 95.9 % |
| `app/core` (config, rbac, security) | 98 | 12 | 94.9 % | **99.0 %** | 91.7 % | 98.2 % |
| `app/db` (models, session, seed) | 646 | 48 | 94.6 % | **98.9 %** | 81.2 % | 97.7 % |
| `app/engines` (pipeline + 14 engines) | 3,641 | 1,064 | 97.2 % | 97.5 % | 91.8 % | 96.2 % |
| `app/engines/copilot` | 1,437 | 594 | 94.9 % | 94.9 % | 91.2 % | 93.8 % |
| `app/engines/explain` | 771 | 224 | 93.4 % | 93.4 % | 87.9 % | 92.2 % |
| `app/main.py` | 72 | 16 | 69.4 % | **83.3 %** | 75.0 % | 81.8 % |
| `app/services` (transfers, uploads, audit, pdf) | 1,262 | 422 | 94.4 % | 95.0 % | 87.0 % | 93.0 % |
| `app/sim` | 1,638 | 532 | 97.0 % | 97.0 % | 89.1 % | 95.1 % |
| **Total** | **11,171** | **3,260** | **95.9 %** | **96.6 %** | **89.7 %** | **95.0 %** |

The suite was already well covered, so the package aimed at the *critical* modules that were not:

| Module | Before | After (coverage.py "Cover") | Added by |
|---|---|---|---|
| `app/api/v1/engine.py` (recompute, run log) | 72.7 % | **100 %** | RBAC matrix |
| `app/core/rbac.py` | 92.0 % | **100 %** | `test_auth_tokens.py` (missing/invalid/unknown-user tokens, role helpers) |
| `app/core/security.py` | 92.3 % | **100 %** | `test_auth_tokens.py` |
| `app/engines/pipeline.py` (error paths) | 80.6 % | **97.8 %** | `test_pipeline_and_services.py` |
| `app/db/session.py` (reset demo, lock fallback) | 78.6 % | **94.9 %** | `test_app_shell.py` |
| `app/db/seed_demo.py` (CLI) | 77.6 % | **92.8 %** | `test_app_shell.py` |
| `app/main.py` (SPA fallback, health) | 63.6 % | **81.8 %** | `test_app_shell.py` |
| `app/services/transfers.py` | 93.5 % | **96.4 %** | `test_pipeline_and_services.py`, scope and matrix tests |
| `app/api/v1/audit.py`, `availability.py`, `dashboard.py`, `transfers.py` | 90.6-94.9 % | 92.9-98.3 % | matrix, error contract |

The new package on its own covers 70.8 % of the backend and 89.8 % of the routers (`app/api`).

**Lowest after** (and why): `engines/copilot/llm.py` 78.3 % and `engines/explain/llm.py` 80.0 % (the live Gemini
calls; tests run with no API key by design, the guard and fallbacks are covered), `main.py` 81.8 % (router
import-failure branches run at import time), `api/v1/refs.py` 82.8 %, `sim/stock.py` 83.8 %, `engines/surplus.py`
85.4 %. Every other module is above 85 %.

Reproduce: `scripts\coverage.ps1` (one run of the whole suite). Timing on the loaded development laptop: the 547
pre-existing tests took 33 min 39 s under coverage (546 passed; the one failure was the wall-clock test described in
section 7); the whole 1,160-test suite took 9 min 38 s without coverage.

---

## 5. Continuous integration

`.github/workflows/ci.yml` runs on every `push` and `pull_request` (read-only `contents` permission, superseded
runs cancelled):

| Job | Steps |
|---|---|
| `backend` (ubuntu-latest, Python 3.11, pip cache) | `pip install -r requirements.txt -r requirements-dev.txt` (pinned) -> `ruff check app` -> `pytest app/tests` under branch coverage (`--cov-report=term:skip-covered` + XML artifact) -> coverage summary into the run summary -> `bandit -ll -q -r app` |
| `frontend` (ubuntu-latest, Node 24, npm cache) | `npm ci` -> `npm run typecheck` (tsc) -> `npx vitest run` -> `npm run build` |

The YAML was parsed with PyYAML and its structure asserted (jobs, triggers, Python 3.11, Node 24). The frontend
job's commands were run in this worktree on 9 Dec 2026, 23:22 IST: `npm ci` OK, `tsc` clean, **Vitest 22 files /
88 tests passed**, `vite build` OK. The backend job's ruff step is clean on the whole `app/`; its bandit step
currently reports 2 findings outside this package (section 7). Playwright E2E is not in CI: it drives the installed
Microsoft Edge against a locally served build (see section 6).

## 6. How to run everything

```powershell
# Whole local gate (ruff, bandit, pytest, tsc, Vitest, build); exit code 0 only if all pass.
scripts\test.ps1                 # add -SkipFrontend for the backend only, -E2E to also run Playwright (Edge)
# Coverage: summary in the console, HTML in backend\htmlcov\index.html
scripts\coverage.ps1             # or: scripts\coverage.ps1 -Tests app/tests/params_testing
# In a git worktree without its own venv:  $env:MEDRELAY_PYTHON = "C:\...\backend\.venv\Scripts\python.exe"

# Single pieces (from backend\)
.venv\Scripts\python.exe -m pytest app/tests -q -p no:cacheprovider -o addopts=""
.venv\Scripts\python.exe -m pytest app/tests/params_testing/test_rbac_matrix.py -q
$env:MEDRELAY_RBAC_REPORT = "$env:TEMP\rbac.json"; .venv\Scripts\python.exe -m pytest app/tests/params_testing/test_rbac_matrix.py -q

# Frontend (from frontend\): npm ci; npm run typecheck; npx vitest run; npm run build
# Browser E2E: see e2e\README.md (build the SPA, start the API on a fresh seed copy, npx playwright test)
```

## 7. Known gaps and limitations (honest)

* **Wall-clock budget tests under coverage.** A few slice tests assert run times (`depth_impact/test_replications.py::test_runtime_r20` < 45 s, `impact/test_impact.py` < 30 s, `sim/test_seed.py::test_full_seed_under_60s`, `engines1/test_pipeline_perf.py` < 30 s, two copilot latency checks). Under coverage instrumentation on the loaded development machine `test_runtime_r20` measured **55.9 s** and failed; the same suite without coverage passes. CI runs pytest under coverage, so these can flake on a slow runner. Suggested fix for their owners: skip or relax the budget when coverage is active, or mark them and run them in a separate step without coverage.
* **Bandit currently reports 2 findings** on this base commit (`-ll`): B701 `autoescape=False` in `app/engines/explain/render.py:248` (plain-text templates; the SPA escapes on display) and B608 in the test `depth_trust/test_audit_chain.py:65` (deliberate SQL tampering). The CI bandit step fails until they are fixed or annotated (`# nosec` with a reason); handed to the security package.
* **E2E is local only.** Playwright drives the installed Microsoft Edge against a locally built SPA; it is not in CI (`scripts\test.ps1 -E2E` runs it).
* **The matrix checks access decisions, not business results.** Eight routes use a harmless dummy id or out-of-range parameter for the allowed accounts (404/422 after the guard) to keep the matrix fast; the real behaviour of those endpoints is covered by the slice tests. Resource-dependent rules (dispatch, receive, cancel, create) are checked on the Scenario-0 transfer plus the scope tests, not on every proposal.
* **Database-backed properties use few examples.** `test_ledger_reconciles` copies the 15 MB seed per example, so it runs 6 derandomized examples (deterministic in CI); the pure-function properties run 40-200 examples. Derandomized means CI does not explore new random cases on each run (a deliberate trade for reproducibility).
* **Frontend coverage is not measured** (no Vitest coverage provider is installed; adding a dependency was out of scope). Frontend quality is gated by tsc, Vitest and the build.
* **mypy is not clean repo-wide.** `params_testing` itself is mypy-clean; type-checking it reports errors in imported modules (e.g. `app/engines/explain/__init__.py:131`) and in other packages' tests.
* **Layer counts are a heuristic** (section 1); every test is still counted exactly once.
* **Suite run time.** Several packages (sim, depth_*, params_testing) each build their own full seed per session (about 30-60 s each on the loaded laptop). Sharing one session seed from the root conftest would cut minutes; left to the owners.
* **RBAC table must grow with the API.** When a new router lands (for example the Google services package registered in `main.py`), `test_every_route_has_a_policy` fails until its routes get a `POLICY` entry. That is the intended gate.
