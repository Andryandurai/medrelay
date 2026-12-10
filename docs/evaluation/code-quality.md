# Code quality

Scope: the backend (`backend/app/**`: FastAPI, SQLAlchemy 2, numpy/scipy, OR-Tools), the frontend
(`frontend/src/**`: Vite, React, strict TypeScript) and the end-to-end tests (`e2e/**`). All data is SIMULATED.
Contributor commands and rules: [`CONTRIBUTING.md`](../../CONTRIBUTING.md).

## 1. Architecture

The layers, the request path, router registration, the pipeline contract and the data-model rules are described in
[`ARCHITECTURE.md`](../../ARCHITECTURE.md). In short:

- **Backend layers:** `api/v1` (one thin router per area) → `services` (state changes with an audit trail) and
  `engines` (pipeline steps) → `sim` (the simulated district) → `db` (models and sessions), with `core` for settings,
  security and middleware. No engine, service or simulator module imports a router.
- **Pipeline contract:** every step module exposes `run_step(ctx) -> dict`, writes only its own tables tagged with
  the run id, and takes randomness only from `rng_for(...)`, so the same seed gives the same outputs.
- **Router registration:** `app/main.py` includes every module listed in `ROUTER_MODULES`; a router that fails to
  import is reported by `GET /api/v1/health` instead of taking the API down.
- **Data model:** `app/db/models.py` changes additively only; `stock_ledger` is the source of truth for stock.

## 2. Conventions

Backend:

- `from __future__ import annotations` and full type hints on public functions; `Any` only at JSON edges.
- Every module starts with a docstring that says what it owns; public functions state what they return and their
  invariants.
- Routers stay thin: authentication and permission dependency, facility-scope check, one call to an engine or a
  service, serialisation. Anything that changes state goes through a service that writes `audit_log`.
- A broad `except Exception` carries its reason on the same line (enforced by ruff `BLE`) and is always logged.
- No `assert` for runtime checks in application code (it is stripped under `python -O`): explicit `if ...: raise`.
- Deterministic engines: no wall-clock time or unseeded randomness in results; times are reported as metadata only.

Frontend:

- Strict TypeScript; no `any` and no `@ts-ignore`.
- The typed API client and the TanStack Query hooks in `src/api/` are the only way to reach the backend.
- Every number on screen comes from the API; every string goes through i18next, in English and Tamil.
- Routes are lazy-loaded; shared building blocks live in `components/ui/` and `components/layout/`.

## 3. Gates

| Gate | Tool and configuration | Runs in |
|---|---|---|
| Python lint | ruff, rule families `E, F, I, B, UP, SIM, C4, PERF, RUF, BLE`, plus `C901` and `D100`, `D101`, `D104` (module, class and package docstrings, google convention) (`backend/pyproject.toml`) | CI `backend` job, `scripts/test.ps1`, pre-commit |
| Python format | `ruff format`, 120 columns, double quotes | CI `backend` job, `scripts/test.ps1`, pre-commit, `quality_gates/test_static_gates.py` |
| Python types | mypy with `check_untyped_defs`, `warn_unused_ignores`, `warn_redundant_casts`, `no_implicit_optional`, `strict_equality` (application code) | CI `backend` job, `scripts/test.ps1` |
| Security lint | bandit, medium and high severity, application code | CI `backend` job, `scripts/test.ps1` |
| Complexity | mccabe threshold 15, enforced by `C901` in the lint gate; one reasoned exception, `sim/history.py::generate` (one RNG stream drives all 365 simulated days) | CI `backend` job, `app/tests/quality_gates/test_static_gates.py` |
| Tests and coverage | the full pytest suite; branch coverage of at least 90 % | CI `backend` and `coverage` jobs |
| TypeScript | `tsc` in strict mode | CI `frontend` job, `scripts/test.ps1` |
| Frontend lint and format | ESLint (typescript-eslint, react-hooks, jsx-a11y; zero warnings allowed) and Prettier | CI `frontend` job, `scripts/test.ps1`, pre-commit |
| Frontend tests and build | Vitest with a line-coverage gate (`vite.config.ts`) and the production build | CI `frontend` job, `scripts/test.ps1` |
| Accessibility | axe-core in the Playwright suite (`e2e/tests/a11y.spec.ts`): zero WCAG 2.0/2.1/2.2 A and AA violations | local end-to-end run (see `e2e/README.md`) |

Ruff rules switched off on purpose, each with its reason next to the code in `backend/pyproject.toml`: `B008`
(FastAPI's `Depends()` in argument defaults is the framework idiom), `E501` (long SQL and message strings),
`RUF001` (Tamil and Hindi text), `RUF046` (a defensive `int(round(x))`), `RUF023`, `SIM905`, `PERF401`, `SIM108`,
`SIM102` and `RUF005` (forms that read better here). The tests have their own short list for fixture-style rules.
None of the switched-off rules is a correctness rule.

## 4. How it is verified

From `backend/`:

```sh
python -m ruff check app                      # lint
python -m ruff format --check app             # format
python -m mypy app                            # types
python -m bandit -ll -q -r app -x app/tests   # security lint
python -m ruff check app --select C901        # functions above the complexity threshold
python -m pytest app/tests/quality_gates -q   # the static gates and refactor safety nets as tests
```

From `frontend/`: `npm run lint`, `npm run format:check`, `npm run typecheck`, `npx vitest run`, `npm run build`.
On Windows, `scripts\test.ps1` runs every gate in one go.

**Refactors keep behaviour.** A structural change must leave every observable output identical, and this is checked
rather than assumed:

- **Engine outputs:** `python scripts/bench_api.py --digest-only` builds a fresh seed and prints normalised SHA-256
  digests of 15 tables: the engine run and its step summaries, forecasts with their evaluation and metrics, stockout
  and expiry risks, surplus, signals, data-quality issues, transfer proposals and their alternatives, purchase
  suggestions, explanations, alerts and the simulation state. The digests must match before and after.
- **API bodies:** `bench_api.py --dump` saves the responses of 24 endpoints on one seed for a byte-for-byte
  comparison.
- **Time machine:** `quality_gates/test_clock_golden_digest.py` simulates four days on a fresh seed and compares a
  digest of every event, consumption, ledger, shipment and batch row with the value from before the refactor.
- **Test inventory:** the collected test ids must stay the same (renamed files mapped one to one).

Earlier refactors verified this way: `sim/clock.py::simulate_day` (complexity 26 to below 15, five step helpers in
the original order), `engines/redistribute.py::run_step` (24 to below 15: donor and receiver selection moved into
helpers; 33 proposals, 165 alternatives and the optimiser summary identical) and `engines/routing.py::solve_ortools`
(the arc matrices and node loads moved into helpers).

## 5. Results

Measured at commit `829f02d` (9 Dec 2026) against the code before the quality pass, and re-measured independently
on a cold cache:

| Tool | Before | After |
|---|---|---|
| mypy with the stricter configuration, application code | 79 errors in 26 files | 0 errors |
| ruff with the current rule set | 14 findings | 0 |
| bandit on application code | 11 issues (1 High, 10 Low) | no High or Medium issue |
| `type: ignore` comments in application code | 12 | 2 |
| engine outputs on a fresh seed (15 digests) | | identical |

What the mypy work fixed, without changing behaviour: variables reused with a different type, Optional rows used
without a check (a typed helper now raises a clear error instead of an `AttributeError`), wrong annotations, numpy
unions narrowed with `np.asarray`, and stale `type: ignore` comments replaced by real annotations. Eight `assert`
statements in application code became explicit checks.

Current figures, measured on 10 Dec 2026 after the code-quality pass:

| Check | Result |
|---|---|
| `ruff check app` (rule set above, C901 and D100/D101/D104 included) | 0 findings |
| `ruff format --check app` | 213 files already formatted |
| `mypy app` | 0 errors in 96 source files |
| `bandit -ll -q -r app -x app/tests` | no medium or high issue, no warnings |
| `npm run lint` (ESLint) | 0 errors, 0 warnings |
| `npm run format:check` (Prettier) | clean |
| `npm run typecheck` (tsc, strict) | 0 errors |
| engine outputs, simulator tables and 24 API bodies before and after the refactor | identical |

The README's evaluation table repeats these figures.

## 6. Tests that guard the structure (`backend/app/tests/quality_gates/`)

| Test | Guards |
|---|---|
| `test_clock_golden_digest.py` | four simulated days give the same digest as the code before the refactor |
| `test_efficiency_contracts.py` | the deferred `projected_stock` column stays lazily readable; the ledger and audit indexes exist and are used; `GET /models/eval` paging keeps `total` and order |
| `test_regressions.py` | indexes declared later reach an existing database; list endpoints never select the deferred column, and their SQL count does not grow with the number of rows |
| `test_static_gates.py` | ruff and the complexity threshold, run as tests |
