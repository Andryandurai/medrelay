# Testing strategy and results

Measured at commit `52603b4` (10 Dec 2026), including the independent review and its fixes (section 8). The
suite sizes in the table below and in section 1 are re-measured on the current code. Simulated data only.

What a reviewer can check in a few minutes:

| Claim | Evidence (measured) | Reproduce |
|---|---|---|
| Every API route has a declared access policy, and the code enforces it for every role | **73 routes x 7 principals = 511 RBAC cases, 511 pass.** A new route without a policy entry fails the build. The table is also checked against the plan's own Section 7 "Roles" column (9 broader-than-plan routes, each listed with its reason; 0 narrower) and against docs/API.md | `pytest app/tests/api_contract_rbac/test_rbac_matrix.py app/tests/api_contract_rbac/test_independent_oracles.py` |
| Pharmacists are confined to their own facility | 21 cross-facility probes (403 for an explicit other facility, 404 for hidden objects), each paired with a passing admin control request; list endpoints filtered | `pytest app/tests/api_contract_rbac/test_rbac_scope.py` |
| Every test named in plan Section 13 exists with real assertions | 9 / 9 names present (table in section 3) | `pytest app/tests/api_contract_rbac -k "scenario0_end_to_end or ledger_reconciles or redistribution_constraints or risk_monotonic or fefo_projection or procurement_after_transfers or numeric_guard or rbac_matrix or state_machine"` |
| Backend test suite | **1,320 tests: 1,319 passed, 1 xfailed, 0 failed** (full run on 10 Dec 2026, after the code-quality pass). One test was added after that run, the strict CSP check (`security/test_headers_csp_cache.py::test_spa_csp_allows_no_inline_code_or_style_attributes`); it passes, so 1,321 tests are collected now. The demo-token check (`api_contract_rbac/test_independent_oracles.py::test_demo_token_is_refused_when_demo_mode_is_off`) passes, because the defect it documented is fixed (section 7). The remaining xfail documents a known risk-engine defect, also in section 7: `problem_statement/test_independent_checks.py::test_an_undispatched_approval_does_not_silence_the_warning`. When this testing work was first measured (`52603b4`) the suite had 1,182 tests (547 before it, 635 added) | `python -m pytest app/tests -q -p no:cacheprovider -o addopts=""` (from `backend\`), `scripts\test.ps1`, or CI |
| Branch coverage of the backend | **96.6 % of lines, 89.7 % of branches** (coverage.py combined 95.0 %; before this testing work 95.9 % / 88.6 % / 94.3 %). Target was >= 85 % lines. Measured on 9 Dec 2026 (section 4), before the newest test folders were added; a local run under coverage takes about 35 min and was not repeated. CI measures coverage again on every push and fails below 90 % (coverage.py total, `--cov-fail-under=90`) | `scripts\coverage.ps1` |
| Continuous integration | `.github/workflows/ci.yml`: backend (ruff lint and format, mypy, bandit, pip-audit, full pytest at real speed), coverage (pytest under branch coverage, fails below 90 %) and frontend (ESLint, Prettier, tsc, Vitest with a line-coverage gate, build, npm audit) on every push and pull request; its structure is also tested locally (`test_ci_workflow.py`). Status and history in section 5 | [GitHub Actions](https://github.com/Andryandurai/medrelay/actions/workflows/ci.yml) |

---

## 1. Test pyramid

| Layer | Tool | Count | Where |
|---|---|---|---|
| Unit (pure functions, no DB) | pytest | 348 | every `backend/app/tests/<domain>/` |
| Property-based | pytest + Hypothesis | 16 test functions (6-200 generated examples each) | `forecast_risk_expiry`, `redistribution_procurement`, `optimisation_routing`, `copilot`, `api_contract_rbac` |
| Engine / database integration (real SQLite, synthetic world or the full Scenario-0 seed) | pytest | 134 | `forecast_risk_expiry`, `redistribution_procurement`, `sim`, `insights`, `audit_trust`, `api_contract_rbac` |
| API (FastAPI `TestClient`, real routing, auth and DB) | pytest | 682 (511 of them are the RBAC matrix) | every domain folder, `api_contract_rbac` |
| Scenario 0 end to end (problem statement table -> risks -> proposals -> approval -> dispatch -> receipt -> audit) | pytest | 2 | `api_contract_rbac/test_required_tests.py::test_scenario0_end_to_end`, `optimisation_routing/test_seeded.py::test_plan_after_approving_scenario0` |
| Frontend component / unit | Vitest + Testing Library (jsdom) | 44 files, 191 tests (88.8 % of lines, 78.0 % of branches; gate: 86 % of lines) | `frontend/src/**/*.test.ts(x)` |
| Browser end to end | Playwright on the installed Microsoft Edge | 5 specs, 34 tests (`demo-flow`, `rbac`, `pages`, `analytics-screens`, `a11y`: axe-core, zero WCAG 2.x A/AA violations on 124 page audits) | `e2e/tests/` (local only, see section 6) |

**Backend total: 1,321 collected tests** (`pytest app/tests --collect-only -q`, 10 Dec 2026). The backend layer
counts above were measured on the 1,182 tests of `52603b4`; the 139 tests added since then (test folders merged
later) are not split by layer here. The layer split is a heuristic over the collected items: Hypothesis-decorated -> property; uses a `TestClient` fixture -> API; uses a database
or seed fixture -> integration; otherwise unit. Some "unit" tests in the engine test folders (`copilot`, `forecast_evaluation`,
`impact_whatif`, `optimisation_routing`, `signals`, `audit_trust`) use module fixtures that build small worlds, so the integration count is a lower bound.

### What the new package adds (`backend/app/tests/api_contract_rbac/`, 638 tests)

| File | Tests | What it proves |
|---|---|---|
| `test_rbac_matrix.py` | 513 | Plan `test_rbac_matrix`: every route x every principal; table <-> code guard consistency; no route without a policy |
| `test_rbac_scope.py` | 23 | Pharmacist facility scope: 21 cross-facility probes, list filtering, requester-may-cancel rule |
| `test_required_tests.py` | 8 | The other eight plan Section 13 tests by name (Scenario 0 end to end through the API, Hypothesis properties) |
| `test_api_error_contract.py` | 44 | 404 / 422 / 409 error branches of 20 routers return JSON `{"detail"}`, never a 5xx; failed actions change nothing |
| `test_auth_tokens.py` | 12 | Forged, expired, unsigned (`alg=none`), wrong-secret, sub-less and unknown-user tokens -> 401; the JWT role claim is not trusted (DB role wins); login errors do not reveal which part was wrong |
| `test_pipeline_and_services.py` | 6 | Pipeline error paths (skipped / error / PARTIAL / FAILED, savepoint rollback, unrelated import errors re-raised) and transfer-service error branches (threshold, wrong facility, short receipt, auto-progress) |
| `test_trace_and_uploads.py` | 2 | `/trace` for all 5 subject types with pharmacist redaction; CSV upload round trip (template -> validate -> apply -> 409 on re-apply; broken rows; 413 oversize) |
| `test_app_shell.py` | 5 | SPA fallback serves the build and never a file outside it (4 path-traversal probes); unknown `/api/*` is a JSON 404; health degrades (sim_date null) instead of failing; seed CLI; Reset-demo copy incl. the Windows file-lock fallback |
| `test_procurement_po.py` | 1 | Purchase orders: 422 / 404 / 409 (budget, already ordered) branches, PO PDF, and the pharmacist scope on POs (no line for their facility -> not listed, PDF 404) |
| `test_independent_oracles.py` | 15 | Review (section 8): RBAC table vs the plan's Section 7 roles and vs docs/API.md (independent oracles); GET requests change no table (the shared-copy assumption); `DEMO_MODE=false`; transfer lifecycle pinned to plan 4.2; terminal states; route discovery. All 15 pass (the demo-token check since the fix in section 7) |
| `test_engine_recompute.py` | 2 | Review (section 8): `POST /engine/recompute` returns an OK, audited run that reproduces the seed run's Scenario-0 risks exactly (determinism); `GET /engine/runs` order and `limit` cap |
| `test_ci_workflow.py` | 4 | Review (section 8): every path, Python/Node version, npm script and deselected test the CI YAML names exists; the gates the docs promise are in it |
| `test_concurrent_transfer_actions.py` | 1 | Parallel dispatches of one transfer move the stock once (the losing request gets 409) |
| `test_scope_consistency.py` | 2 | An explicit other facility gets 403 on procurement suggestions; facility detail does not reveal which ids exist |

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

**Route-policy holes found: none.** Every route enforced exactly the declared policy, and no request returned a
5xx. (The review found one *authentication* gap outside the route table: demo tokens survived `DEMO_MODE=false`.
It is fixed, see section 7.)
Observations recorded for the owners (not holes):

* Scope semantics: risks, expiry, inventory, forecasts and procurement suggestions return 403 for an explicit
  other `facility_id` (procurement since the 10 Dec scope fix); only `GET /proposals` and `GET /transfers` with
  another `facility_id` narrow the list to the transfers between the two facilities, as docs/API.md states.
* `GET /auth/demo-accounts` is public and returns the shared demo password while `DEMO_MODE=true`. This is by
  design (one-click demo login); with `DEMO_MODE=false` it returns 404 and demo logins are refused (403).
* `POST /audit/checkpoint` is a write gated by `audit:read`, so the read-only auditor can seal the audit hash
  chain. It changes no business data (documented in `docs/engines/trust.md`).
* `GET /api/v1/openapi.json`, `/api/v1/docs`, `/redoc` are public (API schema only, no data).
* 401 responses carry no `WWW-Authenticate: Bearer` header (RFC 7235 asks for one); clients are unaffected.

**Authentication** (`test_auth_tokens.py`): garbage, empty, wrong-secret, expired, `alg=none`, sub-less and
unknown-user tokens all get 401 on four representative routes; a pharmacist token re-signed with `role=ADMIN`
still acts as the pharmacist (the server reads the role from the database), so editing the JWT cannot escalate.

---

## 3. Plan Section 13 mapping

| Plan test (Section 13) | What it proves | Test (by name) | Also covered in the domain folders |
|---|---|---|---|
| `test_scenario0_end_to_end` | The problem statement's example produces the expected risks and proposals | `api_contract_rbac/test_required_tests.py::test_scenario0_end_to_end` (API: risks A-X, B-Y critical, B-Z high; expiry B-X, C-Z -> TRANSFER; proposals X B->A, Y A->B, Z C->B with all checks; explanation; pharmacist/auditor 403 on approve; officer approves, pharmacist B dispatches, pharmacist A receives; stock +qty; audit actions; chain verifies; PDF; ledger) | `sim/test_seed.py::test_scenario0_stock_values`, `optimisation_routing/test_seeded.py::test_plan_after_approving_scenario0`, `redistribution_procurement/test_redistribution.py` (Scenario-0 world) |
| `test_ledger_reconciles` (property) | Sum of ledger movements = on-hand stock per batch | `test_required_tests.py::test_ledger_reconciles` (Hypothesis: random sequences of approve / dispatch / short or full receive / cancel / reject on the full seed; every batch reconciles, none negative) | `sim/test_seed.py::test_ledger_reconciles_after_seed`, `sim/test_sim_edge_cases.py::test_ledger_reconciles_without_transfers_service` |
| `test_redistribution_constraints` (property) | Donor safety stock kept; usable before expiry; cold chain; distance; minimum quantity | `test_required_tests.py::test_redistribution_constraints` (every engine proposal of the seed, re-derived from raw tables: route open and <= max km, donor position minus committed minus qty >= safety stock, batch shelf life on arrival >= minimum, qty <= usable before expiry, cold chain route/fridge/transit, minimum quantity) | `redistribution_procurement/test_redistribution.py::test_redistribution_constraints_cpsat` and `_greedy` (Hypothesis instances) |
| `test_risk_monotonic` | More stock never increases stockout probability; more demand never decreases it | `test_required_tests.py::test_risk_monotonic` (Hypothesis over stock, extra stock, rate, extra demand, spread; same random stream so the comparison is exact; P7 <= P14 <= P30) | `forecast_risk_expiry/test_risk.py::test_risk_monotonic_in_stock`, `_in_demand`, `forecast_risk_expiry/test_edge_cases.py::test_risk_monotonic_property` |
| `test_fefo_projection` | Units at risk in expiry order; never negative; never above quantity | `test_required_tests.py::test_fefo_projection` (Hypothesis, 120 examples: FEFO order, 0 <= at risk <= qty, used + at risk = qty, demand consumed once, zero demand -> everything at risk) | `forecast_risk_expiry/test_expiry_surplus.py::test_fefo_projection_*` |
| `test_procurement_after_transfers` | Purchase quantity falls when transfers cover the need | `test_required_tests.py::test_procurement_after_transfers` (Hypothesis, 200 examples on the max-min policy: quantity non-increasing in transfer cover; bounded reduction while still ordering; pack multiples) | `redistribution_procurement/test_procurement.py::test_procurement_after_transfers` (Scenario-0 world, redistribution then procurement) |
| `test_numeric_guard` | An LLM text with an unknown number is rejected and the template is used | `test_required_tests.py::test_numeric_guard` (guard accepts fact numbers, rejects 12; on the seed, a fabricated LLM rewrite of the A-X explanation is rejected and the exact template text is served) | `insights/test_numeric_guard.py` (6 tests) |
| `test_rbac_matrix` | Each role can and cannot reach each endpoint as specified | `api_contract_rbac/test_rbac_matrix.py::test_rbac_matrix` (511 cases) + guard tests + `test_rbac_scope.py` | `sim/test_sim_edge_cases.py::test_rbac_matrix_and_audit` (9 routes), per-domain RBAC tests |
| `test_state_machine` | Only valid transitions are allowed; each is audited | `test_required_tests.py::test_state_machine` (all 10 statuses x 6 actions = 60 combinations; refused ones raise `InvalidTransition` and change nothing; allowed ones write audit rows whose before/after follow `TRANSITIONS`) | `redistribution_procurement/test_state_machine.py` |
| Playwright `demo-flow.spec` | Section 9.1 steps in a real browser | `e2e/tests/demo-flow.spec.ts` | local only |
| Playwright `rbac.spec` | A pharmacist cannot approve; an auditor cannot edit | `e2e/tests/rbac.spec.ts`; the API side is in the RBAC matrix above | local only |

---

## 4. Coverage

**Method.** `backend/.coveragerc`: `branch = True`, `source = app`, tests omitted, data file in `backend/tmp/`
(git-ignored), HTML in `backend/htmlcov/` (coverage.py writes a `*` `.gitignore` into it). `scripts\coverage.ps1`
runs the suite under coverage, prints the per-module table (lowest first) and writes the HTML report.

**Measured on 9 Dec 2026, 22:39-23:19 IST.** *Before* = the existing 547 tests (base `574c525`)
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
| `app/api/v1/engine.py` (recompute, run log) | 72.7 % | **100 %** | RBAC matrix (executed only, status codes); asserted by `test_engine_recompute.py` (review), which alone also reaches 100 % |
| `app/core/rbac.py` | 92.0 % | **100 %** | `test_auth_tokens.py` (missing/invalid/unknown-user tokens) + the RBAC matrix (`require_roles` denials, lines 86-88; review spot check: `test_auth_tokens.py` alone gives 90.0 %) |
| `app/core/security.py` | 92.3 % | **100 %** | `test_auth_tokens.py` |
| `app/engines/pipeline.py` (error paths) | 80.6 % | **97.8 %** | `test_pipeline_and_services.py` |
| `app/db/session.py` (reset demo, lock fallback) | 78.6 % | **94.9 %** | `test_app_shell.py` |
| `app/db/seed_demo.py` (CLI) | 77.6 % | **92.8 %** | `test_app_shell.py` |
| `app/main.py` (SPA fallback, health) | 63.6 % | **81.8 %** | `test_app_shell.py` |
| `app/services/transfers.py` | 93.5 % | **96.4 %** | `test_pipeline_and_services.py`, scope and matrix tests |
| `app/api/v1/audit.py`, `availability.py`, `dashboard.py`, `transfers.py` | 90.6-94.9 % | 92.9-98.3 % | matrix, error contract |

The new package on its own covers 70.8 % of the backend and 89.8 % of the routers (`app/api`).

**Read the coverage gains with care (review, section 8).** Most of the router gain comes from the RBAC matrix,
which *executes* every handler but asserts only the access decision (status code), not the response. For
`app/api/v1/engine.py` (72.7 % -> 100 % "added by RBAC matrix") nothing asserted the result at all; the review added
`test_engine_recompute.py` so that module is now asserted, not just executed. The before/after numbers in this
section are the builder's measurement (a full run under coverage takes about 35 min on the loaded laptop); the
review did not repeat the full coverage run. It re-measured a spot check (section 8) and CI enforces a 90 % floor.

**Lowest after** (and why): `engines/copilot/llm.py` 78.3 % and `engines/explain/llm.py` 80.0 % (the live Gemini
calls; tests run with no API key by design, the guard and fallbacks are covered), `main.py` 81.8 % (router
import-failure branches run at import time), `engines/refs.py` (then `api/v1/refs.py`) 82.8 %, `sim/stock.py` 83.8 %, `engines/surplus.py`
85.4 %. Every other module is above 85 %.

Reproduce: `scripts\coverage.ps1` (one run of the whole suite). Timing on the loaded development laptop: the 547
pre-existing tests took 33 min 39 s under coverage (546 passed; the one failure was the wall-clock test described in
section 7); the whole suite (1,160 tests before the review added 22) took 9 min 38 s without coverage.

---

## 5. Continuous integration

`.github/workflows/ci.yml` runs on every `push` and `pull_request` (read-only `contents` permission, superseded
runs cancelled). Three jobs run in parallel:

| Job | Steps |
|---|---|
| `backend` (ubuntu-latest, Python 3.11, pip cache) | `pip install -r requirements.txt -r requirements-dev.txt` (pinned) -> `ruff check app` -> `ruff format --check app` -> `mypy app` -> `bandit -ll -q -r app -x app/tests` -> `pip_audit -r requirements.txt` (known vulnerabilities in the pinned runtime requirements) -> the full `pytest app/tests` **without** coverage, so the wall-clock budget tests measure real speed. Each step runs even if an earlier one failed (`if: always()`), so one run reports every gate |
| `coverage` (same setup) | the same suite under branch coverage (`--cov-config=.coveragerc`, term report + XML artifact + Markdown table in the run summary), **fails below 90 %** total; the 9 wall-clock budget tests are deselected here (they run in `backend`) |
| `frontend` (ubuntu-latest, Node 24, npm cache) | `npm ci` -> `npm run lint` (ESLint, 0 warnings) -> `npm run format:check` (Prettier) -> `npm run typecheck` (tsc) -> `npx vitest run --coverage` (fails below 86 % of lines) -> `npm run build` -> `npm audit --omit=dev --audit-level=high` |

**Status.** CI runs on GitHub Actions on every push ([run history](https://github.com/Andryandurai/medrelay/actions/workflows/ci.yml)). The first run, on
`0dac3a4` (10 Dec 2026), failed 2 tests in each backend job. Both were documentation checks, not code: the
problem-statement coverage doc cited a git-ignored file, and it stated the Windows value of one Scenario-0
quantity (C->B Z is 18 on Windows and 20 on Linux). The coverage doc now cites only tracked files and states
both values. `test_ci_workflow.py` checks locally that the YAML can run: triggers, working directories that exist, Python 3.11
(= `requires-python`), dependency files that exist, npm scripts that exist in `package.json`, Node >= the
`engines` minimum, and that every deselected test exists and really is a timing test. PyYAML is pinned in
`requirements-dev.txt` (via bandit). The frontend job's commands were last run locally on 10 Dec 2026: `npm ci` OK,
ESLint 0 findings, Prettier clean, `tsc` clean, **Vitest 44 files / 191 tests passed** (88.8 % of lines, 78.0 % of
branches), `vite build` OK.

The tests are excluded from bandit on purpose: some tamper with the database deliberately (e.g. B608 in
`audit_trust/test_audit_chain.py`). Playwright E2E is not in CI: it drives the installed Microsoft Edge against a
locally served build (see section 6). `scripts\test.ps1` runs the same backend gates as the `backend` job.

## 6. How to run everything

```powershell
# Whole local gate (ruff lint and format, mypy, bandit, pytest, ESLint, Prettier, tsc, Vitest, build); exit 0 only if all pass.
scripts\test.ps1                 # add -SkipFrontend for the backend only, -E2E to also run Playwright (Edge)
# Coverage: summary in the console, HTML in backend\htmlcov\index.html
scripts\coverage.ps1             # or: scripts\coverage.ps1 -Tests app/tests/api_contract_rbac
# In a git worktree without its own venv:  $env:MEDRELAY_PYTHON = "C:\...\backend\.venv\Scripts\python.exe"

# Single pieces (from backend\)
.venv\Scripts\python.exe -m pytest app/tests -q -p no:cacheprovider -o addopts=""
.venv\Scripts\python.exe -m pytest app/tests/api_contract_rbac/test_rbac_matrix.py -q
$env:MEDRELAY_RBAC_REPORT = "$env:TEMP\rbac.json"; .venv\Scripts\python.exe -m pytest app/tests/api_contract_rbac/test_rbac_matrix.py -q

# Frontend (from frontend\): npm ci; npm run lint; npm run format:check; npm run typecheck; npx vitest run --coverage; npm run build
# Browser E2E: see e2e\README.md (build the SPA, start the API on a fresh seed copy, npx playwright test)
```

## 7. Known gaps and limitations (honest)

* **Wall-clock budget tests under coverage.** A few domain tests assert run times (`impact_whatif/test_replications.py::test_runtime_r20` < 45 s, `impact/test_impact.py` < 30 s, `sim/test_seed.py::test_full_seed_under_60s`, `forecast_risk_expiry/test_pipeline_perf.py` < 30 s, copilot / insights latency checks). Under coverage instrumentation on the loaded development machine `test_runtime_r20` measured **55.9 s** and failed; without coverage it passes. CI therefore runs the full suite at real speed in the `backend` job and deselects these 9 tests in the `coverage` job (`test_ci_workflow.py` fails if a deselected test is renamed or removed). Local `scripts\coverage.ps1` does not deselect them, so it can report that one timing failure on a slow machine.
* **A known risk-engine defect, kept visible as an xfail** (`problem_statement/test_independent_checks.py::test_an_undispatched_approval_does_not_silence_the_warning`): an APPROVED transfer that is never
  dispatched keeps counting as arriving "tomorrow" (`app/engines/risk.py`), so the risk of the receiving facility
  stays LOW until the day it runs out. Fix: stop counting an approved transfer's incoming stock once its dispatch is
  overdue, and raise an alert for approved transfers that are not dispatched in time.
* **E2E is local only.** Playwright drives the installed Microsoft Edge against a locally built SPA; it is not in CI (`scripts\test.ps1 -E2E` runs it). The same holds for the axe-core accessibility sweep (`a11y.spec.ts`, 12 of the 34 tests); in CI, accessibility is checked only by the ESLint jsx-a11y rules.
* **The matrix checks access decisions, not business results.** Eight routes use a harmless dummy id or out-of-range parameter for the allowed accounts (404/422 after the guard) to keep the matrix fast; the real behaviour of those endpoints is covered by the domain tests. Resource-dependent rules (dispatch, receive, cancel, create) are checked on the Scenario-0 transfer plus the scope tests, not on every proposal.
* **Database-backed properties use few examples.** `test_ledger_reconciles` copies the 15 MB seed per example, so it runs 6 derandomized examples (deterministic in CI); the pure-function properties run 40-200 examples. Derandomized means CI does not explore new random cases on each run (a deliberate trade for reproducibility).
* **Frontend branch coverage has no gate.** `@vitest/coverage-v8` measures the application code (`frontend/vite.config.ts`). On 10 Dec 2026 the 191 tests in 44 files covered 88.8 % of lines and 78.0 % of branches. CI fails the run below 86 % of lines; the branch figure is printed but not gated.
* **mypy on the tests.** `api_contract_rbac` itself is mypy-clean (0 errors in the package, re-checked in the review); the other test folders are not, which is why the mypy configuration (`backend/pyproject.toml`) excludes `app/tests/`.
* **Fixed: demo tokens after `DEMO_MODE=false`.** The review found that a demo-account token issued while demo mode was on kept working after `DEMO_MODE=false` until it expired (login itself was already refused with 403, and the picker returned 404). `get_current_user` (`app/core/rbac.py`) now answers 401 for a demo account while demo mode is off, so the app signs the user out, and `test_independent_oracles.py::test_demo_token_is_refused_when_demo_mode_is_off` runs as a normal passing test (it was a strict xfail).
* **Login rate limiter in tests.** The process-wide login limiter (10 failed sign-ins per client IP in 5 min -> 429) would make the wrong-password and `DEMO_MODE=false` login checks order-dependent (all `TestClient` requests share one IP), so the `api_contract_rbac` conftest clears it around every test. The `create_app()` factory and the JWT claims are covered by `test_app_shell.py` and `test_auth_tokens.py`.
* **Layer counts are a heuristic** (section 1); every test is still counted exactly once.
* **Suite run time.** Several packages (sim, copilot, forecast_evaluation, impact_whatif, optimisation_routing, signals, audit_trust, api_contract_rbac) each build their own full seed per session (about 30-60 s each on the loaded laptop). Sharing one session seed from the root conftest would cut minutes; left to the owners.
* **RBAC table must grow with the API.** When a new router lands, `test_every_route_has_a_policy` fails until its routes get a `POLICY` entry (who, gate, request). That is the intended gate. (The `google` router name that `main` registered in `93136f4` was dropped again in `3278802`, so nothing is pending.)

## 8. Adversarial review (10 Dec 2026, 06:05-06:45 IST)

**Method.** An independent reviewer tried to break the package: routes missing from the policy table, expectations
derived from the code under test (circular), state leaking between cases, xfails hiding holes, coverage inflated by
tests that assert nothing, CI YAML that would not run, plan tests that are aliases. A first review pass
(9 Dec, interrupted at 23:41) left uncommitted changes; this pass inspected them, kept them (all verified by
running them), fixed what was still wrong and re-ran every gate below.

| # | Finding | Fix (where) |
|---|---|---|
| 1 | **Circular oracle.** `POLICY` was written from the code and checked only against the code (`rbac.PERMISSIONS`, the route guards), so a too-broad rule in both would pass. | `test_policy_matches_plan_section7_roles` compares it with the plan's own Section 7 "Roles" column (transcribed in `PLAN_SECTION7` in `api_contract_rbac/test_independent_oracles.py`; the plan document itself is not published): **0 routes narrower than the plan; 9 broader**, each listed with its reason in `PLAN_DEVIATIONS` (all read access that stays facility-scoped, plus the admin's dispatch/receive); an unlisted or stale difference fails. `test_documented_permissions_guard_their_routes` uses docs/API.md as a second oracle. (first pass) |
| 2 | **Untested assumption:** all GET cases of the matrix, scope and error tests share one database copy. | `test_get_requests_have_no_side_effects`: sha256 of every table before and after every GET route x 7 principals: **0 tables changed**. (first pass) |
| 3 | **`test_state_machine` was partly circular:** it accepted any edge of the service's own `TRANSITIONS`. | `test_state_machine_follows_the_plan_lifecycle` pins each action's audited path to the plan 4.2 lifecycle (8 cases); `test_terminal_states_have_no_way_out` asserts the code's edge set equals the plan's. (first pass) |
| 4 | **Plan 12.1 rule 6 (demo accounts only when `DEMO_MODE=true`) was not tested at the API.** | `DEMO_MODE=false` test: picker 404, all 6 demo logins 403, settings restored, control login works. It exposed a real gap (demo tokens survived the switch): kept visible as a **strict xfail** and listed in section 7, fixed later (the test now passes). (first pass) |
| 5 | **Bad-token tests could pass for the wrong reason:** the forging helper omitted claims a hardened `create_token` adds (e.g. on `params/security`), and a pharmacist id was hard-coded (`3`). | The helper copies `create_token`'s claims and changes one thing per case; `test_token_helper_makes_valid_tokens` proves its unmodified output is accepted; the id comes from the login token. (first pass) |
| 6 | **State leak:** `test_numeric_guard` cleared a private module cache (`explain._LLM_TRIED`) for the rest of the process. | Monkeypatched and restored after the test. (first pass) |
| 7 | **SPA tests patched a module global** that `params/security`'s `create_app()` factory no longer reads. | `spa_client()` supports both layouts. (first pass) |
| 8 | **CI would not have passed for the wrong reasons:** bandit scanned the tests (deliberate SQL tampering, B608); the 9 wall-clock tests ran under coverage (measured 55.9 s vs a 45 s budget); no mypy gate although plan 13 lists it. | Jobs split (`backend` at real speed, `coverage` with the timing tests deselected and a 90 % floor), `bandit ... -x app/tests`, mypy step, `test_ci_workflow.py` (4 tests). (first pass) |
| 9 | `test_ci_workflow.py` itself was not mypy-clean (`dict.get(True)` on a `dict[str, Any]`). | Typed as `dict[Any, Any]`, triggers checked to be a mapping. (this pass) |
| 10 | **Coverage inflated by execution without assertions:** `app/api/v1/engine.py` went 72.7 % -> 100 % "added by the RBAC matrix", which asserts only status codes; no test checked what recompute returns or records. | `test_engine_recompute.py`: the run is OK with every step `ok`, listed first by `/engine/runs`, audited once as `ENGINE_RECOMPUTE` by the officer, and **reproduces the seed run's 9 Scenario-0 risk rows exactly** (determinism); `limit` honoured and capped. Doc caveat added in section 4. (this pass) |
| 11 | **Merge hazard:** `params/security`'s process-wide login limiter would turn this package's expected 401 / 403 login answers into 429 after other tests' failed logins. | Autouse fixture in the package conftest clears it when `app.core.ratelimit` exists (no-op today). (this pass) |
| 12 | `scripts\test.ps1` had drifted from CI (no mypy; bandit including the tests). | Same backend gates as the CI `backend` job; PowerShell parser: 0 errors. (this pass) |
| 13 | Doc overstatements: CI described as one job with bandit on all of `app`; "policy holes: none" without the auth gap; a pending `google` router that `main` already dropped (`3278802`); mypy/bandit failures attributed vaguely. | Sections 2, 5, 7 corrected; the CI table now states what fails on this branch alone and what `params/quality` fixes (measured). (this pass) |

**Checked and found sound (no change).** Every served route has a policy entry (73 / 73) and the only method-less
routes are static mounts (`test_route_discovery_skips_only_static_mounts`); state-changing matrix cases run on a
fresh seed copy each; the Section 13 tests call the real engine and service functions (`risk.assess`,
`expiry.fefo_projection`, `procurement`, `services.transfers`), not aliases, and `test_redistribution_constraints`
re-derives every constraint from raw tables; the package had 0 skips and exactly 1 xfail (strict, listed: the
demo-token gap of finding 4); Hypothesis runs are derandomized; ruff, mypy and bandit are clean on the package.
Since the demo-token fix (section 7) that check passes and the package has no xfail. The only xfail left in the
whole suite is the known risk-engine defect in section 7:
`problem_statement/test_independent_checks.py::test_an_undispatched_approval_does_not_silence_the_warning`.

**Results of this pass** (from `backend/`, with the project's virtualenv):

| Check | Result |
|---|---|
| Full backend suite `python -m pytest app/tests -q -p no:cacheprovider -o addopts=""` | **1,181 passed, 1 xfailed, 0 failed, 0 skipped, exit 0** in 1,526 s (06:12-06:38 IST, machine shared with three other full-suite runs) |
| Collected tests | 1,182 (547 pre-existing + 635 in `api_contract_rbac`) |
| Review-touched files (`test_ci_workflow`, `test_independent_oracles`, `test_auth_tokens`, `test_app_shell`) | 35 passed, 1 xfailed (the listed hole) in 56 s |
| `test_engine_recompute.py` + `test_ci_workflow.py` | 6 passed |
| `ruff check app` / `ruff check app/tests/api_contract_rbac` | all checks passed |
| `mypy app/tests/api_contract_rbac` | 0 errors in the package |
| `bandit -ll -q -r app/tests/api_contract_rbac` | exit 0 (no medium/high findings) |
| Coverage spot check (`test_auth_tokens.py` + `test_engine_recompute.py` only, 14 passed in 126 s) | `core/security.py` **100 %**, `api/v1/engine.py` **100 %** (now from tests that assert results), `core/rbac.py` 90.0 %: lines 86-88 (`require_roles` denial) come from the RBAC matrix, so the section 4 attribution was corrected |
| Package linted with the stricter `params/quality` ruff rules (`E F I B UP SIM C4 PERF RUF BLE`) | all checks passed (copied into that branch's tree), so the merge does not break the `ruff check app` gate |

**Limits of this review.** The full coverage run (about 35 min) was not repeated, so the section 4 tables are the
builder's numbers; the suite was not run on the merged branches (only the specific merge hazards above were
checked); CI had not run on GitHub yet (its status is in section 5); Playwright was not run.
