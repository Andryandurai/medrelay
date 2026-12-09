# Code quality (backend)

Scope: `backend/app/**` (FastAPI + SQLAlchemy 2 + numpy/scipy/OR-Tools). Everything measured on branch
`params/quality` (from `574c525`), Python 3.11.9, ruff 0.17.6, mypy 2.4.1, bandit 1.9.4, Windows 11.
All data is SIMULATED.

## 1. Architecture

| Layer | Folder | Responsibility |
|---|---|---|
| HTTP API | `app/api/v1/<name>.py` | one router per area; thin: auth/RBAC dependency, scope check, call an engine or service, serialise |
| Auth / RBAC / config | `app/core/` | JWT + argon2 (`security.py`), roles and permissions (`rbac.py`), settings from env (`config.py`) |
| Services | `app/services/` | state-changing workflows with an audit trail: transfers lifecycle, uploads, audit hash chain, PDFs |
| Engines | `app/engines/` | the analytics pipeline steps (forecast, risk, expiry, surplus, spikes, optimise, procure, explain, notify) plus routing, copilot, evaluation |
| Simulator | `app/sim/` | deterministic world: network, catalogue, 365-day history, time machine (`clock.py`), scenarios, impact replay |
| Data | `app/db/` | SQLAlchemy models (the shared contract), sessions, seed builder |

**Router auto-registration.** `app/main.py` imports every module named in `ROUTER_MODULES` and includes its
`router` under `/api/v1`. A slice that is not built yet is skipped; a router that fails to import is
reported in `GET /health` (`routers_failed`) instead of taking the API down.

**Pipeline step contract.** `app/engines/pipeline.py` runs `STEPS` in order (validate, forecast, risk,
expiry, surplus, spikes, optimise, procure, explain, notify). Each step module exposes
`run_step(ctx: PipelineContext) -> dict`, reads the DB (and `ctx.cache`), writes its own tables tagged
with `ctx.run_id`, and returns a small JSON summary. Each step runs inside a SAVEPOINT; an exception is
recorded as `status: "error"` and later steps still run (run status `PARTIAL`). Randomness only through
`rng_for(...)` (seeded by name and simulated date), so the same inputs give the same outputs.
Output tables are pruned to the last `KEEP_RUNS = 3` runs.

**Data model.** `app/db/models.py` (plan 5.1) is append-only: new columns/tables, never renames. Engine
outputs are keyed by `run_id`; `transfer_proposals` holds a proposal and the transfer it becomes (one
lifecycle, decision D4); `stock_ledger` is the source of truth for stock (per batch,
`sum(qty) == batches.qty_on_hand`, checked by tests and by the uploads service). Simulated dates
(`*_date`) and wall-clock timestamps (`*_at`, `ts`) are kept apart.

## 2. Conventions

- `from __future__ import annotations`, full type hints on public functions; `Any` only at JSON edges.
- Module docstring on every module; public functions say what they return and their invariants.
- Routers stay thin; anything that changes state goes through a service that writes `audit_log`.
- Broad `except Exception` only with a reason on the same line (enforced: ruff `BLE`), always logged.
- No `assert` for runtime checks in application code (stripped under `python -O`): explicit `if ...: raise`.
- Deterministic: no wall-clock or unseeded randomness in engine results; times are only reported as metadata.

## 3. Static analysis: before and after

Commands (from `backend/`, with the project venv):

```powershell
.venv\Scripts\python.exe -m ruff check app                       # lint (config in pyproject.toml)
.venv\Scripts\python.exe -m mypy app                             # types (config in pyproject.toml)
.venv\Scripts\python.exe -m bandit -r app -x app/tests -q         # security lint
.venv\Scripts\python.exe -m ruff check app --select C901          # complexity > 15 (mccabe)
```

Plan Section 13 sets the gate "pytest, ruff and mypy clean" for every phase. Before this package mypy was
not clean even with the old lenient configuration (69 errors in 20 files); it is now clean under a stricter one.

| Tool | Before (`574c525`) | After (this branch) |
|---|---|---|
| ruff, old rule set `E,F,I,B,UP` | 0 | 0 |
| mypy, old configuration (`ignore_missing_imports` only), non-test code | 69 errors in 20 files | 0 |
| ruff, new rule set (below) on the same code | 14 findings | **0** (whole `app/`, tests included) |
| mypy, `check_untyped_defs + warn_unused_ignores + no_implicit_optional + strict_equality + warn_redundant_casts`, non-test code | **79 errors in 26 files** | **0 errors in 87 files** |
| bandit, non-test code | 11 issues (1 High: B701; 10 Low: 8 x B101 assert, 2 x B105) | **1 Low**: `auth.py` `"bearer"` token type (B105 false positive, file owned by another package) |
| functions with cyclomatic complexity > 15 (ruff C901) | 14 | **12** (3 refactored, 1 grew by 1: section 4) |

**Ruff rule set** (`backend/pyproject.toml`): `E, F, I, B, UP, SIM, C4, PERF, RUF, BLE`.
Deliberately ignored, with the reason next to each code in `pyproject.toml`: `B008` (FastAPI `Depends()` in
defaults), `E501` (120-column formatter), `RUF001` (Tamil/Hindi text), `RUF046` (`int(round(x))` keeps
JSON-safe ints when `x` is a numpy scalar), `RUF023`, `SIM905`, `PERF401`, `SIM108`, `SIM102`, `RUF005`
(style preferences where the current form reads better). Tests have a per-file ignore list for
fixture-style rules. With `BLE` on, the 9 remaining `# noqa: BLE001` markers in application code are now
checked (5 handlers that log with `log.exception` do not need one: their reason became a plain comment) and
any new unexplained broad `except` fails the lint.

mypy checks application code; `app/tests/` is excluded in the config (under mypy defaults the test code
reports 187 errors, mostly untyped fixtures and helper calls; the tests belong to other packages).

**What the mypy work found and fixed** (all behaviour-preserving):
- variables reused with a different type (`validate.py` z-scores, `audit.py` stored hashes, `uploads.py`
  queries, `trace.py`, `impact.py`, `clock.py`): renamed;
- Optional rows used without a check (`uploads.py` batches/facilities, `api/v1/uploads.py`): a typed
  `_must()` helper raises a clear 500 instead of an `AttributeError`;
- wrong annotations (`models.py` coverage counters were `list[list[int]]`, `evaluation.coverage` returns a
  scalar for `axis=None`), numpy unions narrowed with `np.asarray` (no copy), 10 stale `type: ignore` comments replaced by real
  annotations or removed;
- `rowcount` read through `CursorResult`, Core `DELETE` kept Core (`cast(Table, ...)`).

**Bandit fixes:** 8 `assert` statements replaced by explicit checks (`session.py`, `procurement.py`,
`redistribute.py` x2, `scan.py` x2, `transfers.py` x2 now raise `NotFound`). Two justified `# nosec`:
B701 (Jinja2 renders plain-text explanations, never HTML; React and `pdf._esc` escape on output, so
autoescape would corrupt "A & B") and B105 (the public demo password, only seeded when `DEMO_MODE=true`).

## 4. Complexity

`ruff --select C901`, threshold 15 (mccabe). Three functions refactored by moving code verbatim into named
helpers (same statement order, same RNG streams):

1. **`sim/clock.py::simulate_day` 26 -> below 15**: five step helpers in the original order
   (`_receive_due_shipments`, `_auto_progress_transfers`, `_write_off_expired`, `_issue_demand`,
   `_place_orders`). Safety net: golden test `app/tests/params_quality/test_clock_refactor.py` simulates four
   days on a fresh seed and compares a SHA-256 of all events, consumption, ledger, shipment and batch rows
   with the digest of the pre-refactor code (obtained by running the same test against `574c525`), plus
   the existing time-machine tests.
2. **`engines/redistribute.py::run_step` 24 -> below 15**: donor and receiver selection moved to
   `_collect_donors` / `_collect_receivers`. Safety net: SHA-256 of a full recompute's 33 proposals, 165
   alternatives and the optimiser summary (minus timings) on the seed, identical before/after (all 16
   CP-SAT solves OPTIMAL), plus the engines2 / depth_optim / Scenario 0 tests.
3. **`engines/routing.py::solve_ortools` 15 (17 after typing) -> below 15**: the arc-matrix builder and the
   node-load function became module helpers `_arc_matrices` / `_node_load` (covered by depth_optim routing tests).

| Function | CC before | CC after | Note |
|---|---|---|---|
| `sim/history.py::generate` | 41 | 41 | seed generator; RNG-order sensitive, left as is (one linear script) |
| `sim/clock.py::simulate_day` | 26 | < 15 | **refactored** (golden digest identical) |
| `sim/impact.py::_medrelay` | 25 | 25 | impact replay policy |
| `engines/redistribute.py::run_step` | 24 | < 15 | **refactored** (optimiser digest identical) |
| `engines/copilot/nlu.py::Catalogue.from_rows` | 23 | 23 | |
| `engines/routing.py::plan_routes` | 22 | 22 | |
| `services/uploads.py::_validate_stock_row` | 20 | 20 | one rule per branch, mirrors the docs |
| `services/uploads.py::apply_upload` | 19 | 19 | |
| `engines/redistribute.py::_solve_cpsat` | 19 | 19 | |
| `engines/redistribute.py::binding_reason` | 18 | 19 | +1: explicit check replaced an `assert` |
| `engines/expiry.py::run_step` | 18 | 18 | |
| `engines/spikes.py::run_step` | 17 | 17 | |
| `engines/copilot/answer.py::handle_availability` | 17 | 17 | |
| `engines/routing.py::solve_ortools` | 15 | < 15 | **refactored** (helpers `_arc_matrices`, `_node_load`) |
| `engines/scan.py::baseline` | 16 | 16 | vectorised numpy, branches are data-quality cases |

Honest status: 12 functions are still above 15. The worst, `history.generate` (41), was left alone: it is
the seed generator and any split must keep the exact RNG call order for the whole year of history, which
needs a digest over the full seed (not done in this window). 38 functions (39 before) exceed the stricter
threshold 10.

## 5. Tests added (`app/tests/params_quality/`)

| Test | Guards |
|---|---|
| `test_clock_refactor.py` | golden digest of 4 simulated days == pre-refactor code; `simulate_day` stays small |
| `test_efficiency_contracts.py` | `projected_stock` is deferred but lazily readable; `ix_ledger_ref` / `ix_audit_entity` exist and the planner uses `ix_ledger_ref`; methodology reads only scalar `forecast_eval` columns; `GET /models/eval` paging keeps `total` and order |
| `test_static_gates.py` | ruff is clean on the application code this package owns (core/, main.py, auth.py and the shared tests belong to other packages: run `ruff check app` after merging); the three refactored functions stay <= 15 (C901) |

Full suite on the final code: **556 passed, 0 failed, 0 skipped** in 10 min 53 s (547 before + 9 new).

## 6. How to run

```powershell
cd backend
.venv\Scripts\python.exe -m pytest app/tests -q -p no:cacheprovider -o addopts=""   # full suite (~11 min here)
.venv\Scripts\python.exe -m pytest app/tests/params_quality -q                      # this package (~35 s)
.venv\Scripts\python.exe -m ruff check app; .venv\Scripts\python.exe -m mypy app
.venv\Scripts\python.exe -m bandit -r app -x app/tests -q
```
