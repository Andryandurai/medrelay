# Depth package "forecast": probabilistic forecast rigour

Branch `depth/forecast`. Owner files: `backend/app/engines/forecast.py`, `backend/app/engines/evaluation.py` (new),
`backend/app/api/v1/models.py`, `backend/app/tests/depth_forecast/**` (new), this document.
All data is SIMULATED. Every number below was computed by the code in this branch on the demo seed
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

### 2.4 Base quantile bands (empirical h-step error quantiles)
For model m and origin o, pool the errors `e = y - yhat` of the forecasts made at dense origins o' with
`o' + h <= o` and `o' >= o - 90` (the "last 90 days" of plan 6.1; up to 11 windows = 154 errors per series):

    P10_base = yhat + Q_0.10(e),   P90_base = yhat + Q_0.90(e)

(empirical prediction intervals, Williams & Goodman 1971; Lee & Scholtes 2014). With no earlier window
(very short histories) the seasonal differences y_t - y_{t-7} of the last 90 days are used as a proxy.

### 2.5 Conformal-style calibration (per demand class and model)
Score of an earlier forecast: `s = (y - q_base) / scale`, where `scale` is the series' in-sample
seasonal-naive MAE (the MASE denominator), so series of different size can be pooled. For each demand class c,
model m and level tau in {0.1, 0.9}, pool the scores of all series of class c from origins whose band was itself
estimated from >= 6 earlier windows (`MIN_ERR_ORIGINS`; earlier origins have too few errors and are
systematically too narrow) and take the one-sided split-conformal quantile

    delta_{c,m,tau} = s_(k),   k = ceil((n+1) tau) for tau >= 0.5,  floor((n+1) tau) for tau < 0.5

(the floor/ceil choice is conservative for the central 80 % interval; groups with < 30 scores get delta = 0).
Calibrated band: `P_tau = clamp(yhat + Q_tau(e) + delta_{c,m,tau} * scale)` with `0 <= P10 <= P50 <= P90`.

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
* **Margin**: the best pooled candidate replaces the class default (ETS for smooth/erratic; the better of
  Croston-SBA/TSB for intermittent/lumpy) only if its loss is >= 5 % lower (`SELECT_MARGIN`), because 56 days
  per series make small differences noise (measured below).
* All-zero series keep the "Zero demand" forecast and are excluded from the aggregates.
* **Nested evaluation (honest)**: the reported fold metrics of the selected model are optimistic because the
  folds were used to choose it. So for k = 2..4 each policy chooses a model on folds < k (with the demand class
  computed on data before fold k) and is scored on fold k (scaled pinball). Policies: `class_gated` (production),
  `class_gated_no_margin`, `unconstrained` (best of all six), `class_rule_v1` (the previous engine: ETS for
  smooth/erratic, Croston/TSB by MAE), `seasonal_naive`.

### 2.8 Production forecast (60 days)
`P50 = yhat` of the selected model at origin T; `P10/P90 = clamp(P50 + (Q_tau(e) + delta * scale) * w_k)` with
`w_k = max(1, sqrt((k+1)/h))`: the bands are validated for the 14-day backtest horizon and widened with
sqrt(horizon) beyond it (an assumption, not validated beyond day 14).

## 3. Parameters
| name | value | where |
|---|---|---|
| FIT_DAYS | 180 | history window used for fitting |
| backtest_folds / backtest_horizon_days | 4 / 14 | `EngineParams` (settings page) |
| EVAL_STEP | 7 days | dense origin spacing |
| ERR_WINDOW | 90 days | error pool for the bands (plan 6.1) |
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
  "mean_pinball": 0.3856, "mean_pinball_before": 0.3867, "mean_scaled_pinball": 0.2881, "mean_crps": 0.9636,
  "fva": {"median": 21.3, "share_positive": 0.9234, "n": 248, "share_significant": 0.4839,
          "share_naive_significant": 0.0121},
  "model_selection": {"Holt-Winters weekly": 68, "Moving average 28d": 8, "Simple exp. smoothing": 11,
                      "Croston-SBA": 92, "TSB": 69},
  "selection_eval": {"nested_scaled_pinball": {"class_gated": 0.2945, "class_gated_no_margin": 0.2951,
                     "unconstrained": 0.3091, "class_rule_v1": 0.2939, "seasonal_naive": 0.3717},
                     "share_unconstrained_best_differs": 0.5565, "n_series": 248},
  "calibration": {
    "overall": [
      {"q": 0.1, "nominal": 0.1, "adjusted": true, "observed_before": 0.4064, "observed_after": 0.4069,
       "mid_before": 0.2745, "mid_after": 0.2566},
      {"q": 0.5, "nominal": 0.5, "adjusted": false, "observed_before": 0.5901, "observed_after": 0.5901, "...": "..."},
      {"q": 0.9, "nominal": 0.9, "adjusted": true, "observed_before": 0.8855, "observed_after": 0.9058,
       "mid_before": 0.8855, "mid_after": 0.9058}],
    "by_class": {"SMOOTH": ["...same shape..."], "INTERMITTENT": ["..."], "ERRATIC": ["..."], "LUMPY": ["..."]}},
  "spike_eval": {"precision": 0.6667, "recall": 0.6, "n_events": 5, "n_signals": 6, "spikes": 134, "outbreaks": 2,
                 "eval_days": 60, "eval_start": "2026-10-10", "outbreak_eval_start": "2026-01-07"}
}
```
Aggregates are recomputed per request over the series the user may see (pharmacist: own facility).
`observed_*` = share of actuals <= Pq; `mid_*` = randomised-PIT coverage (ties count half).

### GET /api/v1/models/backtest/{facility_id}/{medicine_id}
403 for a pharmacist asking for another facility; 404 for unknown ids or no row in the latest run.
Real response for Facility A x Medicine X (arrays shortened):
```json
{
  "facility": {"id": 2, "label": "A"}, "medicine": {"id": 3, "label": "X"}, "run_id": "R20261209-e9ced1",
  "demand_class": "SMOOTH", "selected_model": "ses", "selected_model_name": "Simple exp. smoothing",
  "metrics": {"pinball_p10": 0.0924, "pinball_p50": 0.2216, "pinball_p90": 0.1247, "pinball_mean": 0.1462,
              "scaled_pinball": 0.2852, "crps": 0.3651, "coverage_p10": 0.2857, "coverage_p50": 0.7679,
              "coverage_p90": 0.9643, "mase": 0.8644, "wape": 0.3705, "fva_pct": 22.98, "naive_pinball": 0.1899},
  "before_calibration": {"pinball_p10": 0.0941, "pinball_p90": 0.1206, "pinball_mean": 0.1454, "crps": 0.3653,
                         "coverage_p10": 0.2857, "coverage_p90": 0.875},
  "mid_coverage": {"p10": 0.2857, "p50": 0.7679, "p90": 0.9643},
  "best_unconstrained": "tsb",
  "dm_vs_naive": {"stat": 1.145, "p_value": 0.1285},
  "nested_scaled_pinball": {"class_gated": 0.273, "unconstrained": 0.2668, "class_rule_v1": 0.2837, "...": "..."},
  "band_offsets": {"base_p10": -0.268, "base_p90": 0.827, "conformal_p10": -0.018, "conformal_p90": 0.094},
  "candidates": [
    {"model": "ets", "name": "Holt-Winters weekly", "eligible": true, "selected": false, "rank": 5,
     "pinball_mean": 0.154, "crps": 0.3899, "mase": 0.9265, "coverage_p10": 0.125, "coverage_p90": 0.9286},
    {"model": "ses", "name": "Simple exp. smoothing", "eligible": true, "selected": true, "rank": 3,
     "pinball_mean": 0.1462, "crps": 0.3651, "mase": 0.8644, "coverage_p10": 0.2857, "coverage_p90": 0.9643},
    {"model": "tsb", "name": "TSB", "eligible": false, "selected": false, "rank": 1, "pinball_mean": 0.1422, "...": "..."}
  ],
  "folds": [{"origin": "2026-10-14", "dates": ["2026-10-14", "2026-10-15", "..."], "actual": [2.0, 1.0, "..."],
             "p10": [0.939, 0.939, "..."], "p50": [1.179, 1.179, "..."], "p90": [2.155, 2.155, "..."],
             "naive": [1.0, 0.0, "..."]}],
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

| measure | value |
|---|---|
| selected models | ETS 68, Croston-SBA 92, TSB 69, SES 11, MA-28 8 (seasonal naive 0) |
| mean pinball loss (units/day), calibrated / before | 0.3856 / 0.3867 |
| mean scaled pinball | 0.2881 |
| mean CRPS (approx.) | 0.9636 |
| FVA vs seasonal naive (pinball) | median **+21.3 %**, positive for **92.3 %** of series |
| FVA significant (one-sided DM, p < 0.05) | **48.4 %** of series better than naive; 1.2 % significantly worse |
| median MASE / share beating naive (MAE) | 0.884 / 87.1 % (before this package: 0.8878 / 87.1 %) |

Calibration (share of actuals <= Pq on the backtest folds; "after" is out of sample by cross-fitting):

| class (series) | P10 before -> after | P50 | P90 before -> after |
|---|---|---|---|
| all | 0.406 -> 0.407 (mid 0.275 -> 0.257) | 0.590 | **0.886 -> 0.906** |
| SMOOTH (84) | 0.135 -> 0.137 (mid 0.125 -> 0.126) | 0.514 | **0.876 -> 0.898** |
| INTERMITTENT (159) | 0.556 -> 0.556 (mid 0.357 -> 0.329) | 0.632 | 0.892 -> 0.912 |
| ERRATIC (3) | 0.191 -> 0.191 | 0.548 | 0.827 -> 0.821 |
| LUMPY (2) | 0.259 -> 0.259 | 0.545 | 0.857 -> 0.857 |

Selection policies, nested (fold k scored with the model chosen on folds < k; mean scaled pinball, lower is better):

| policy | scaled pinball |
|---|---|
| class_rule_v1 (previous engine's rule) | **0.2939** |
| class_gated, 5 % margin (production) | 0.2945 (+0.2 %) |
| class_gated, no margin | 0.2951 (+0.4 %) |
| unconstrained (best of six) | 0.3091 (+5.2 %) |
| seasonal naive | 0.3717 (+26.5 %) |

Margin sweep (same data): 0 % -> 0.2951, 2 % -> 0.2951, 5 % -> 0.2945, 10 % -> 0.2945, 20 % -> 0.2942.

Synthetic checks (tests): i.i.d. N(50, 8^2), 60 series: P10/P50/P90 coverage after calibration 0.094 / 0.515 / 0.899.
Noise that grows over time (sd 2 -> 14), 80 series: the empirical bands alone under-cover (P10 0.174, P90 0.822);
after the conformal offsets 0.105 / 0.892.

Speed (same process, same data, alternating runs): `fit_and_forecast` on the seed's 248 series takes 0.17-0.27 s
(previous engine 0.02-0.07 s; profile: 38 % empirical quantiles over the 22 origins, 20 % conformal offsets, 13 %
scoring); building the 248 `forecast_eval` rows 0.06 s. Whole seed: 6.75 s vs 5.95 s for the base commit when the
laptop was quiet; later, with five other agents running test suites on the same machine, base 15.1 / 20.0 s and
this branch 16.5 / 18.5 / 13.3 s, i.e. machine load dominates and the package adds about 0.3 s of CPU. No scipy
import in the forecast step (the DM p-value uses a pure-numpy t approximation).
Scenario 0 unchanged: A x X and B x Y CRITICAL (p7 0.869 / 0.937); proposals B->A X 16, A->B Y 37, C->B Z 19
(network-wide: 8 CRITICAL as before; 34 proposals instead of 35 because forecasts of some non-Scenario-0 series
changed with the selected model).

## 7. Tests (`backend/app/tests/depth_forecast`, 29 tests)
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
* `engines1/test_api.py::test_models_metrics_shape`: exact key-set assertions relaxed to superset checks
  because keys were added additively (the old assertions became obsolete).

## 8. Limitations (honest)
* **Per-series selection does not beat the class rule on this simulated data.** Nested, the production policy is
  0.2 % worse than the previous rule and unconstrained selection is 5.2 % worse (selection noise with 56 days per
  series). The simulator draws smooth demand from a weekly-seasonal negative binomial, so ETS is close to the
  true model. The scoreboard is still useful to show why a model was chosen; the 5 % margin keeps the class
  default unless another model is clearly better.
* **P10 coverage cannot reach 0.10 for intermittent series**: with P(y = 0) > 10 % any non-negative P10 covers
  all zero days (intermittent P10 coverage 0.556). Mid coverage (0.33) is the fairer number; quantiles of count
  data are discrete.
* **P50 is the point forecast, not the median** (coverage 0.59 overall, 0.63 for intermittent series): kept
  because downstream engines sum P50 over days; pinball(0.5) penalises it on intermittent series.
* **Calibration is marginal per class and model**, not conditional per series: individual series can stay
  mis-covered (e.g. A x X P10 coverage 0.29). Conformal guarantees assume exchangeable scores; demand with trends or
  outbreaks breaks that.
* The CRPS is an approximation from 3 quantiles (about +10 % for a Gaussian); use it to compare models on the same
  data, not as an absolute number.
* Bands beyond day 14 use sqrt-horizon widening that the 14-day backtest does not validate.
* The fold metrics of the selected model are optimistic (selection used the folds); the nested numbers are the
  honest estimate. The same applies to the DM test of the selected model against naive, and the DM test itself is
  oversized with 56 days (11.3 % false positives at nominal 5 % in the Monte Carlo above).

## 9. For the integrator
* No changes to `models.py`, `pipeline.py`, `params.py` or other packages' files. `forecast_eval` is already pruned.
* Suggested DECISIONS entry: "D-forecast: model selection per series by calibrated mean pinball loss over 4 x 14-day
  rolling-origin folds, among class-allowed candidates, with a 5 % margin over the class default; bands = empirical
  h-step error quantiles (last 90 days) + per-class split-conformal offsets; P50 stays the point forecast. Nested
  evaluation shows no gain over the class rule on the simulation (0.2945 vs 0.2939 scaled pinball), kept for
  transparency."
* Frontend ideas: calibration chart (nominal vs observed before/after per quantile and class), FVA histogram,
  model-selection bar, nested policy comparison, per-series backtest chart (4 folds: actual vs P10-P90 band vs
  naive) and the candidate scoreboard on the forecast page.
