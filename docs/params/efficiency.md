# Efficiency (backend)

Branch `params/quality` (from `574c525`). Machine: Windows 11 laptop, 12 logical CPUs, Python 3.11.9,
SQLite (WAL). **The machine was shared with other agents' test runs during every measurement**, so wall
times of unchanged endpoints moved by up to about 35 % between run averages (a single run up to 2x);
section 2 therefore also reports
load-independent work counters (SQL statements and JSON decoded per request), which do not depend on load.
All data is SIMULATED (seed 42, simulated today 2026-12-09).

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

Before = an export of `574c525` (`git archive`), after = this branch; same script, same venv, run back to back.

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
| the other 14 endpoints | identical | identical | identical |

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
| **approve proposal** | 147.8 | 81.0 | | impact R=1, cold | 3,007 | 4,183 |
| sim advance 1 day | 22,385 | 19,730 | | impact R=20, cold (n=1) | 49,646 | 45,497 |
| engine recompute | 19,910 | 21,152 | | impact R=1, cached | 20.9 | 43.9 |

This full run predates the `GET /models/eval` paging change (its A/B is in 2.2). The pipeline-bound calls
(advance, recompute, impact) are within run-to-run noise: this package did not change their numeric cores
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
| `StockoutRisk.projected_stock` is a **deferred** column (lazy-loaded on access) | `db/models.py` | 248 x 60-day JSON stock paths (~0.9 MB) were decoded by every code path that loads a run's risk rows although only `GET /forecasts` (one row) reads them; that endpoint now issues 1 extra small SELECT. Paths that benefit: `GET /risks`, facility detail / inventory (`sim/views.py`), explanations and briefing (`explain/facts.py`), copilot tools, proposal check / edit / approve (`redistribute.load_series_stats`, hence approve 148 -> 81 ms), and the optimise, procure, explain and notify pipeline steps |
| methodology selects 8 scalar `forecast_eval` columns instead of whole rows | `api/v1/methodology.py` | whole rows decoded each series' `details` (backtest folds) and `candidates` JSON (~1 MB) to compute 8 means |
| `GET /models/eval` counts in SQL and loads only the returned page (`LIMIT`) | `api/v1/models.py` | it loaded all 248 rows (each with its backtest-folds JSON) to return the first 100 and `len()` |
| index `ix_ledger_ref (ref_type, ref_id)` on `stock_ledger` | `db/models.py` | dispatch / receive look up a transfer's ledger rows: full scan of 51k rows **10.5 ms -> 0.08 ms** (SQLite, seed DB, `EXPLAIN QUERY PLAN` now `SEARCH ... USING INDEX ix_ledger_ref`) |
| index `ix_audit_entity (entity, entity_id)` on `audit_log` | `db/models.py` | `GET /audit?entity=&entity_id=` and `GET /trace`; the audit log only grows |
| considered and **rejected**: index on `consumption_daily(date)` | measured only | 28/56-day windows got 21-22 ms faster, but SQLite then also uses it for the 365-day impact load, which got slower (37 -> 69 ms) |

New indexes are created by `create_all` for new databases (the seed is rebuilt at image build); an existing
SQLite file keeps working without them (no migration needed, nothing reads them by name).

Evidence that outputs are unchanged:
- all 24 read responses are byte-identical before/after on the same seed (`--dump` + `diff -r`, re-checked
  for `models eval` / `models metrics` after the paging change), except the wall-clock `ms` fields inside
  the copilot answer;
- `simulate_day` refactor: identical SHA-256 over 4 simulated days of events, consumption, ledger, shipments
  and batches (golden test `params_quality/test_clock_refactor.py`, digest computed with the old code);
- optimiser refactor: identical SHA-256 over a full recompute's 33 proposals, 165 alternatives and the step
  summary (minus timings) on the seed, all 16 CP-SAT solves OPTIMAL in both;
- the full backend suite passes on the final code: **556 passed, 0 failed, 0 skipped** in 10 min 53 s
  (`574c525`: 547 passed in 11 min 0 s; +9 tests in `app/tests/params_quality`).

## 4. Complexity of the main algorithms (seed sizes)

| Algorithm | Size on the seed | Cost |
|---|---|---|
| Forecast (Croston-SBA / TSB / Holt-Winters, vectorised over series) | S = 248 series x T = 365 days; 4 backtest folds x 14 days; small smoothing grid | O(S x T x grid) per model, numpy-vectorised across series |
| Stock-out risk (Monte Carlo) | 248 series x P = 1,000 paths x H = 60 days = 14.9 M path-days | inverse-CDF table O(H x K) per series (K = max mean + 12 sd), sampling O(P x H x log K), FEFO O(P x H x batches) |
| Space-time scan (spikes / outbreaks) | 2 groups; circular zones of radius 15 km around each of F facilities (Z <= F^2); W = 6 windows (2-7 days); T days; R = 199 null worlds | O(R x Z x W x T) per group; the largest step (~3 s) |
| CP-SAT transfer optimisation | 16 medicines with feasible pairs; 4-66 variables and 8-105 constraints per medicine (520 / 905 in total); 110 ms total solve, all OPTIMAL | one small model per medicine (time cap `opt_time_limit_s` per solve): variables ~ feasible (donor batch, receiver) pairs + trip booleans |
| Vehicle routing (OR-Tools pickup and delivery) | n = depots + 2 x approved transfers nodes, 4 vans; seed has none approved (`NO_TRANSFERS`) | n^2 arc matrices built in Python once, evaluated in C++; search capped at 5 s; exact enumeration only up to a small job count |
| Impact simulator | 90 days x 3 policies (+ ablation) x R replications; MedRelay policy re-optimises daily | R = 1: ~3-4 s; R = 20: 45-50 s here under load (docs/depth/impact.md: 6.8 s idle for 60 replays) |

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
  therefore needs a separate equivalence study; this package required bit-identical outputs.
- **Noise.** Unchanged endpoints moved by up to about 35 % between run averages (one run of the control
  endpoint was 2x slower) because other agents' jobs shared the CPU; the work counters in 2.1 and the
  byte-identical response check are the load-independent evidence.
- `EngineRun.steps` (~23 KB JSON with the per-medicine solver stats) is decoded by every request that reads
  the latest run (dashboard, methodology, solver stats); small, left as is.
