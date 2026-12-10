# Forecasting: probabilistic forecasts, evaluation and calibration

Measured at commit `e41bd6c` (9 Dec 2026). Code: `backend/app/engines/forecast.py`, `backend/app/engines/evaluation.py`
and `backend/app/api/v1/models.py`; tests: `backend/app/tests/forecast_evaluation/`.
All data is SIMULATED. Every number below was computed by that code on the demo seed
(`python -m app.db.seed_demo --out <tmp>/seed.db`, sim date 2026-12-09, 248 series), unless stated otherwise.

## 1. What changed, in one paragraph

Plan 6.1 had one model per demand class and P10/P90 bands from pooled backtest residuals. The forecast step
now backtests **six candidate models** for every facility x medicine series on **rolling origins**, scores
their **probabilistic** forecasts with proper scoring rules (pinball loss at P10/P50/P90, CRPS), **calibrates**
the bands with one-sided split-conformal offsets learned only from earlier origins, **selects** a model per
series by mean pinball loss, and measures, without leakage, whether that selection is actually better than a
fixed rule (**nested evaluation**). One `forecast_eval` row per series per run stores the scoreboard, the
before/after calibration and the backtest folds; three endpoints expose it.

## 2. Method

### 2.1 Input and classification (unchanged)
Demand `y_t = qty_issued + unmet_qty` (DECISIONS D7), last `FIT_DAYS = 180` days, warehouse series use the
network demand (D5). Syntetos-Boylan classification: ADI = T / #non-zero days, CV^2 of non-zero sizes;
SMOOTH (ADI < 1.32, CV^2 < 0.49), ERRATIC (ADI < 1.32), INTERMITTENT (CV^2 < 0.49), LUMPY.

### 2.2 Candidate models (numpy, vectorised over series x parameter grid)
| key | model | point forecast made at origin o (uses y_1..y_{o-1} only) |
|---|---|---|
| `ets` | Holt-Winters ETS(A,N,A), period 7 | l_t = l_{t-1} + a e_t, s_t = s_{t-7} + g e_t; yhat_{o+j} = l_o + s_{o+j-7k}; (a, g) in {0.02..0.35} x {0, 0.05, 0.15} |
| `ses` | simple exponential smoothing | l_t = l_{t-1} + a (y_t - l_{t-1}); flat; a in {0.02, 0.05, 0.1, 0.2, 0.3, 0.5} |
| `ma` | moving average | mean of the last 28 days; flat |
| `naive` | seasonal naive | yhat_{o+j} = y_{o+j-7} (last week repeated) |
| `croston` | Croston with SBA bias correction | (1 - a/2) z_t / p_t, z, p updated on demand days; a in {0.05..0.3} |
| `tsb` | Teunter-Syntetos-Babai | pi_t z_t, pi updated every day (b), z on demand days (a) |

Smoothing parameters are chosen per series from the grid by the **online** one-step SSE accumulated up to the
origin, so each origin's parameter choice uses only data before it. All forecasts are clipped at 0.

### 2.3 Rolling origins
* `h = backtest_horizon_days = 14`, `F = backtest_folds = 4`. **Folds**: origins T-56, T-42, T-28, T-14
  (four non-overlapping 14-day windows ending yesterday). These are the windows that are scored.
* **Dense origins**: every 7 days back from T-14 down to day 28 (about 21 origins for T = 180), plus the fold
  origins. They provide out-of-sample h-step errors for the bands and the conformal scores.
* **No leakage**: a forecast made at origin o uses `Y[:, :o]`; its band uses errors of forecasts whose whole
  window ended before o; its conformal offset uses scores of those earlier forecasts; the calibration groups
  (demand class) and the scale are computed on `Y[:, :o_1]` (data before the first fold). Test
  `test_no_leakage_changing_data_after_an_origin_keeps_that_fold` rewrites all data from fold k's origin on
  and checks that every candidate's point forecasts and calibrated bands for folds <= k are bit-identical.

### 2.4 Base quantile bands (empirical, variance-stabilised h-step error quantiles)
For model m and origin o, pool the **standardised** errors `z = (y - yhat) / sqrt(max(yhat, 1))` of the forecasts
made at dense origins o' with `o' + h <= o` and `o' >= o - 90` (the "last 90 days" of plan 6.1; up to 11 windows =
154 errors per series):

    P10_base,t = yhat_t + Q_0.10(z) * sqrt(max(yhat_t, 1)),   P90_base,t = yhat_t + Q_0.90(z) * sqrt(max(yhat_t, 1))

(empirical prediction intervals, Williams & Goodman 1971; Lee & Scholtes 2014). The square-root scaling is the
Poisson / negative-binomial variance-stabilising choice: days with lower forecast demand (e.g. Sundays at a PHC)
get narrower bands. Measured against raw (unscaled) errors on the seed (builder's measurement, before the review
fix of section 2.7): mean pinball 0.3856 -> 0.3853, SMOOTH P10
coverage 0.136 -> 0.120 (nominal 0.10), spread of SMOOTH P90 coverage across the 14 lead days 0.113 -> 0.071,
CRPS 0.9636 -> 0.9660 (slightly worse); kept as default (`BAND_SCALING = "sqrt"`, `"none"` restores raw errors).
With no earlier window (very short histories) standardised seasonal differences of the last 90 days are a proxy.

### 2.5 Conformal-style calibration (per demand class and model)
Score of an earlier forecast: `s = (y - q_base) / scale`, where `scale` is the series' in-sample
seasonal-naive MAE (the MASE denominator), so series of different size can be pooled. For each demand class c,
model m and level tau in {0.1, 0.9}, pool the scores of all series of class c from origins whose band was itself
estimated from >= 6 earlier windows (`MIN_ERR_ORIGINS`; earlier origins have too few errors and are
systematically too narrow) and take the one-sided split-conformal quantile

    delta_{c,m,tau} = s_(k),   k = ceil((n+1) tau) for tau >= 0.5,  floor((n+1) tau) for tau < 0.5

(the floor/ceil choice is conservative for the central 80 % interval; groups with < 30 scores get delta = 0).
Calibrated band: `P_tau,t = clamp(yhat_t + Q_tau(z) * sqrt(max(yhat_t, 1)) + delta_{c,m,tau} * scale)` with
`0 <= P10 <= P50 <= P90`; the scored and stored fold bands are rounded to 3 decimals like the forecasts table.

* **Backtest folds** are calibrated with offsets learned only from origins whose windows ended before the
  fold's origin (cross-fitting in time), so the "after" coverage is out of sample.
* **Production** uses offsets from all origins with `o' + h <= T`, grouped by the current demand class.
* **P50 is not adjusted.** P50 is the selected model's point forecast because the risk, expiry and surplus
  engines sum daily P50 into cumulative demand; the daily median of an intermittent series is 0, which would make
  those projections meaningless (see Limitations).

### 2.6 Scores (`app/engines/evaluation.py`)
* Pinball loss `QS_tau(y, q) = max(tau (y - q), (tau - 1)(y - q))`, averaged over the F x h = 56 backtest days.
  `pinball_mean = (QS_0.1 + QS_0.5 + QS_0.9) / 3`; `scaled_pinball = pinball_mean / scale` (comparable across
  series, like the M5 scaled pinball loss).
* **CRPS approximation**: `CRPS = 2 * integral_0^1 QS_tau dtau` is approximated by
  `(2/9) * sum_{tau = 0.1..0.9} QS_tau(y, q(tau))` with q(tau) piecewise-linear through (0.1, P10), (0.5, P50),
  (0.9, P90). Exact for a point forecast (reduces to |y - x|, i.e. MAE). Tails beyond P10/P90 are not
  represented; since tail quantile scores are smaller than central ones the rule **over-estimates** a Gaussian
  forecast's CRPS by about 10 % (measured 4.95 vs closed form 4.51 for N(50, 8^2), 200 000 draws; the test
  asserts a ratio in (1.0, 1.15)).
* Coverage `share(y <= P_tau)` (ideal tau) and **mid coverage** `share(y < P_tau) + 0.5 share(y = P_tau)`, the
  expected randomised-PIT coverage for count data with ties (Czado, Gneiting & Held 2009).
* MASE (MAE / in-sample seasonal-naive MAE before the first fold), WAPE as before.
* **FVA %** = `100 * (1 - pinball_mean_model / pinball_mean_naive)`, where the naive benchmark is the seasonal-naive
  candidate with its own calibrated empirical bands (apples to apples).
* **Is the FVA significant?** One-sided **Diebold-Mariano** test per series on the daily loss differential
  `d_t = QSbar_naive,t - QSbar_model,t` (QSbar = mean of the three pinball losses) over the 56 contiguous backtest
  days: `DM = mean(d) / sqrt(V_HAC / n)`, `V_HAC` Newey-West with Bartlett weights up to lag h - 1 = 13 (the
  windows overlap in information), times the Harvey-Leybourne-Newbold factor
  `sqrt((n + 1 - 2h + h(h - 1)/n) / n)`, p-value from Student t(n - 1). Monte Carlo under H0 with MA(13)
  differentials and n = 56: false-positive rate 11.3 % at nominal 5 % (33.6 % if the dependence is ignored), so
  "significant" is indicative, not exact (test `test_diebold_mariano_size_with_overlapping_horizons`).

### 2.7 Model selection
* **Pool by class** (Syntetos-Boylan-Croston prior): SMOOTH {ets, ses, ma, naive}; ERRATIC {all six};
  INTERMITTENT and LUMPY {croston, tsb}.
* **Score**: mean calibrated pinball loss over the 4 folds; tie-break MASE, then candidate order.
* **Margin**: the best pooled candidate replaces the class default (ETS for smooth/erratic; Croston-SBA for
  intermittent/lumpy) only if its loss is >= 5 % lower (`SELECT_MARGIN`), because 56 days per series make small
  differences noise (measured below). TSB has to clear the margin against Croston-SBA too. *Review fix*: the
  first version used "the better of Croston-SBA/TSB" as the intermittent default, which bypassed the margin: on
  the seed 27-30 % of all series switched model at every 14-day refit, 73 % of those switches Croston <-> TSB,
  with no accuracy gain. With the fixed default the churn is 8-12.5 % and the out-of-sample pinball loss is
  unchanged (section 6, "Selection stability").
* All-zero series keep the "Zero demand" forecast and are excluded from the aggregates.
* **Nested evaluation (honest)**: the reported fold metrics of the selected model are optimistic because the
  folds were used to choose it. So for k = 2..4 each policy chooses a model on folds < k (with the demand class
  computed on data before fold k) and is scored on fold k (scaled pinball). Policies: `class_gated` (production),
  `class_gated_no_margin`, `unconstrained` (best of all six), `class_rule_v1` (the previous engine: ETS for
  smooth/erratic, Croston/TSB by MAE), `seasonal_naive`.

### 2.8 Production forecast (60 days)
`P50 = yhat` of the selected model at origin T; `P10/P90 = clamp(P50 + (Q_tau(z) sqrt(max(P50_k, 1)) + delta * scale) * w_k)` with
`w_k = max(1, sqrt((k+1)/h))`: the bands are validated for the 14-day backtest horizon and widened with
sqrt(horizon) beyond it (an assumption, not validated beyond day 14).

## 3. Parameters
| name | value | where |
|---|---|---|
| FIT_DAYS | 180 | history window used for fitting |
| backtest_folds / backtest_horizon_days | 4 / 14 | `EngineParams` (settings page) |
| EVAL_STEP | 7 days | dense origin spacing |
| ERR_WINDOW | 90 days | error pool for the bands (plan 6.1) |
| BAND_SCALING / BAND_FLOOR | "sqrt" / 1.0 | errors standardised by sqrt(max(yhat, 1)) |
| WARMUP | 28 days | first origin |
| MIN_ERR_ORIGINS | 6 | an origin feeds conformal scores only if its band used >= 6 earlier windows |
| MIN_CAL_SCORES | 30 | below this a (class, model) group gets no offset |
| SELECT_MARGIN | 0.05 | 5 % improvement needed to leave the class default |
| quantiles | 0.1 / 0.5 / 0.9 | |

## 4. Storage
`forecast_eval` (one row per series per run, pruned with the run like `forecast_metrics`):
`selected_model` (key: ets / ses / ma / naive / croston / tsb / zero), `pinball_p10/p50/p90`, `crps`,
`coverage_p10/p50/p90` (calibrated, share <=), `fva_pct`, `candidates` (6 entries:
`{model, name, eligible, selected, rank, pinball_mean, crps, mase, coverage_p10, coverage_p90}`; rank is over all
six, so an ineligible model can rank above the selected one), `details`:
`{demand_class, calibration_class, selected_model_name, h, n_points, pinball_mean, scaled_pinball, scale,
naive_pinball, mase, wape, before{pinball_p10, pinball_p90, pinball_mean, crps, coverage_p10, coverage_p90},
mid_coverage{p10,p50,p90}, mid_coverage_before{p10,p90}, best_unconstrained, dm_vs_naive{stat, p_value}, nested_scaled_pinball{policy: x},
band_offsets{base_p10, base_p90, conformal_p10, conformal_p90} (units/day, production), folds[4]{origin, actual[14],
p10[14], p50[14], p90[14], naive[14]}}`. About 1 MB of JSON per run (3 runs kept).

The forecast step summary (`engine_runs.steps[forecast].summary`) gains `eval` (network aggregates incl.
`conformal_offsets` per class and model) and `eval_rows`. `forecast_metrics.p90_coverage` is now the calibrated,
cross-fitted P90 coverage of the selected model (same value as `forecast_eval.coverage_p90`).

## 5. Endpoints (all require login; pharmacists see their own facility only)

### GET /api/v1/models/metrics (extended additively)
Existing keys unchanged; `spike_eval` now passes through **every** key of the spikes step summary (with
`n_events`, `n_signals` as ints); `series[]` items gain `pinball_mean`, `crps`, `fva_pct`. New keys (seed values,
officer view):
```json
{
  "mean_pinball": 0.3861, "mean_pinball_before": 0.3867, "mean_scaled_pinball": 0.2892, "mean_crps": 0.9673,
  "fva": {"median": 21.46, "share_positive": 0.9194, "n": 248, "share_significant": 0.5081,
          "share_naive_significant": 0.0161},
  "model_selection": {"Holt-Winters weekly": 70, "Moving average 28d": 6, "Simple exp. smoothing": 11,
                      "Croston-SBA": 157, "TSB": 4},
  "selection_eval": {"nested_scaled_pinball": {"class_gated": 0.2931, "class_gated_no_margin": 0.2938,
                     "unconstrained": 0.3064, "class_rule_v1": 0.2932, "seasonal_naive": 0.371},
                     "share_unconstrained_best_differs": 0.6371, "n_series": 248},
  "calibration": {
    "overall": [
      {"q": 0.1, "nominal": 0.1, "adjusted": true, "observed_before": 0.4002, "observed_after": 0.4001,
       "mid_before": 0.2744, "mid_after": 0.2559},
      {"q": 0.5, "nominal": 0.5, "adjusted": false, "observed_before": 0.588, "observed_after": 0.588, "...": "..."},
      {"q": 0.9, "nominal": 0.9, "adjusted": true, "observed_before": 0.8895, "observed_after": 0.9076,
       "mid_before": 0.8894, "mid_after": 0.9076}],
    "by_class": {"SMOOTH": ["...same shape..."], "INTERMITTENT": ["..."], "ERRATIC": ["..."], "LUMPY": ["..."]},
    "by_lead": [{"lead": 1, "p10": 0.3851, "p90": 0.9133}, "...", {"lead": 14, "p10": 0.3871, "p90": 0.8942}]},
  "spike_eval": {"precision": 0.6667, "recall": 0.6, "n_events": 5, "n_signals": 6, "spikes": 134, "outbreaks": 2,
                 "eval_days": 60, "eval_start": "2026-10-10", "outbreak_eval_start": "2026-01-07"}
}
```
Aggregates are recomputed per request over the series the user may see (pharmacist: own facility).
`observed_*` = share of actuals <= Pq; `mid_*` = randomised-PIT coverage (ties count half); `by_lead` = calibrated
coverage per lead day of the backtest windows, recomputed from the stored folds (equals the engine's in-memory
value, tested).

### GET /api/v1/models/backtest/{facility_id}/{medicine_id}
403 for a pharmacist asking for another facility; 404 for unknown ids or no row in the latest run.
Real response for Facility A x Medicine X (arrays shortened). SES is 4.9 % better than ETS on the folds, under the
5 % margin, so the class default (ETS) is kept; TSB/Croston rank higher but are not allowed for a SMOOTH series:
```json
{
  "facility": {"id": 2, "label": "A"}, "medicine": {"id": 3, "label": "X"}, "run_id": "R20261209-4d3754",
  "demand_class": "SMOOTH", "selected_model": "ets", "selected_model_name": "Holt-Winters weekly",
  "metrics": {"pinball_p10": 0.1002, "pinball_p50": 0.2376, "pinball_p90": 0.1248, "pinball_mean": 0.1542,
              "scaled_pinball": 0.3006, "crps": 0.3882, "coverage_p10": 0.125, "coverage_p50": 0.6071,
              "coverage_p90": 0.875, "mase": 0.9265, "wape": 0.3971, "fva_pct": 18.92, "naive_pinball": 0.1901},
  "before_calibration": {"pinball_p10": 0.1001, "pinball_p90": 0.1268, "pinball_mean": 0.1548, "crps": 0.3876,
                         "coverage_p10": 0.125, "coverage_p90": 0.8571},
  "mid_coverage": {"p10": 0.125, "p50": 0.6071, "p90": 0.875},
  "best_unconstrained": "tsb",
  "dm_vs_naive": {"stat": 1.013, "p_value": 0.1577},
  "nested_scaled_pinball": {"class_gated": 0.2847, "class_gated_no_margin": 0.2746, "unconstrained": 0.2693,
                            "class_rule_v1": 0.2876, "seasonal_naive": 0.3336},
  "band_offsets": {"base_p10": -0.591, "base_p90": 0.902, "conformal_p10": -0.007, "conformal_p90": 0.072},
  "candidates": [
    {"model": "ets", "name": "Holt-Winters weekly", "eligible": true, "selected": true, "rank": 5,
     "pinball_mean": 0.1542, "crps": 0.3882, "mase": 0.9265, "coverage_p10": 0.125, "coverage_p90": 0.875},
    {"model": "ses", "name": "Simple exp. smoothing", "eligible": true, "selected": false, "rank": 3,
     "pinball_mean": 0.1466, "crps": 0.3674, "mase": 0.8643, "coverage_p10": 0.2857, "coverage_p90": 0.9643},
    {"model": "tsb", "name": "TSB", "eligible": false, "selected": false, "rank": 1, "pinball_mean": 0.1432, "...": "..."},
    "... (ma, naive, croston)"
  ],
  "folds": [{"origin": "2026-10-14", "dates": ["2026-10-14", "2026-10-15", "2026-10-16", "..."],
             "actual": [2.0, 1.0, 3.0, "..."], "p10": [0.604, 0.351, 0.963, "..."],
             "p50": [1.055, 0.79, 1.499, "..."], "p90": [1.998, 1.71, 2.615, "..."], "naive": [1.0, 0.0, 1.0, "..."]},
            "... 3 more folds (2026-10-28, 2026-11-11, 2026-11-25)"],
  "horizon_days": 14, "n_points": 56, "calibration_class": "SMOOTH"
}
```
`folds[k].p10/p50/p90` are the calibrated bands of the selected model, exactly as scored; `naive` is the
seasonal-naive point forecast for the same window.

### GET /api/v1/models/eval?facility_id=&medicine_id=&limit=100
`limit` 1..1000. Response `{run_id, total, items[]}`; each item = the backtest object above without `folds`
(`facility`, `medicine`, `run_id`, `demand_class`, `selected_model`, `selected_model_name`, `metrics`,
`before_calibration`, `mid_coverage`, `best_unconstrained`, `nested_scaled_pinball`, `band_offsets`,
`candidates`, `dm_vs_naive`). Pharmacists: defaults to their facility, 403 for another `facility_id`. Before the first engine
run: `{"run_id": null, "total": 0, "items": []}`.

## 6. Measured results (demo seed, 248 series, 4 folds x 14 days)
How: `python -m app.db.seed_demo --out <tmp>/seed.db`, then read `engine_runs.steps[forecast].summary.eval` and
`GET /models/metrics` (officer). All series with non-zero history (248).

Numbers after the review fix (fixed Croston-SBA default, section 2.7); the builder's pre-fix values are given
where they differ.

| measure | value |
|---|---|
| selected models | ETS 70, Croston-SBA 157, TSB 4, SES 11, MA-28 6 (seasonal naive 0) (pre-fix: Croston-SBA 93, TSB 68) |
| mean pinball loss (units/day), calibrated / before calibration | 0.3861 / 0.3867 (pre-fix 0.3853 / 0.3859: the in-sample argmin was slightly more optimistic) |
| mean scaled pinball | 0.2892 |
| mean CRPS (approx.) | 0.967 |
| FVA vs seasonal naive (pinball) | median **+21.5 %**, positive for **91.9 %** of series (in-sample selection, see walk-forward below) |
| FVA significant (one-sided DM, p < 0.05) | **50.8 %** of series better than naive; 1.6 % significantly worse (indicative only: oversized test, selection bias) |
| median MASE / share beating naive (MAE) | 0.8885 / 87.1 % (before these changes: 0.8878 / 87.1 %) |
| pharmacist A's view (20 series) | FVA median +25.2 %, positive 100 %, significant 65 %; P90 0.884 -> 0.899 |

Calibration (share of actuals <= Pq on the backtest folds; "after" is out of sample by cross-fitting in time):

| class (series) | P10 before -> after | P50 | P90 before -> after |
|---|---|---|---|
| all | 0.400 -> 0.400 (mid 0.274 -> 0.256) | 0.588 | **0.890 -> 0.908** |
| SMOOTH (84) | 0.120 -> 0.120 (mid 0.113 -> 0.112) | 0.512 | **0.884 -> 0.901** |
| INTERMITTENT (159) | 0.555 -> 0.555 (mid 0.364 -> 0.335) | 0.629 | 0.894 -> 0.914 |
| ERRATIC (3) | 0.161 -> 0.161 | 0.548 | 0.845 -> 0.827 |
| LUMPY (2) | 0.259 -> 0.259 | 0.580 | 0.848 -> 0.857 |

P90 coverage by lead day (all classes) ranges 0.876-0.956 with no trend from day 1 (0.913) to day 14 (0.894); the
two high values (days 5 and 12) are the same weekday, because all fold origins fall on the same
weekday: low-demand days are still slightly over-covered (raw-error bands: SMOOTH spread 0.113, sqrt bands 0.071).

**Walk-forward holdout of the whole production pipeline (independent review check).** The fold metrics above
still contain in-sample choices (the selected model). To check the production system end to end, the whole
`fit_and_forecast` (classification, selection, calibration) was refitted at cutoffs T-56, T-42, T-28 and T-14
on the 180 days before each cutoff, and its *production* P10/P50/P90 for the next 14 days were scored against
the actuals, which that fit never saw (248 series x 56 days; seasonal naive refitted the same way with its own
calibrated bands as the FVA benchmark):

| measure (walk-forward, out of sample) | value |
|---|---|
| mean pinball loss | 0.3886 (fold estimate 0.3861; pre-fix code also 0.3886) |
| P90 coverage, conformal offsets off -> on | 0.884 -> **0.900** (SMOOTH 0.879 -> 0.888, INTERMITTENT 0.888 -> 0.907) |
| P10 coverage (all / SMOOTH / INTERMITTENT) | 0.401 / 0.122 / 0.555 |
| FVA vs seasonal naive | median +21.5 %, positive for 92.3 % of series |

So the calibration gain is real out of sample (+0.016 on P90 overall), but smaller for SMOOTH series than the fold
table suggests (0.888, not 0.901). Reproduce: refit `fit_and_forecast(D[:, c-180:c], 14)` at the four cutoffs
(`D` = `load_history(...).demand`); for the "off" row make `conformal_offset` return 0.

**Selection stability** (share of series whose selected model changes between consecutive 14-day refits, same
walk-forward): 8.9 / 12.5 / 11.3 / 8.1 % after the review fix (remaining changes mostly ETS <-> SES <-> MA on
smooth series; 8 of 101 are demand-class changes); pre-fix 27.4 / 30.2 / 27.0 / 28.6 %, 204 of 281 changes being
Croston <-> TSB.

Selection policies, nested (fold k scored with the model chosen on folds < k; mean scaled pinball, lower is better):

| policy | scaled pinball |
|---|---|
| class_gated, 5 % margin (production) | **0.2931** (-0.03 %; pre-fix 0.2934) |
| class_rule_v1 (previous engine's rule) | 0.2932 |
| class_gated, no margin | 0.2938 (+0.2 %) |
| unconstrained (best of six) | 0.3064 (+4.5 %) |
| seasonal naive | 0.3710 (+26.5 %) |

Margin sweep (builder's measurement, raw-error bands and the pre-fix intermittent default, same data): 0 % ->
0.2951, 2 % -> 0.2951, 5 % -> 0.2945, 10 % -> 0.2945, 20 % -> 0.2942 (class rule 0.2939): larger margins converge
to the class rule.

Synthetic checks (tests): i.i.d. N(50, 8^2), 60 series: P10/P50/P90 coverage 0.105 / 0.514 / 0.896 before and
0.096 / 0.514 / 0.898 after calibration. Noise that grows over time (sd 2 -> 14), 80 series: the empirical bands
alone under-cover (P10 0.175, P90 0.824); after the conformal offsets 0.104 / 0.893.

Speed (same process, same data, alternating runs): `fit_and_forecast` on the seed's 248 series takes about 0.2 s
(0.17-0.35 s; previous engine 0.02-0.07 s; profile: 38 % empirical quantiles over the 22 origins, 20 % conformal
offsets, 13 % scoring); building the 248 `forecast_eval` rows 0.06 s. Whole seed: 6.75 s vs 5.95 s for the base
commit when the laptop was quiet; later, with five other test suites running on the same machine, base
15.1 / 20.0 s and the new code 13.3-18.5 s, i.e. machine load dominates and the change adds about 0.3 s of CPU.
Review re-check on the final commit (the selection fix does not change the computation): seed 7.7 / 8.5 s
(other test runs still active), `fit_and_forecast` 0.31-0.33 s for the 248 series, about 1.07 MB of eval JSON.
No scipy import in the forecast step (the DM p-value uses a pure-numpy t approximation).
Scenario 0 unchanged (re-checked after the review fix): A x X and B x Y CRITICAL (p7 0.864 / 0.937); proposals
B->A X 16, A->B Y 37, C->B Z 18 on Windows (a Linux seed build gives C->B Z 20 with the same code and pinned
versions; the platform changes this one quantity) (network-wide: 8 CRITICAL as before; 33 proposals after the fix, 36 before it,
35 on the base commit, because forecasts and bands of some non-Scenario-0 intermittent series changed with the
selected model; all nine Scenario 0 facility x medicine series are SMOOTH).

## 7. Tests (`backend/app/tests/forecast_evaluation`, 46 tests)
* `test_evaluation.py`: pinball loss vs hand-computed values; CRPS = |y - x| for point forecasts and within
  (1.0, 1.15) of the closed-form Gaussian CRPS; quantile interpolation; coverage and mid coverage with ties;
  conformal order statistics; FVA; Diebold-Mariano power and size (MA(13) Monte Carlo); t approximation vs scipy.
* `test_selection_calibration.py`: Croston/TSB selected on synthetic intermittent series and ETS on smooth
  weekly-seasonal series (ETS beats SES and MA there); calibrated coverage within 0.07 of nominal on a known
  distribution; calibration fixes under-covering bands under growing noise; no leakage; nested policies and FVA;
  every backtest setting the settings page allows (folds 1..8, horizon 7..28 days); speed (260 series < 5 s).
* `test_api_models.py`: one row per series per run; `/models/metrics` additive keys and spike_eval
  pass-through; `/models/backtest` shape (4 ordered non-overlapping folds, P10 <= P50 <= P90); `/models/eval`
  filters and limit; pharmacist scope (403 / own rows only) and 401; behaviour before the first run.
* `test_backtest_edge_cases.py` (independent review, 16 tests): histories of length 0, 1, 5, 27, 41, 42, 43 and 60 days and
  degenerate series (all zero, constant, values around 1e7, demand only inside the last fold, a single spike) give
  finite, ordered, non-negative bands and strict JSON (no NaN) in the stored rows and the summary; the nested
  evaluation does not see later folds; pinball is minimised by the true quantile; CRPS identity; the
  split-conformal offset covers a fresh score (Monte Carlo); DM antisymmetry; a **walk-forward holdout** of the
  full production pipeline on negative-binomial weekly data keeps P10/P90 within 0.04 of nominal; **selection
  stability** on stationary intermittent demand (refit 14 days later changes < 15 % of the selections; the pre-fix
  rule changed 25 %); TSB still wins under obsolescence (demand stops).
* `test_models_api_scope.py`: a pharmacist's `/models/metrics` aggregates (mean pinball, FVA n, coverage by lead)
  equal the values recomputed from that facility's own rows only; a medicine filter stays pinned to the facility.
* `forecast_risk_expiry/test_api.py::test_models_metrics_shape`: exact key-set assertions relaxed to superset checks
  because keys were added additively (the old assertions became obsolete).

## 8. Limitations (honest)
* **Per-series selection does not beat the class rule on this simulated data.** Nested, the production policy is
  0.03 % better than the previous rule (0.2931 vs 0.2932, a tie) and unconstrained selection is 4.5 % worse
  (selection noise with 56 days per series). The simulator draws smooth demand from a weekly-seasonal negative binomial, so ETS is close to the
  true model. The scoreboard is still useful to show why a model was chosen; the 5 % margin keeps the class
  default unless another model is clearly better.
* **P10 coverage cannot reach 0.10 for intermittent series**: with P(y = 0) > 10 % any non-negative P10 covers
  all zero days (intermittent P10 coverage 0.555). Mid coverage (0.33) is the fairer number; quantiles of count
  data are discrete.
* **P50 is the point forecast, not the median** (coverage 0.59 overall, 0.63 for intermittent series): kept
  because downstream engines sum P50 over days; pinball(0.5) penalises it on intermittent series.
* **Calibration is marginal per class and model**, not conditional per series: individual series can stay
  mis-covered (e.g. A x X P90 coverage 0.875 on its 56 days). Conformal guarantees assume exchangeable scores; demand with trends or
  outbreaks breaks that.
* **Small classes calibrate badly**: ERRATIC has 3 series (P90 0.845 -> 0.827 after the offsets, i.e. worse) and
  LUMPY 2; per-class offsets need many series. Weekday heteroscedasticity is only partly handled (sqrt scaling):
  low-demand weekdays are still over-covered (P90 0.95 on lead days 5 and 12).
* The CRPS is an approximation from 3 quantiles (about +10 % for a Gaussian); use it to compare models on the same
  data, not as an absolute number.
* Bands beyond day 14 use sqrt-horizon widening that the 14-day backtest does not validate.
* The fold metrics of the selected model are optimistic (selection used the folds); the nested numbers and the
  walk-forward holdout (section 6) are the honest estimates. The same applies to the DM test of the selected model
  against naive, and the DM test itself is oversized with 56 days (11.3 % false positives at nominal 5 % in the
  Monte Carlo above; the review measured 10.7-11.6 % with fold-block dependence, i.e. 4 blocks of 14 days sharing a
  common component, so "significant" means roughly a 10 % test).
* **Design choices were tuned on the same seed folds** (SELECT_MARGIN, MIN_ERR_ORIGINS, sqrt band scaling were
  picked after looking at these 56 days). The walk-forward check reuses the same days, so it does not remove this
  researcher-degrees-of-freedom bias; a fresh simulation seed would.
* **Selection still changes for 8-12.5 % of series per 14-day refit** (mostly ETS / SES / MA on smooth series);
  there is no hysteresis on the previous run's choice.
* **Imputed actuals are scored**: when a facility stops reporting, `load_history` fills its trailing gap with the
  recent mean (pre-existing behaviour), and those filled days enter the last folds as if they were actuals. The
  demo seed has no trailing gap (checked), but a stale-facility scenario would bias that facility's scores
  towards flat models.

## 9. Reproduce
```powershell
cd backend
.venv\Scripts\python.exe -m app.db.seed_demo --out $env:TEMP\seed.db       # pipeline runs at the end
.venv\Scripts\python.exe -m pytest app/tests/forecast_evaluation -q -p no:cacheprovider -o addopts=""
```
Network numbers: `engine_runs.steps[name="forecast"].summary.eval` of the latest run, or `GET /api/v1/models/metrics`.
Per series: `GET /api/v1/models/backtest/{facility_id}/{medicine_id}`. To compare raw-error bands set
`app.engines.forecast.BAND_SCALING = "none"`; to compare margins set `SELECT_MARGIN`.

## 10. For the integrator
* No changes to `models.py`, `pipeline.py`, `params.py` or any other shared file. `forecast_eval` is already pruned.
* Suggested DECISIONS entry: "D-forecast: model selection per series by calibrated mean pinball loss over 4 x 14-day
  rolling-origin folds, among class-allowed candidates, with a 5 % margin over the fixed class default (ETS;
  Croston-SBA for intermittent/lumpy); bands = empirical sqrt-standardised h-step error quantiles (last 90 days) +
  per-class split-conformal offsets; P50 stays the point forecast. Nested evaluation shows no material gain over
  the class rule on the simulation (0.2931 vs 0.2932 scaled pinball), kept for transparency; walk-forward P90
  coverage 0.900 out of sample."
* Frontend ideas: calibration chart (nominal vs observed before/after per quantile and class), FVA histogram,
  model-selection bar, nested policy comparison, per-series backtest chart (4 folds: actual vs P10-P90 band vs
  naive) and the candidate scoreboard on the forecast page.
