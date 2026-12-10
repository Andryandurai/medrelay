# Efficiency (backend)

Measured at commit `829f02d` (9 Dec 2026); "before" is the earlier commit `574c525`. Machine: Windows 11 laptop,
12 logical CPUs, Python 3.11.9, SQLite (WAL). **The machine was shared with other test runs during every
measurement**, so wall
times of unchanged endpoints moved by up to about 35 % between run averages (a single run up to 2x);
section 2 therefore also reports
load-independent work counters (SQL statements and JSON decoded per request), which do not depend on load.
All data is SIMULATED (seed 42, simulated today 2026-12-09). Section 7 was re-measured after the 10 Dec refactor;
the last two items of section 5 describe the current `main` (10 Dec 2026, commit `fecae83`).

## 1. Method and how to reproduce

`scripts/bench_api.py` (new) builds a fresh seed in a temp folder (or reuses one with `--seed`), starts the
FastAPI app in-process with `TestClient`, logs in as the demo admin and measures:

- 24 read endpoints: 2 warm-up calls, then `--n` timed calls (30 by default): p50 / p95 / max ms, response size;
- state-changing calls (approve, sim advance 1 day, engine recompute): the DB is restored from the seed before
  every timed call (restore not timed), so each call sees the same Scenario 0 state;
- impact simulator: the in-process cache is cleared before every call (cold), plus the cached path;
- `--count`: SQL statements and JSON values / bytes decoded per read request;
- `--dump DIR`: saves every response body (used to prove "no behaviour change": section 3).

```powershell
# from the repo root
backend\.venv\Scripts\python.exe scripts\bench_api.py --n 30 --n-post 3 --n-impact 3 --n-impact20 1 --out after.json
backend\.venv\Scripts\python.exe scripts\bench_api.py --backend <checkout of 574c525>\backend --out before.json
backend\.venv\Scripts\python.exe scripts\bench_api.py --seed <seed.db> --n 1 --count     # work counters
backend\.venv\Scripts\python.exe scripts\bench_api.py --seed <seed.db> --n 1 --dump out\  # response bodies
```

Before = an export of `574c525` (`git archive`), after = `829f02d`; same script, same venv, run back to back.

## 2. Results

### 2.1 Load-independent work per request (`--count`, same seed file for both)

| Endpoint | SQL statements before / after | JSON values decoded before / after | JSON decoded before / after |
|---|---|---|---|
| risks (`GET /risks`) | 6 / 6 | 253 / 5 | **941 KB / 23 KB** |
| methodology | 28 / 28 | 501 / 5 | **1,000 KB / 23 KB** |
| briefing | 21 / 21 | 313 / 46 | **1,050 KB / 63 KB** |
| explanation of a proposal | 9 / 9 | 253 / 5 | **920 KB / 2 KB** |
| explanation of a risk | 12 / 12 | 47 / 46 | 66 KB / 63 KB |
| facility A detail | 14 / 14 | 25 / 5 | 75 KB / 0.1 KB |
| copilot ask ("Which medicines are critical at Facility A?") | 9 / 9 | 26 / 6 | 75 KB / 0.2 KB |
| forecast A x X (reads the stock paths) | 12 / **13** | 6 / 6 | 26 KB / 26 KB |
| models metrics | 8 / 8 | 638 / 638 | 1,011 KB / 1,011 KB (unchanged, see 5) |
| models eval (default page of 100 series) | 5 / 6 | 500 / 204 | **978 KB / 399 KB** |
| what-if A x X (`GET /whatif/risk`; review correction: it also loaded the stock paths it never used) | 13 / 13 | 6 / 5 | 26 KB / 23 KB |
| the other 13 endpoints | identical | identical | identical |

No endpoint has an N+1 pattern (statement counts are constant in the number of rows; list endpoints
batch-load facilities and medicines once via `load_refs`). The cost was JSON decoding of columns the
request never used.

### 2.2 Read latency, interleaved A/B on the same seed (n = 20 per run, before/after/before/after)

| Endpoint | p50 before (run 1 / run 2) ms | p50 after (run 1 / run 2) ms | change |
|---|---|---|---|
| risks | 67.2 / 71.2 | 30.1 / 36.3 | **-52 %** |
| explanation of a proposal | 56.8 / 69.5 | 27.6 / 27.6 | **-56 %** |
| briefing | 124.2 / 128.5 | 83.6 / 74.8 | **-37 %** |
| facilities | 24.4 / 22.4 | 14.2 / 18.1 | -31 % |
| methodology | 148.2 / 147.8 | 157.2 / 83.0 | -19 % (noisy) |
| copilot ask | 51.6 / 53.1 | 47.0 / 47.8 | -9 % |
| models eval (separate A/B pair, later) | 63.3 / 86.8 | 38.8 / 18.3 | -62 % |
| explanation of a risk | 36.3 / 46.5 | 49.8 / 49.0 | +19 % (noise: its work is unchanged, 2.1) |
| models metrics (control: code unchanged) | 137.8 / 168.8 | 268.7 / 149.4 | +36 % (noise) |

Direct in-process timings of the same functions (no HTTP, 5 calls each, same seed, cProfile harness):
briefing 155 -> 44 ms, risks 78 -> 27 ms, explanation proposal 51 -> 12 ms, explanation risk 40 -> 23 ms,
methodology 249 -> 60 ms.

### 2.3 Full benchmark, sequential (n = 30 reads; 3 restored writes; impact cold), p50 ms

| Endpoint | before | after | | Endpoint | before | after |
|---|---|---|---|---|---|---|
| dashboard | 22.4 | 17.1 | | signals | 21.7 | 25.3 |
| facilities | 17.9 | 13.5 | | quality summary | 12.7 | 17.4 |
| facility A | 30.6 | 24.9 | | quality issues | 13.4 | 18.8 |
| risks | 65.2 | 28.7 | | routing plan | 19.5 | 25.3 |
| expiry | 19.3 | 16.3 | | explanation risk | 43.6 | 47.0 |
| proposals | 30.2 | 27.3 | | explanation proposal | 73.6 | 23.6 |
| transfers | 17.8 | 16.6 | | briefing | 152.7 | 39.5 |
| forecast A x X | 29.7 | 27.2 | | alerts | 17.8 | 8.9 |
| models metrics | 119.2 | 150.8 | | availability X | 18.3 | 10.7 |
| models eval | 70.2 | 93.3 | | procurement | 19.4 | 13.1 |
| methodology | 131.7 | 78.8 | | solver stats | 16.9 | 11.9 |
| copilot ask | 41.4 | 26.5 | | what-if A x X | 66.7 | 45.3 |
| approve proposal (not reproduced, see 6) | 147.8 | 81.0 | | impact R=1, cold | 3,007 | 4,183 |
| sim advance 1 day | 22,385 | 19,730 | | impact R=20, cold (n=1) | 49,646 | 45,497 |
| engine recompute | 19,910 | 21,152 | | impact R=1, cached | 20.9 | 43.9 |

This full run predates the `GET /models/eval` paging change (its A/B is in 2.2). The pipeline-bound calls
(advance, recompute, impact) are within run-to-run noise: these changes did not touch their numeric cores
(see 4). p95 / max values and response sizes are in the JSON outputs.

### 2.4 Seed build and pipeline profile

| Phase (seed build) | before s | after s |
|---|---|---|
| network + catalogue | 0.11 | 0.05 |
| 365-day history + Scenario 0 | 1.12 | 0.79 |
| bulk insert (~150k rows) | 5.86 | 3.80 |
| engine pipeline | 23.92 | 17.29 |
| total | 31.0 | 21.9 |

(One seed build per side, minutes apart on the shared machine: the gap is mostly load, not a claimed
speed-up; only the explain / notify / optimise steps do less JSON work now.)

Pipeline steps (ms, seed build before -> after; median of 3 recomputes before -> after): validate 1,416 ->
860 (1,673 -> 1,527); forecast 2,412 -> 1,481 (2,855 -> 2,560); risk 6,736 -> 4,962 (5,835 -> 5,581);
expiry 29 -> 20; surplus 262 -> 151; **spikes 7,943 -> 6,562 (7,190 -> 8,421)**; optimise 4,113 -> 2,480
(1,530 -> 1,632); procure 239 -> 166; explain 628 -> 483 (438 -> 390); notify 25 -> 29. These differences
are mostly load: the numeric step code is unchanged; steps that read risk rows (explain, notify) decode less
JSON, and the optimiser step was restructured with identical outputs (section 3).

cProfile of one recompute on an idle-ish moment (9.4 s): space-time scan 3.0 s (`scan.baseline` 1.4 s,
`ebp_llr` 0.7 s, Monte Carlo null worlds 1.4 s), risk 2.7 s (`scipy.stats.nbinom.cdf` 0.7 s, inverse-CDF
`searchsorted` 0.3 s, FEFO path simulation 0.4 s), CP-SAT 0.43 s inside the optimise step, forecast 1.0 s.
`sim advance` = the same pipeline + `simulate_day` (1.5 s in that profile).
In a fresh process the first advance also pays 5.5 s of imports (scipy.stats 2.8 s, OR-Tools 0.9 s); the
server pays this once at start-up.

## 3. What changed, and proof of no behaviour change

| Change | Where | Why |
|---|---|---|
| `StockoutRisk.projected_stock` is a **deferred** column (lazy-loaded on access) | `db/models.py` | 248 x 60-day JSON stock paths (~0.9 MB) were decoded by every code path that loads a run's risk rows although only `GET /forecasts` (one row) reads them; that endpoint now issues 1 extra small SELECT. Paths that benefit: `GET /risks`, facility detail / inventory (`sim/views.py`), explanations and briefing (`explain/facts.py`), copilot tools, proposal check / edit / approve (`redistribute.load_series_stats`: only the 2 rows of the pair, so an approve decodes about 8 KB less JSON; the 148 -> 81 ms of 2.3 was load noise, see 6), and the optimise, procure, explain and notify pipeline steps |
| methodology selects 8 scalar `forecast_eval` columns instead of whole rows | `api/v1/methodology.py` | whole rows decoded each series' `details` (backtest folds) and `candidates` JSON (~1 MB) to compute 8 means |
| `GET /models/eval` counts in SQL and loads only the returned page (`LIMIT`) | `api/v1/models.py` | it loaded all 248 rows (each with its backtest-folds JSON) to return the first 100 and `len()` |
| index `ix_ledger_ref (ref_type, ref_id)` on `stock_ledger` | `db/models.py` | receiving a transfer (`transfers.receive`, also called by the time machine's auto-progress) looks up its `TRANSFER_OUT` ledger rows: full scan of 51k rows **10.5 ms -> 0.08 ms** (SQLite, seed DB, `EXPLAIN QUERY PLAN` now `SEARCH ... USING INDEX ix_ledger_ref`; review re-run: 7.6 ms -> 0.057 ms, median of 50). Dispatch does not use it (review correction). Side effect checked: the upload back-dated-count lookup (`ref_type = 'UPLOAD'`) now also uses it instead of the `batch_id` index; UPLOAD rows are rare, so it stays a small indexed search |
| index `ix_audit_entity (entity, entity_id)` on `audit_log` | `db/models.py` | `GET /audit?entity=&entity_id=` (the audit log only grows). Review correction: `GET /trace` does not filter the audit log by subject, so it does not use this index |
| considered and **rejected**: index on `consumption_daily(date)` | measured only | 28/56-day windows got 21-22 ms faster, but SQLite then also uses it for the 365-day impact load, which got slower (37 -> 69 ms) |

New indexes reach every database: `metadata.create_all` alone creates them only for new files (it skips a
table that already exists, with its indexes), so before the review an existing working DB (for example
`backend/data/*.db` copied from an older seed; `ensure_database()` copies the seed only when the working file
is missing) never got them. Review fix: `app/db/session.py::create_all` (run at start-up and by "Reset demo")
now also issues `CREATE INDEX IF NOT EXISTS` for every declared index (a no-op when present; a busy file only
logs a warning, indexes affect speed, not results). Guarded by `quality_gates/test_regressions.py`.

Evidence that outputs are unchanged:
- all 24 read responses are byte-identical before/after on the same seed (`--dump` + `diff -r`, re-checked
  for `models eval` / `models metrics` after the paging change), except the wall-clock `ms` fields inside
  the copilot answer;
- `simulate_day` refactor: identical SHA-256 over 4 simulated days of events, consumption, ledger, shipments
  and batches (golden test `quality_gates/test_clock_golden_digest.py`, digest computed with the old code);
- optimiser refactor: identical SHA-256 over a full recompute's 33 proposals, 165 alternatives and the step
  summary (minus timings) on the seed, all 16 CP-SAT solves OPTIMAL in both;
- builder's run of the full backend suite on its final code: **556 passed, 0 failed, 0 skipped** in
  10 min 53 s (`574c525`: 547 passed in 11 min 0 s; +9 tests in `app/tests/quality_gates`). Review run after
  the review fixes (558 tests): 556 passed, 2 failed. Both failures are wall-clock limits that ran over under
  heavy load (`test_runtime_r20`, `test_engines_i_fast_on_13x20x365`), and both pass when re-run alone on the new
  code and on `574c525`, with similar times (R = 20 fixture 57.3 s vs 63.3 s including the world build; pipeline
  21.1 s vs 18.2 s).

## 4. Complexity of the main algorithms (seed sizes)

| Algorithm | Size on the seed | Cost |
|---|---|---|
| Forecast (Croston-SBA / TSB / Holt-Winters, vectorised over series) | S = 248 series x T = 365 days; 4 backtest folds x 14 days; small smoothing grid | O(S x T x grid) per model, numpy-vectorised across series |
| Stock-out risk (Monte Carlo) | 248 series x P = 1,000 paths x H = 60 days = 14.9 M path-days | inverse-CDF table O(H x K) per series (K = max mean + 12 sd), sampling O(P x H x log K), FEFO O(P x H x batches) |
| Space-time scan (spikes / outbreaks) | 2 groups; circular zones of radius 15 km around each of F facilities (Z <= F^2); W = 6 windows (2-7 days); T days; R = 199 null worlds | O(R x Z x W x T) per group; the largest step (~3 s) |
| CP-SAT transfer optimisation | 16 medicines with feasible pairs; 4-66 variables and 8-105 constraints per medicine (520 / 905 in total); 110 ms total solve, all OPTIMAL | one small model per medicine (time cap `opt_time_limit_s` per solve): variables ~ feasible (donor batch, receiver) pairs + trip booleans |
| Vehicle routing (OR-Tools pickup and delivery) | n = depots + 2 x approved transfers nodes, 4 vans; seed has none approved (`NO_TRANSFERS`) | n^2 arc matrices built in Python once, evaluated in C++; search capped at 5 s; exact enumeration only up to a small job count |
| Impact simulator | 90 days x 3 policies (+ ablation) x R replications; MedRelay policy re-optimises daily | R = 1: ~3-4 s; R = 20: 45-50 s here under load (docs/engines/impact.md: 6.8 s idle for 60 replays) |

## 5. Honest limits and what is left

- **Single-process SQLite.** One writer at a time (WAL lets readers proceed); the pipeline runs inside the
  request that triggers it (advance, recompute: 10-25 s under load). Fine for a single-district demo; a
  multi-user deployment would move the pipeline to a background worker and use PostgreSQL.
- **Remaining top read offender:** `GET /models/metrics` (~55-150 ms depending on load) decodes ~1 MB of
  `forecast_eval.details` (backtest folds) per request, which its calibration-by-lead aggregate needs
  (`GET /models/eval` now decodes 399 KB for its default page). Suggested next step (not done, it changes
  the stored format): compute the coverage-by-lead aggregate in the forecast step and keep the folds in
  their own table, read only by `GET /models/backtest/...`.
- **Pipeline numeric cores not optimised.** The scan and risk steps dominate (about 6 of ~9 s); faster code
  (e.g. one vectorised `searchsorted` over all days) would change floating-point evaluation order and
  therefore needs a separate equivalence study; these changes required bit-identical outputs.
- **Noise.** Unchanged endpoints moved by up to about 35 % between run averages (one run of the control
  endpoint was 2x slower) because other jobs shared the CPU; the work counters in 2.1 and the
  byte-identical response check are the load-independent evidence.
- `EngineRun.steps` (~23 KB JSON with the per-medicine solver stats) is decoded by every request that reads
  the latest run (dashboard, methodology, solver stats); small, left as is.
- **The Data & trust page checks the whole audit chain on every visit.** For users with `audit:read` (Admin,
  Auditor) its header shows the chain badge, so each visit calls `GET /audit/verify` (a result younger than 30 s
  is reused). That call reads every audit row and recomputes its SHA-256 link: O(N) in the rows. A fresh seed has
  0 audit rows (read-only count on the seed database: `audit_log` 0, `audit_chain` 0), and every audited action
  adds one. One `verify_chain` call on a scratch copy of the seed with synthetic audit rows (median of 5 calls,
  shared machine): 2 ms for 0 rows, 138 ms for 1,000 rows, 990 ms for 10,000 rows. Fine for a demo session; a
  long-lived deployment would run the full check on demand or on a schedule, not on every visit (not done).
- **The medicine page loads two analysis panels on open.** Once the forecast is in, it also requests the what-if
  panel (`GET /whatif/risk` with the default inputs, p50 15.2 ms in section 7) and the backtest card
  (`GET /models/backtest/{facility}/{medicine}`), even if the user never scrolls down to them. Loading them only
  when they come into view would save two requests per visit (not done).

## 6. Independent review (adversarial re-verification, 9-10 Dec 23:40-00:50 IST)

An independent reviewer re-ran every measurement on the same machine (still shared with other jobs), against an
export of `574c525` (`git archive 574c525 backend scripts`), and tried to break the changes.

**Method and commands** (from the repo root; `<base>` = the exported `574c525` backend):

```powershell
# engine outputs: each side builds its OWN seed and prints normalised per-table digests (new --digest-only mode)
backend\.venv\Scripts\python.exe scripts\bench_api.py --backend <base> --digest-only
backend\.venv\Scripts\python.exe scripts\bench_api.py --digest-only
# work counters and response bodies, both sides on ONE seed file (so index presence is identical on both sides)
backend\.venv\Scripts\python.exe scripts\bench_api.py --backend <base> --seed <seed.db> --n 1 --warmup 1 --count --dump before\ --n-post 0 --n-impact 0 --n-impact20 0
backend\.venv\Scripts\python.exe scripts\bench_api.py --seed <seed.db> --n 1 --warmup 1 --count --dump after\ --n-post 0 --n-impact 0 --n-impact20 0
# latency: interleaved before / after / before / after on the same seed
backend\.venv\Scripts\python.exe scripts\bench_api.py [--backend <base>] --seed <seed.db> --only "briefing,risks" --n 40 --warmup 3 --n-post 0 --n-impact 0 --n-impact20 0
```

**Results**

| Check | Result |
|---|---|
| Engine outputs on the seed (risks 248, expiry 63, proposals 33, alternatives 165, procurement 32, surplus 133, forecasts 14,880, forecast_eval 248, forecast metrics 248, signals 137, alerts 29, data-quality 1, explanations 59 incl. facts, the run's step summaries, sim state) | **all 15 digests identical** between `574c525` and this branch, each from its own fresh seed build. Normalised: the run id's random suffix, `*_at` / `*_ms` / duration fields, `facts_hash` (it hashes the run id). Sensitivity check: a 1e-9 change in one risk probability, +1 on one proposal quantity or one step status changes the digest |
| Time machine with approvals (approve the first 4 proposals, then `simulate_day` x 6, scratch script) | identical on both codes: 46 events (RECEIPT, STOCKOUT, PROPOSAL_EXPIRED), ledger 52,006 rows, batches 1,842, shipments 2,442, proposals 33 |
| Golden digest of `test_clock_golden_digest.py` | recomputed by running the test's digest function against the `574c525` code: same value, so the golden was taken from the old code as claimed |
| Work counters (section 2.1) | reproduced exactly (same SQL counts, JSON values and KB for all 24 reads). One correction: `GET /whatif/risk` also changed (6 -> 5 JSON values, 26 -> 23 KB); 2.1 now lists it |
| Response bodies | 23 of 24 byte-identical; `copilot ask` differs only in `ms` and `tools_used[0].ms` |
| Ledger index | 7.6 ms -> 0.057 ms (median of 50, `seed` built by each side; plan `SCAN` -> `SEARCH ... ix_ledger_ref`) |
| Read latency, 3 interleaved pairs, n = 40 | risks p50 39.2 / 32.4 / 29.3 -> 26.0 / 20.4 / 15.9 ms (-34 % to -46 %); briefing 74.6 / 55.7 / 42.6 -> 41.1 / 34.2 / 37.6 ms (-12 % to -45 %). An earlier n = 20 pair under heavier load showed no briefing change (71-89 vs 88-94 ms): the direction holds, the size depends on load |
| Read latency, 2 interleaved pairs, n = 20 | risks 57 / 86 -> 27 / 24 ms; explanation proposal 49 / 49 -> 18 / 27 ms; models eval 127 / 66 -> 27 / 49 ms; methodology 109 / 158 -> 67 / 112 ms; models metrics (unchanged code) 89 / 108 -> 83 / 136 ms (noise) |
| **Approve: claim not reproduced** | HTTP approve on the same seed, DB restored before each call: 39 SQL statements on both sides; JSON decoded 17 values / 12 KB -> 15 values / 4.5 KB. p50 of 8 calls: 133 / 74 ms before, 110 / 85 ms after (single calls ranged 38-732 ms). The work saved is about 8 KB of JSON (well under 1 ms), so the "148 -> 81 ms" of 2.3 was load noise; it is not claimed any more |

**Defects found and fixed in the review**
- The new indexes never reached an existing database (`metadata.create_all` skips existing tables with their
  indexes, and `ensure_database()` keeps an existing working file). Fixed in `app/db/session.py::create_all`
  (`CREATE INDEX IF NOT EXISTS` for every declared index at start-up and on "Reset demo"); test
  `quality_gates/test_regressions.py::test_create_all_adds_new_indexes_to_an_existing_database`
  fails without the fix.
- Overstated or wrong statements corrected: approve speed-up (above); `ix_ledger_ref` serves receive, not
  dispatch; `ix_audit_entity` serves `GET /audit`, not `GET /trace`; the what-if endpoint row in 2.1; the
  `RUF046` / `E501` reasons in `pyproject.toml`.

**Also tried, no defect found**
- Deferral side effects: `projected_stock` is read in one place only (`GET /forecasts`, inside the request
  session, so no detached-instance error); new test `test_deferred_stock_paths_are_never_selected_by_list_reads`
  checks that the risk list, briefing and dashboard never select the column and that the risk list's SQL
  count does not grow with 25 more rows (it fails if the column is no longer deferred).
- `GET /models/eval` paging: `(run_id, facility_id, medicine_id)` is the primary key, so `ORDER BY ... LIMIT`
  returns exactly the old slice (no tie-order risk).
- Replaced `assert`s: each new `raise` sits on a path the old code could not reach without crashing (e.g.
  `route_feasible()` is already False for a missing route).
- mypy: no new `type: ignore` (12 -> 2, both pre-existing); the added `Any` annotations are on untyped
  third-party objects (ReportLab canvas, DB-API connection), polymorphic rows (`trace._load`) and numpy argmax
  holders. Cold-cache re-run: `574c525` with the new config 79 errors in 26 files, branch 0 in 87 files.
- Remaining limits are unchanged: wall-clock numbers come from a shared, loaded laptop (single calls varied
  more than 10x); trust the work counters, digests and byte-identical responses first.

**Second review pass (10 Dec, 06:05-06:45 IST, after the first review was interrupted)**
- `--digest-only` on `574c525` and on this branch, each building its own fresh seed: all 15 digests
  identical (for example `stockout_risk` 248 rows `8ae66bbbae5420af`, `transfer_proposals` 33 rows
  `bae72ab0bde2754d`, `forecasts` 14,880 rows `b9b6e5e2144a9f50`).
- `--count --dump` on one shared seed (built with `574c525`): all 24 rows of 2.1 reproduced to the same
  statement count, JSON value count and KB; 23 bodies byte-identical, `copilot ask` differs only in its two
  `ms` fields.
- Seed build wall time on that run: 19.4 s (`574c525`) vs 120.2 s (branch). The branch build overlapped a
  mypy run and the full suite. Its unchanged stages slowed just as much (history simulation 0.88 -> 3.39 s,
  inserts 3.5 -> 16.2 s), so this is machine load, not code. No new latency is claimed from it.
- No new latency A/B was run in this pass: the machine was saturated by the full suite (29.5 min instead of
  about 11). The latency ranges above stay the evidence of record.

## 7. Re-measured after the 10 Dec refactor

The 10 Dec code-quality refactor kept behaviour, apart from the security fixes it lists (`docs/CHANGELOG.md`,
10 Dec). Five read endpoints were timed again before and after it on a quiet machine (n = 30 calls each, p50; the
same endpoints and labels as 2.3):

| Endpoint | p50 before (ms) | p50 after (ms) | change |
|---|---:|---:|---:|
| risks | 11.4 | 8.8 | -23 % |
| forecast A x X | 8.5 | 6.1 | -28 % |
| signals | 8.2 | 6.3 | -23 % |
| routing plan | 7.0 | 4.8 | -31 % |
| what-if A x X | 22.0 | 15.2 | -31 % |

- The five responses have the same size in bytes as before, and the engine output digests (15 tables,
  `--digest-only`) are identical to before.
- None of the five got slower. The refactor did not aim at speed; this check shows it cost none on these reads.
- The machine was quiet this time, so compare the two columns with each other, not with 2.2 and 2.3 (those runs
  shared the machine with other jobs).
