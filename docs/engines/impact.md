# Depth package "impact": honest uncertainty, sensitivity and what-if

Owner files: `backend/app/sim/impact.py`, `backend/app/api/v1/impact.py`, `backend/app/api/v1/whatif.py`,
`backend/app/tests/impact_whatif/**` (new tests; the original `tests/impact/**` pass unchanged).
Every number below was measured on the demo seed (`python -m app.db.seed_demo`), sim date 2026-12-09
(replay 2026-12-09 .. 2027-03-08), sim seed 42, 12 facilities plus the district warehouse, 20 medicines,
228 demand series. All data is simulated.

## 1. Headline (90 simulated days, R = 20 demand replications)

| KPI (mean over 20 replications, [p05, p95]) | Reactive | Static max-min | MedRelay |
|---|---|---|---|
| Stockout days (facility x medicine days with unmet demand) | 635.7 [612.0, 657.1] | 29.95 [23.9, 38.0] | **11.7** [6.9, 18.1] |
| Unmet units | 1,436.4 [1,349, 1,533] | 47.1 [32.0, 59.1] | **18.3** [7.9, 28.1] |
| Units expired | 295.6 [253.6, 337.1] | 295.6 [253.6, 337.1] | **247.3** [214.6, 286.4] |
| Service level (1 - unmet / demand) | 0.9511 | 0.9984 | **0.9994** |
| Transport cost (INR) | 0 | 0 | 59,462 [53,248, 67,739] |

Paired (same demand) differences, MedRelay minus baseline, over the 20 replications:

| | vs Reactive | vs Static max-min |
|---|---|---|
| Stockout days, mean difference [95% t-interval] | -624.0 [-632.2, -615.8] | -18.25 [-20.4, -16.1] |
| Replications where MedRelay has fewer stockout days (win share) | **20 / 20 = 1.00** | **20 / 20 = 1.00** |
| Exact two-sided sign test p | 1.9e-6 | 1.9e-6 |
| Units expired, mean difference | -48.35 [-54.2, -42.5] (20/20 wins) | -48.35 (20/20 wins) |
| Transport INR per stockout day avoided (ICER, [95% bootstrap CI]) | **95.3** [91.9, 98.9] | **3,258** [2,973, 3,645] |
| Net INR per stockout day avoided (transport - waste avoided) | 95.1 [91.6, 98.7] | 3,251 [2,968, 3,619] |
| Transport INR per unmet unit avoided | 41.9 [40.5, 43.5] | 2,065 [1,874, 2,321] |
| Expiry waste avoided (INR, mean [p05, p95]) | 137.0 [87.0, 171.3] | 137.0 [87.0, 171.3] |

Target "MedRelay win share on stockout days vs Reactive >= 0.8": **reached, measured 1.00** (also 1.00 vs
static max-min). Replication 0 is exactly the original single replay (MedRelay 12 / static 30 / Reactive 635
stockout days), and its stockout days lie inside the 90% replication interval [p05, p95] of every policy.

Honest reading: against static max-min MedRelay avoids ~18 stockout days per 90 days at ~3,258 INR of
transport each; the waste saving (137 INR) is negligible next to transport cost because simulated unit costs
are small. Against the purely reactive practice the benefit is ~624 stockout days at ~95 INR each.

### The advantage over static max-min does not grow with the horizon (review measurement)

Same seed, R = 20, paired MedRelay minus static max-min stockout days (re-measured by the reviewer; the UI
offers 30 / 60 / 90 days, the API allows up to 180):

| Horizon | Reactive | Static max-min | MedRelay | MedRelay - static [95% t-interval] | Wins / losses (of 20) | Sign test p |
|---|---|---|---|---|---|---|
| 30 days | 144.05 | 22.45 | 9.0 | -13.45 [-15.24, -11.66] | 20 / 0 | 1.9e-6 |
| 60 days | 258.85 | 25.05 | 9.8 | -15.25 [-17.16, -13.34] | 20 / 0 | 1.9e-6 |
| 90 days | 635.7 | 29.95 | 11.7 | -18.25 [-20.36, -16.14] | 20 / 0 | 1.9e-6 |
| 180 days | 1,885.2 | 70.25 | 59.45 | -10.8 [-14.52, -7.08] | 19 / 1 | 4.0e-5 |

Between day 91 and day 180 MedRelay accumulates more stockout days (+47.75) than static max-min (+40.3), so
the 180-day gap is smaller than the 90-day gap and MedRelay loses one replication (replication 0: 64 vs 66).
Of the four horizons measured, the 90-day headline (the UI default) has the largest gap; the gap does not
keep widening with the horizon. The cause of the late-horizon stockouts was not investigated in this time
box. MedRelay beats Reactive in 20 / 20 replications at every horizon.

### Where the gain comes from (ablation, same 20 replications)

A fourth, hidden policy "MedRelay without transfers" (MedRelay's weekly forecast + max-min procurement, no
redistribution) splits MedRelay's paired gain over static max-min into forecasting and transfers:

| Stockout days (mean over 20 replications) | Static max-min | MedRelay without transfers | MedRelay |
|---|---|---|---|
| Mean [p05, p95] | 29.95 [23.9, 38.0] | 34.75 [23.0, 47.2] | 11.7 [6.9, 18.1] |

| Paired effect on stockout days | Mean [95% t-interval] | Wins / losses (of 20) | Sign test p | Share of total |
|---|---|---|---|---|
| Forecasting (static -> no-transfers) | **+4.8** [+2.1, +7.5] (worse) | 4 / 16 | 0.012 | -26% |
| Transfers (no-transfers -> MedRelay) | **-23.05** [-25.8, -20.3] | 20 / 0 | 1.9e-6 | +126% |
| Total (static -> MedRelay) | -18.25 [-20.4, -16.1] | 20 / 0 | 1.9e-6 | 100% |

Unmet units: forecasting +10.3 [+4.0, +16.6] (5 wins / 14 losses / 1 tie, p = 0.064), transfers -39.1
[-45.4, -32.8]. Expiry waste: the whole reduction (-48.35 units) comes from transfers (forecasting changes it
by 0.0).

**Finding, reported as measured: on this seed MedRelay's procurement forecast (recent 28-day mean x seasonal
ratio) is slightly WORSE than the static 365-day mean for the max-min policy; all of MedRelay's advantage over
static max-min comes from redistribution.** The 28-day window has a noisier mean and sd than a full year of
history for these mostly stationary simulated series, and the max-min safety stock is sized on it. The
forecasting engine itself (backtested elsewhere) is not used by this replay, which uses this cheap proxy.

## 2. Replications (method)

The replay (plan 6.9) starts from the current DB state and runs in memory. Demand of series i on day t of
replication r is drawn from the simulator's own demand model (negative binomial with mean
mu_i(t) = base_i x weekday x season, Scenario 0 series low-noise):

- r = 0: `rng_for("impact", seed, date)` - bit-for-bit the original single run (tested);
- r >= 1: `rng_for("impact", seed, date, "rep", r)`.

Inside a replication the three policies face the same demand (common random numbers), so the comparison is
paired. Shared precomputation: the DB load, routes, medicine info and the expected-mean matrix
mu [228 x days] are computed once; a replication only draws `days` NB vectors (same RNG consumption order as
`demand.sample_day`). The 4 x R replays (3 policies + the attribution ablation) are independent jobs run in a
thread pool of
min(4, cpu_count) threads (CP-SAT releases the GIL; measured: 4 MedRelay replays 3.14 s serial vs 1.12 s on
4 threads). Each job owns its world and RNG streams and CP-SAT runs with one worker and a fixed seed, so the
result does not depend on the thread count (tested with 1 vs 4 threads). Caveat (review): CP-SAT's limit is
wall-clock time (2 s in the replay), so determinism holds only while every solve finishes with status OPTIMAL;
a time-limited (FEASIBLE) solve could make results depend on machine load. Measured in the reviewer's
instrumented re-run (90 days with 4 and 2 threads, 30 / 60 / 180 days with 4 threads, all R = 20, machine at
full load): 15,092 solves, all OPTIMAL; median 24 ms and p99 337 ms in the 90-day run; slowest call 3.9 s
wall including Python model building under GIL contention (the search itself is capped at 2 s). The response
does not report a time-limited-solve count.

Replication 0 was also checked against the ORIGINAL replay code (commit b01b6c5) on the same seed: the
`policies` blocks (KPIs, details and series) are identical for 14, 90 and 180 days, and a test pins the
replication-0 demand to the original generator `demand.sample_day(rng_for("impact", seed, date))`. The noise
of different replications is uncorrelated (|corr| < 0.05 over 20,520 series-days, tested), so replications
are independent draws rather than shifted copies of one stream.

Per policy and KPI: mean, sample sd (ddof = 1), p05 / p50 / p95 (numpy linear interpolation), min, max, and
the 95% Student-t interval of the mean (`mean_ci95_low/high` = mean +/- t(0.975, R-1) x sd / sqrt(R)). The two
answer different questions: p05-p95 is the spread of 90-day outcomes one could see; the mean interval is how
precisely R = 20 replications pin down the expected outcome (MedRelay stockout days: mean 11.7, 95% CI
[9.88, 13.52], i.e. +/-15.6%; Reactive 635.7 [627.3, 644.1], +/-1.3%).

Paired differences d_r = MedRelay_r - baseline_r:
- diff_mean, diff_std, 95% Student-t interval diff_mean +/- t(0.975, R-1) x sd / sqrt(R);
- p05 / p95 of the d_r;
- win / tie / loss shares by the KPI's direction (lower is better except service level; transfers have no
  direction);
- exact two-sided binomial sign test on the non-tied replications (no normality assumption);
- `crn_variance_reduction` = 1 - Var(d) / (Var(MedRelay) + Var(baseline)): how much variance pairing on common
  random numbers removes compared with independent runs. Measured (R = 20): vs static max-min 0.45 on stockout
  days, 0.53 on unmet units, 0.51 on service level, 0.88 on units expired; vs Reactive only 0.08 on stockout
  days (Reactive's own noise dominates and is weakly correlated with MedRelay's), 0.88 on units expired.

Cost-effectiveness (per baseline): ICER = mean(transport_MR - transport_base) / mean(stockout days avoided),
the same per unmet unit avoided, and net = (transport - waste avoided) / stockout days avoided. 95% percentile
bootstrap over replications (2,000 resamples, pairs kept, RNG `rng_for("impact-bootstrap", seed, days, R)`);
no interval is reported when the bootstrap denominator is not positive in at least half of the resamples.

## 3. Sensitivity (tornado)

One parameter at a time; every variant replays replications 0-4 (SENSITIVITY_REPLICATIONS = 5) with the same
demand paths as the baseline, so the deltas are paired. Policies: Reactive and MedRelay.

| Parameter | Baseline | Low | High |
|---|---|---|---|
| Facility lead time (warehouse -> facility) | 7 days | 3.5 (orders arrive after 4) | 10.5 (11) |
| Demand level (shift the policies did not see in history) | x1.0 | x0.8 | x1.2 |
| Target service level (safety-stock z = Phi^-1(SL)) | 0.95 | 0.90 | 0.99 |
| Max transfer distance | 60 km | 30 km | 90 km |

Demand x m uses unbiased stochastic rounding floor(D x m + U), U ~ U(0, 1) shared by both multipliers of a
replication, so the x1.2 path is >= the x0.8 path in every cell.

Measured (mean of replications 0-4; baseline MedRelay 8.8, Reactive 633.6, gap 624.8 stockout days):

| Rank | Parameter | MedRelay stockout days low / high | delta vs baseline | Reactive low / high | Gap (avoided) low / high | Swing MedRelay | Swing gap |
|---|---|---|---|---|---|---|---|
| 1 | Facility lead time | 41.0 / 13.6 | +32.2 / +4.8 | 423.8 / 878.6 | 382.8 / 865.0 | 27.4 | 482.2 |
| 2 | Demand level | 6.6 / 20.0 | -2.2 / +11.2 | 321.2 / 893.2 | 314.6 / 873.2 | 13.4 | 558.6 |
| 3 | Service level | 13.0 / 7.6 | +4.2 / -1.2 | 633.6 / 633.6 | 620.6 / 626.0 | 5.4 | 5.4 |
| 4 | Max transfer distance | 11.4 / 8.8 | +2.6 / 0.0 | 633.6 / 633.6 | 622.2 / 624.8 | 2.6 | 2.6 |

MedRelay transport cost moves with the variants: lead 3.5 / 10.5 days -> 90,774 / 53,987 INR; demand x0.8 /
x1.2 -> 37,176 / 93,477 INR; SL 0.90 / 0.99 -> 52,458 / 69,133 INR; 30 / 90 km -> 41,366 / 59,605 INR.

Findings (honest):
- MedRelay beats Reactive under every one-at-a-time variant (gap >= 314.6 stockout days).
- The gap is driven by demand level and lead time (Reactive is very sensitive to both); service level and
  distance only move MedRelay (Reactive ignores safety stock and transfers: its numbers are exactly
  unchanged, which is a tested invariant).
- **Counter-intuitive result, not hidden: a SHORTER lead time (3.5 days) gives MedRelay MORE stockout days
  (41.0 vs 8.8).** Cause: the donor rule keeps only P90 cover for (lead time + review period) days - the same
  rule as the live engine (`app/engines/surplus.py`: cover_days = lead time + review period), so this is a
  property of the product's donor rule, not of the replay. A shorter lead time releases more "excess" stock to
  transfers (units transferred 722 -> 1,504, mean of replications 0-4) and leaves donors thinner against
  demand noise before their own replenishment arrives. Before this package the
  transfer horizon was a constant 7 days, which made it worse (61.2 stockout days, transport 151,647 INR,
  4,444 units transferred); the horizon now follows the lead-time parameter (identical at the default 7
  days, so the default results are unchanged). A minimum donor cover independent of the lead time would be
  the next fix; not done in this time box.
- Widening the transfer radius beyond 60 km changes nothing on this seed (all useful donors are within 60
  km); tightening to 30 km costs +2.6 stockout days.

## 4. What-if risk for one series

`GET /api/v1/whatif/risk` re-runs the risk engine's Monte Carlo (`app.engines.risk`: `demand_moments`,
`sample_demand`, `simulate_stock`, `risk_level`, `sort_score`) for one facility x medicine with the latest
run's stored forecast quantiles and the current stock (`risk.load_stock`, so approved-not-dispatched transfers
are already netted out). The baseline and the scenario use the same demand paths, drawn with the risk step's
own RNG key `rng_for(sim_date, "risk", facility, medicine)` and `params.mc_paths` (1,000) paths, so

- the baseline reproduces the engine: on the seed, the recomputed level equals the stored level for
  **248 / 248** series; P(stockout 7/14/30 d) is identical for 222 / 248 and differs by at most **0.003**
  otherwise (the forecasts table stores P10/P50/P90 rounded to 3 decimals; the risk step used the unrounded
  values);
- every delta is a paired difference and the response is monotone by construction:
  - demand_mult m scales each path with unbiased stochastic rounding D' = floor(m x D + U), U ~ U(0, 1) drawn
    once per path and day (after the risk step's draws, so the baseline paths stay the engine's) and shared by
    every multiplier, so D' is nondecreasing in m on every path and E[D'] = m x D; the expected rate used for
    days of cover and the CRITICAL rule is m x mean. (Review fix: the first version rounded half-up,
    floor(m x D + 0.5). Most series have small daily counts (201 of 248 have a mean below 3 per day), so the
    realised multiplier was far from the request: x0.5 gave 1.32 x the requested demand on the median series
    (up to 1.98 x), x1.2 gave 0.94 x (0.83 x, i.e. no change at all, on some series), while days of cover and
    the CRITICAL rule used exactly m x mean. With stochastic rounding the realised / requested ratio is
    0.97-1.01 on all 248 series; a test checks 0.93-1.07 per series and 0.98-1.02 at the median.)
  - on_hand_delta > 0 adds a lot that does not expire within the horizon, < 0 removes units FEFO (nested
    stock sets);
  - incoming_delta > 0 adds one delivery arriving after the scenario lead time (ceil, at least day 1), < 0
    removes pending units, latest arrivals first;
  - lead_time_days replaces the lead time in the CRITICAL rule (stock + incoming within the lead time vs the
    expected lead-time demand). This one is deliberately not claimed monotone (a longer lead time also counts
    more incoming shipments).
  Measured: 600 monotonicity checks (demand x {0.5..3}, stock -1000..+1000, every 5th of the 248 series = 50
  series), 0 violations (re-measured after the rounding fix, now on the level rank, the three probabilities
  and the units needed); the tests repeat this on 21 series for demand, stock and incoming, and on 21 more
  series for every output (level, probabilities, sort score, units needed, stockout-day quantiles).
- At demand_mult = 1.0 with the other inputs at their baseline values the response equals `risk.assess` on
  the same inputs exactly (tested on 25 series); differences from the STORED rows come only from the rounded
  stored forecasts and from inputs that changed after the run (see Limitations).
- `units_for_target`: the smallest extra non-expiring stock that brings P(stockout within 14 days) to <= 5%,
  by bisection over the same paths (valid because P is nonincreasing in extra stock); tested minimal (x
  reaches the target, x - 1 does not).

Runtime: median 19.5 ms per series in-process (load + Monte Carlo + 2 bisections), max 180 ms (first, cold
call) over all 248 series; re-measured by the reviewer after the rounding fix on a fully loaded machine:
median 24.7 ms, max 139 ms. The API test asserts a median < 300 ms end to end.

## 5. Endpoints

### POST /api/v1/sim/impact?days=90&replications=20&sensitivity=false (permission `impact:run`: ADMIN)

`days` 7..180 (default 90); `replications` 1..50 (default **20**; 422 outside); `sensitivity` (default
false). Cached in-process by (latest run id, state fingerprint, days, replications, sensitivity). The state
fingerprint covers the stock and pending shipments and, since the review, every input an admin can change
without a new engine run: the engine params (PUT /settings), the medicines' VED class, unit cost and pack size
(PATCH /medicines) and the facilities' cold-chain / fridge state. Before the fix a replay computed under the
old settings was served after a settings change (reproduced: max_transfer_km 60 -> 10 still returned the old
MedRelay result with 23 transfers over 14 days; a fresh replay differs; tested). Unchanged
fields: `days, seed, label, start_date, end_date, notes, policies[] {key, name, kpis, details, series}` =
replication 0 (the current UI keeps working). Added:

```json
{
  "replications": {"count": 20, "method": "replication 0 = the single replay above; ...",
                   "values": {"MEDRELAY": {"stockout_days": [12, 5, 7, 12, 8, 10, 11, 9, 14, 13, 11, 20, 10, 12, 9, 13, 18, 7, 16, 17], "...": []},
                              "REACTIVE": {"...": []}, "STATIC_MAXMIN": {"...": []}}},
  "uncertainty": {"MEDRELAY": {"stockout_days": {"mean": 11.7, "std": 3.8947, "p05": 6.9, "p50": 11.5, "p95": 18.1, "min": 5.0, "max": 20.0,
                                              "mean_ci95_low": 9.8772, "mean_ci95_high": 13.5228}, "...": {}}},
  "paired": {"MEDRELAY_vs_REACTIVE": {"stockout_days": {"diff_mean": -624.0, "diff_std": 17.5978, "ci95_low": -632.236, "ci95_high": -615.764,
                                                        "p05": -646.55, "p95": -600.85, "win_share": 1.0, "tie_share": 0.0, "loss_share": 0.0,
                                                        "sign_test_p": 1.907e-06, "crn_variance_reduction": 0.0758}, "...": {}},
             "MEDRELAY_vs_STATIC_MAXMIN": {"...": {}}},
  "cost_effectiveness": {"MEDRELAY_vs_REACTIVE": {
      "stockout_days_avoided": {"mean": 624.0, "...": 0}, "unmet_units_avoided": {}, "incremental_transport_inr": {},
      "waste_inr_avoided": {"mean": 136.99, "...": 0}, "net_cost_inr": {},
      "inr_per_stockout_day_avoided": {"estimate": 95.2919, "ci95_low": 91.9016, "ci95_high": 98.8924},
      "net_inr_per_stockout_day_avoided": {"estimate": 95.0724, "ci95_low": 91.6276, "ci95_high": 98.6699},
      "inr_per_unmet_unit_avoided": {"estimate": 41.9309, "ci95_low": 40.4651, "ci95_high": 43.5203},
      "method": "ratio of replication means (ICER); 95% percentile bootstrap ..."}, "MEDRELAY_vs_STATIC_MAXMIN": {}},
  "attribution": {"method": "ablation on the same demand replications: ...",
                  "ablation_policy": {"key": "MEDRELAY_NO_TRANSFERS", "name": "MedRelay without transfers (forecast + max-min only)",
                                      "uncertainty": {"stockout_days": {"mean": 34.75, "...": 0}}},
                  "stockout_days": {"total": {"diff_mean": -18.25, "...": 0}, "forecasting": {"diff_mean": 4.8, "...": 0},
                                    "transfers": {"diff_mean": -23.05, "...": 0}, "share_forecasting": -0.263, "share_transfers": 1.263},
                  "unmet_units": {}, "units_expired": {}, "value_wasted_inr": {}},
  "runtime": {"main_s": 6.8, "workers": 4},
  "sensitivity": {"replications": 5, "method": "...",
                  "baseline": {"medrelay_stockout_days": 8.8, "reactive_stockout_days": 633.6, "gap_stockout_days": 624.8},
                  "rows": [{"parameter": "facility_lead_time_days", "label": "Facility lead time", "unit": "days", "baseline_value": 7.0,
                            "low": {"value": 3.5, "medrelay_stockout_days": 41.0, "reactive_stockout_days": 423.8, "gap_stockout_days": 382.8,
                                    "delta_medrelay_stockout_days": 32.2, "delta_gap_stockout_days": -242.0,
                                    "medrelay_service_level": 0.9979, "medrelay_transport_cost_inr": 90774.2},
                            "high": {"value": 10.5, "...": 0},
                            "swing_medrelay_stockout_days": 27.4, "swing_gap_stockout_days": 482.2}, "..."],
                  "ranking_medrelay": ["facility_lead_time_days", "demand_multiplier", "service_level", "max_transfer_km"],
                  "ranking_gap": ["demand_multiplier", "facility_lead_time_days", "service_level", "max_transfer_km"]}
}
```

`sensitivity` (and `runtime.sensitivity_s`) only when `sensitivity=true`. `runtime` is the wall time of the
computation that filled the cache. Roles: 401 without a token, 403 for every role without `impact:run`
(officer, pharmacist, warehouse, auditor).

### GET /api/v1/whatif/risk (any logged-in user; pharmacists only their own facility)

Query: `facility_id`, `medicine_id` (required); `demand_mult` 0..5 (default 1.0); `lead_time_days` (0, 180]
(default: the engine's lead time for the series); `on_hand_delta`, `incoming_delta` integers in
[-1,000,000, 1,000,000] (default 0). Errors: 401, 403 (pharmacist, other facility), 404 (unknown facility /
medicine, or no forecast for the series in the latest run), 409 (no engine run), 422 (bounds).

Example (Facility A x Medicine X, a Scenario 0 CRITICAL series):
`GET /api/v1/whatif/risk?facility_id=2&medicine_id=3&demand_mult=1.2&incoming_delta=200`

```json
{
  "label": "What-if on simulated data (stock planning support, not a prediction and not clinical advice)",
  "run_id": "...", "sim_date": "2026-12-09", "facility": {"id": 2, "...": ""}, "medicine": {"id": 3, "...": ""},
  "inputs": {"demand_mult": 1.2, "lead_time_days": 7.0, "baseline_lead_time_days": 7.0, "on_hand_delta": 0,
             "incoming_delta": 200, "incoming_delta_date": "2026-12-16", "paths": 1000, "horizon_days": 60},
  "baseline": {"on_hand": 5, "incoming_qty": 60, "daily_p50": 1.2111, "days_of_cover": 4.13, "lead_time_days": 7.0,
               "p_stockout_7d": 0.864, "p_stockout_14d": 0.999, "p_stockout_30d": 1.0,
               "days_p10": 2.0, "days_p50": 4.0, "days_p90": 7.0, "stockout_date_p50": "2026-12-13",
               "level": "CRITICAL", "sort_score": 11.863,
               "projected_stock": [{"date": "2026-12-09", "p10": 2.0, "p50": 4.0, "p90": 5.0},
                                   {"date": "2026-12-10", "p10": 1.0, "p50": 3.0, "p90": 4.0}, "... 60 days"]},
  "scenario": {"on_hand": 5, "incoming_qty": 260, "daily_p50": 1.4534, "days_of_cover": 3.44,
               "p_stockout_7d": 0.917, "p_stockout_14d": 0.917, "p_stockout_30d": 0.917,
               "days_p10": 2.0, "days_p50": 3.0, "days_p90": 6.0, "level": "CRITICAL", "sort_score": 11.751,
               "...": ""},
  "delta": {"p_stockout_7d": 0.053, "p_stockout_14d": -0.082, "p_stockout_30d": -0.083, "days_p50": -1.0,
            "days_p90": -1.0, "daily_p50": 0.2423, "incoming_qty": 200.0, "sort_score": -0.112,
            "level_from": "CRITICAL", "level_to": "CRITICAL", "level_rank_change": 0, "...": 0},
  "units_for_target": {"target": "P(stockout within 14 days) <= 0.05", "baseline_extra_units": 19,
                       "scenario_extra_units": 11},
  "stored": {"level": "CRITICAL", "p_stockout_7d": 0.864, "p_stockout_14d": 0.999, "p_stockout_30d": 1.0,
             "days_p50": 4.0, "on_hand": 5},
  "method": "Risk-engine Monte Carlo re-run for one series: ..."
}
```

Reading: with 20% more demand, a 200-unit delivery that lands on day 7 still leaves 92% of paths stocking out
before it arrives (on-hand 5 units, ~3.4 days of cover at the higher rate), so the series stays CRITICAL; 11
extra units on the shelf today would be needed to bring the 14-day risk to 5% (19 at today's demand and
without the delivery). (Numbers re-measured after the rounding fix; with the old round-half-up scaling the
same request showed 87%, because x1.2 was realised as only about x1.1 on this low-count series.)

## 6. Runtimes (this machine: 12 logical CPUs, 4 worker threads)

| Run | Wall time |
|---|---|
| Single replay, 90 days (R = 1; MedRelay ~1.1 s of it, CP-SAT dominated) | ~1.2 s |
| 90 days x R = 20, 3 policies only (60 replays, measured BEFORE the ablation was added), 4 threads, idle machine | **6.8 s** |
| Current code: 90 days x R = 20 = 80 replays (3 policies + ablation), 4 threads, re-measured by the reviewer while other processes ran (the reviewer's probes / tests and other agents' jobs) | 45.0 s |
| same, 2 threads (same load period) | 31.7 s |
| Current code, R = 20, 4 threads, same load: 30 / 60 / 180 days | 12.8 s / 33.6 s / 111.3 s |
| same, while the full test suite ran in parallel | 10.5 s |
| same, machine shared with other agents' jobs: 1 / 2 / 4 threads | 30.9 s / 18.4 s / 17.0 s |
| with the attribution ablation (+20 light replays, no CP-SAT), CPU at 100% from other jobs | 24.2 s |
| + sensitivity (8 variants x 5 replications x 2 policies = 80 replays) | +12.6 s (+15.4 s under load); total 21.4 s |
| What-if, one series | median 19.5 ms, max 180 ms |
| Seed build (unchanged by this package) | ~7 s |

Target "90 days, R = 20 under ~25 s": reached on an idle machine (6.8 s for the 60 replays without the
ablation; the 80-replay idle time of the current code was not re-measured because the machine was never idle
during the review); 17.0-24.2 s while other jobs kept this machine's CPU at 100%; NOT reached under heavier
load (45.0 s re-measured with 4 threads, 31.7 s with 2) or single-threaded on a loaded machine (30.9 s). A
1-vCPU host would need `replications=10`. The runtime test asserts < 45 s, which the heaviest-load
measurement above reached, so that test can fail on a saturated shared machine. On a 2-vCPU host expect
roughly 12-18 s idle for the first call (builder's estimate, not measured); results are cached per state
afterwards (the cache key includes days, replications and sensitivity).

Consequence for the CURRENT UI (main tree): the Impact page auto-runs `POST /sim/impact?days=90` without a
`replications` parameter, so it now gets the R = 20 default and waits for it on the first call per state
(previously one replay, ~1.2-1.4 s). The response shape it reads is unchanged. Either the UI passes
`replications` explicitly or the server warms the cache after each engine run; neither is done here.

## 7. Tests (`backend/app/tests/impact_whatif`, 33 tests: 23 by the builder, 10 by the reviewer)

- `test_replications.py`: replication 0 = the single replay (policies identical); replications differ and are
  deterministic; interval ordering and replication-0 containment; paired statistics recomputed from the raw
  values; win share >= 0.8 with the 95% interval below 0 and sign-test p < 0.01; ICER and net ICER recomputed,
  inside the bootstrap CI; CRN variance reduction recomputed; attribution effects add up to the total and the
  transfer effect wins >= 80%; R = 20 x 90 days under 45 s; deterministic and identical with 1 or 4 threads; bounds;
  helper functions; tornado (ordering, recomputed deltas, Reactive invariant under service level and distance,
  demand monotone, MedRelay ahead under every variant); scaled demand monotone and unbiased; API (401/403 for
  officer and pharmacist, 200 for admin, new fields, 422 bounds, sensitivity block).
- `test_whatif.py`: `evaluate` equals `risk.assess` on the same random numbers; baseline reproduces all stored
  levels on the seed (probabilities within 0.01); identity scenario has zero deltas; monotone in demand, stock and
  incoming; `units_for_target` minimal; FEFO / latest-first delta helpers; API scope (pharmacist own 200, other
  facility 403, officer 200), validation (422, 404), determinism and median latency < 300 ms.
- `test_uncertainty_properties.py` (adversarial review): replication-0 demand equals the original `demand.sample_day`
  generator; replications are uncorrelated draws; the policies of a replication share its demand; every
  interval recomputed from the raw values (mean t-interval, paired t-interval of the differences, narrower than
  the unpaired Welch interval whenever pairing removes variance, percentiles, exact sign test); the cache
  follows settings changes through the API (failed before the fix); the fingerprint covers medicine and
  facility edits (failed before the fix); what-if at multiplier 1.0 equals `risk.assess` exactly; the what-if
  multiplier is unbiased (failed before the fix: at x0.5 the realised demand was e.g. 1.17-1.67 x the
  requested on the checked low-count series); what-if monotone on every
  output; RBAC for warehouse, auditor and a second pharmacist.
- The original `tests/impact` (11 tests) pass unchanged.

## 8. Changes to existing behaviour

- `POST /sim/impact` now defaults to `replications=20` (the old single replay is replication 0 and stays in
  `policies`); the library function `impact.simulate()` keeps `replications=1` as its default. The response
  adds `replications`, `uncertainty`, `paired`, `cost_effectiveness`, `attribution`, `runtime` and, on request,
  `sensitivity`.
- MedRelay's transfer horizon follows `facility_lead_time_days` (was a constant 7 = the default lead time):
  identical results at the default; only non-default lead times change.
- Warehouse -> facility order arrival rounds the lead time half-up (3.5 -> 4, 10.5 -> 11; was Python's
  banker's rounding: 10.5 -> 10). Identical for integral lead times (default 7).
- Review: the impact cache key also covers the engine params, the medicines' VED class / unit cost / pack size
  and the facilities' cold-chain state (a settings change now recomputes instead of serving a stale replay).
- Review: what-if `demand_mult` uses unbiased stochastic rounding (scenario numbers for m != 1 changed; the
  baseline and m = 1 are unchanged).

## 9. Limitations

- Replications vary demand only. The initial stock, pending shipments, supplier lead times and the CP-SAT
  solution for a given state are fixed, so the intervals are demand-uncertainty intervals, not full model
  uncertainty (no parameter or structural uncertainty except through the tornado).
- R = 20 gives a coarse tail: p05 / p95 interpolate between the 1st/2nd and 19th/20th order statistics. The
  t-interval assumes roughly normal paired differences; the sign test does not.
- The tornado uses 5 replications per variant and changes one parameter at a time (no interactions). The
  lead-time finding above shows MedRelay's donor rule is not robust to short lead times.
- The attribution ablation judges the replay's cheap procurement forecast (28-day mean x seasonal ratio), not
  the backtested forecasting engine of the live pipeline; "forecasting does not help" applies to that proxy on
  these mostly stationary simulated series.
- Transport cost is per vehicle trip from the route table; waste is valued at simulated unit cost, which is
  small, so "waste INR avoided" is minor next to transport cost.
- What-if keeps the forecast quantiles of the latest run (no re-forecast) and scales demand paths rather than
  re-fitting a distribution; its lead time only enters the CRITICAL rule (as in the engine). Stored forecasts
  are rounded to 3 decimals, hence the <= 0.003 differences from the stored risk rows.
- What-if uses the CURRENT stock and the CURRENT engine params (`mc_paths`, lead time), not those of the run:
  engine runs do not store their params. After PUT /settings or a stock change without a new run, the
  baseline can differ from the `stored` row (both are returned so the difference is visible).
- The attribution is a sequential decomposition (static -> +forecasting -> +transfers). The other order
  (transfers without the forecast first) was not computed, so any interaction between the two is booked
  under transfers; the "100% from transfers" reading holds for this order only.
- The ICER bootstrap drops resamples whose mean denominator is not positive (and reports no interval when
  more than half are dropped). On the seed no resample was dropped (20 / 20 wins), but with weak effects the
  interval would be conditional on a positive effect.
- Determinism relies on every CP-SAT solve ending OPTIMAL within its 2 s wall-clock limit (all 15,092
  measured solves did); the response does not flag a time-limited solve.
- Everything is simulated; nothing here is clinical advice.

## 10. Adversarial review (after the build)

Checked by re-running the code and new tests, not by reading only:

| Attack | Result |
|---|---|
| Replications not independent (same or shifted demand) | Not found: noise of different replications uncorrelated (abs(corr) < 0.05); replication 0 is the original generator; tested |
| Policies of a replication on different demand | Not found: identical demand units for all four replays; tested |
| Intervals mislabelled / paired computed unpaired | Not found: every interval recomputed from the raw values; the paired interval is the t-interval of the differences; doc labels match (p05-p95 = spread, CI = mean) |
| Headline numbers | Reproduced exactly on a fresh seed (all KPIs, intervals, ICERs, attribution) |
| Cached results served for different parameters | **Defect, fixed**: settings / medicine / fridge edits were not in the cache key |
| What-if vs risk engine at multiplier 1.0 | Exact match with `risk.assess`; 248 / 248 levels match the stored rows |
| What-if demand multiplier | **Defect, fixed**: round half-up was biased for low counts (x1.2 realised as x1.0, i.e. no change, on some series; x0.5 as x0.66 on the median series) |
| Monotonicity | 0 violations in 600 checks after the fix; tested on every output |
| Runtime claims | 6.8 s idle was for 60 replays before the ablation; current code 45.0 s under heavy load (doc corrected) |
| Horizon | Advantage over static max-min shrinks at 180 days (19 / 20 wins); added to section 1 |
| Backward compatibility of /sim/impact | Shape unchanged (replication 0 identical to the original code for 14 / 90 / 180 days); latency of the current UI's auto-run grows (R = 20 default) |
| RBAC | 401 / 403 as documented for every role; pharmacist scope on what-if; tested |
