# Depth package "signals": outbreak-detection science and data quality

Branch `depth/signals`. Code: `backend/app/engines/scan.py` (new), `backend/app/engines/spikes.py`,
`backend/app/engines/validate.py`, `backend/app/api/v1/signals.py` (new), `backend/app/api/v1/quality.py`
(new). Tests: `backend/app/tests/depth_signals/` (15 tests). All data is SIMULATED; nothing here is
clinical advice. Every number below was measured on the deterministic demo seed
(`python -m app.db.seed_demo`, SIM_SEED default, sim date 9 Dec 2026) or on synthetic worlds in the tests.

## 1. What changed, in one paragraph

Before: one hand-written rule (D20) detected outbreaks: >= 3 facilities within 15 km of their centroid
spiking on the same group within 5 days. Measured on the seed: precision 0.67, recall 0.60 (3 of 5
simulated outbreaks), median detection lag 6 days. Two outbreaks were missed because their three
facilities are 22-30 km apart. Now: three statistical detectors share one prospective baseline. They are
a Kulldorff-style space-time scan statistic with a calibrated Monte Carlo null, a CUSUM and an EWMA. All
four methods (the three detectors plus the old rule) are scored against `outbreak_events` over the whole
year. The pipeline stores the signals of the method with the best F1 and keeps the full comparison. On
the seed the scan is selected: **precision 1.00, recall 1.00 (5/5), F1 1.00, median lag 4 days, 0 false
alarms in 302 evaluated days**. These numbers are in-sample: there is one seed with 5 events (section 6).
The validate step now writes `data_quality_issues` rows from 8 detectors and gives each facility a data
trust score.

## 2. Method

All outbreak detectors work on facility x therapeutic-group daily demand `x[f,t]`, summed over the
group's medicines, for the outbreak-prone groups fever and diarrhoea. Warehouses are excluded.

### 2.1 Prospective baseline (shared by every detector)

The baseline for day t uses only data before `t - G`, where G = 7 is a guard band, so a 7-day window under
test never contaminates its own expectation.

| Quantity | Formula |
|---|---|
| weekday factor | `w_d(t)` = mean of x on weekday d over `[0, t-G)` / mean of the 7 weekday means (expanding window, floor 0.05) |
| level | `L(t) = (1/28) * sum_{u in [t-G-28, t-G)} x_u / w_{dow u}(t)` |
| previous level | `L_prev(t)`: the same over the 28 days before that window |
| pooled seasonal trend | `g(t) = median over the group's facilities of ln((L+0.5)/(L_prev+0.5))`; `trend = exp(clip(g * 21.5/28, ln 0.7, ln 1.5))`. The median pools the shared seasonal rise but ignores a local outbreak at 3 of 12 facilities. 21.5 days = distance from the level window's centre to t. |
| expected count | `B(t) = L(t) * w_{dow t}(t) * trend(t)` |
| overdispersion | `phi(t) = median over [t-G-84, t-G) of (x_u - B_u)^2 / B_u`, divided by 0.4549 (the median of chi2 with 1 d.o.f.), clipped to [1, 100]. These are our own one-step Pearson residuals, so phi includes the baseline's estimation error. The median keeps past outbreaks from inflating it. |
| warm-up | 63 days (`G + 56`): no detector runs before that. |

Measured on the seed (non-outbreak cells): standardised residuals `z = (x - B)/sqrt(phi*B)` have mean
0.005 and sd 1.006. The tails are heavier than normal: P(z > 3) is 1.0 % against 0.13 % for a normal
distribution. The detectors therefore need simulation-calibrated thresholds rather than Gaussian ones.
Without the trend term, fever residuals averaged +0.35 sd in October and +0.33 sd in November (the
monsoon rise), and that bias produced most false alarms.

### 2.2 Space-time scan statistic (selected on the seed)

This is the prospective space-time scan (Kulldorff 2001) with expected counts. In other words it is the
expectation-based Poisson scan of Neill et al. (2005), with a quasi-Poisson correction for
overdispersion.

- **Zones:** a circle centred on each non-warehouse facility, grown one nearest neighbour at a time
  while the radius stays <= 15 km. Single facilities are included and duplicate sets are removed.
- **Windows:** the last w days ending on the evaluated day t, w = 2..7.
- **Score:** `C = sum x/phi`, `E = sum B/phi` over the zone's cells (quasi-Poisson scaling).
  `LLR = C ln(C/E) - (C - E)` if `C > E`, else 0. `lambda(t)` is the maximum over zones and windows. The
  arg-max is the most likely cluster (MLC).
- **Null distribution:** R = 199 replicate histories `y ~ NegBin(mean B, variance phi*B)`, drawn as
  gamma-Poisson. The baseline is **re-estimated from each replicate with the same estimator**, so the
  null includes the baseline's own estimation error, which is correlated from day to day. Each replicate
  is scanned exactly like the data.
- **p-values:**
  - `p_mc = (1 + #{lambda_r >= lambda})/(R+1)`. Resolution is 1/200.
  - `p_gumbel`: a Gumbel law fitted by moments to the null maxima, as SaTScan does. It is reported
    but **not used**, because it was anti-conservative on null data (section 5).
  - `p_pooled`: pools the null maxima of the days within +-15 days (31 x 199 draws), for a resolution of
    about 1/6000 with no parametric tail assumption. **This is the p-value the scan alarms on.**
- **Alarm:** `p_pooled < 1/365` and the cluster's relative risk `O/E >= 1.5` (like SaTScan's
  minimum-relative-risk restriction). 1/365 means about one false alarm per group-year when the null
  holds, chosen a priori.
- **Signals:** alarm days of a group are merged while facilities overlap and the gap is <= 7 days. The
  signal date is the first alarm day. Details record the onset cluster (facilities, window, O, E, RR,
  LLR, p-values) and the peak cluster.
- **Syndrome attribution:** a group-g signal is dropped when the other outbreak group is at least as
  elevated (O/E over the same 7-day window and facilities) and its RR is >= 1.5. Example: ORS sits in the
  diarrhoea group but rises inside fever outbreaks. A kept signal lists any co-elevated groups.

### 2.3 CUSUM and EWMA (per facility x group)

Both run on `z = (x - B)/sqrt(phi*B)`:

- **CUSUM:** `S_t = max(0, S_{t-1} + z_t - k)` with k = 0.5. It alarms when `S_t > h` and resets.
- **EWMA:** `E_t = max(0, (1-lambda) E_{t-1} + lambda z_t)` with lambda = 0.2. It alarms when
  `E_t > h` and resets.

**Thresholds are tuned to a target false-alarm rate:** 0.5 false alarms per 30 days for the whole
network (24 series). With Gaussian residuals that means ARL0 = 30 x 24 / 0.5 = 1440 days per series.

- Gaussian references: Siegmund's approximation `ARL0 = (e^{2k h'} - 2k h' - 1)/(2k^2)` with
  `h' = h + 1.166` gives h = 5.42 for the CUSUM. The Brook-Evans Markov chain (an atom at 0 plus 80
  cells) gives h = 1.07 for the EWMA.
- Because the residuals are skewed and the baseline is estimated, the Gaussian h values alarm far too
  often. h is therefore **calibrated by parametric bootstrap**: simulate 6 null histories (with baseline
  re-estimation), run the detector over a grid of h, and keep the smallest h whose network false-alarm
  rate is at most the target.
- Measured on the seed: CUSUM h = 18.44 and EWMA h = 2.15. Both alarm-days and episodes are counted.

### 2.4 Per-series SPIKE detection (facility x medicine)

The D20 rule still produces the SPIKE rows, so alerts and briefings are unchanged: 134 spikes in the last
60 days. A per-series CUSUM (h from Siegmund for ARL0 = 730 days per series) runs on the same kind of
baseline, pooled by medicine. Every SPIKE row now records `details.detectors`: `["RULE"]`, or
`["RULE","CUSUM"]` when a CUSUM alarm falls within 2 days of the episode. On the seed, 39 of 134 rule
spikes are corroborated by the CUSUM, and there are 123 CUSUM alarm episodes. The CUSUM-only episodes
are counted in the summary but not stored as rows, so the alert volume stays the same.

### 2.5 Evaluation

A signal matches an event when:

- the group is the same,
- they share at least one facility,
- the signal's first-alarm date falls in `[event start, event end + 5 days]`.

| Metric | Definition |
|---|---|
| precision | matched signals / signals |
| recall | detected events / events |
| F1 | harmonic mean of precision and recall |
| detection lag | median over detected events of (first matching signal date - event start) |
| false alarms per 30 days | unmatched signals x 30 / evaluated days |

All methods use the same evaluation period: from the end of warm-up (10 Feb 2026) to the last history
day (8 Dec 2026), 302 days. Selection: best F1, then precision, then shorter lag, then the fixed order
scan > cusum > ewma > rule. On histories shorter than the warm-up, the rule and its old evaluation are
used.

### 2.6 Data quality (validate step)

| kind | rule | severity |
|---|---|---|
| NEGATIVE_BALANCE | running stock of a facility x medicine (ledger in date, id order) < 0 | HIGH |
| ISSUE_EXCEEDS_STOCK | ISSUE larger than the batch balance just before it | HIGH |
| BALANCE_MISMATCH | sum of a batch's ledger rows != `batches.qty_on_hand` | HIGH |
| EXPIRY_BEFORE_RECEIPT | `expiry_date <= received_on` | HIGH |
| LARGE_ADJUSTMENT | modified z `0.6745 (x - med)/MAD` of `log(1 + abs(qty) / mean daily demand)` over all ADJUSTMENT rows > 3.5 (MEDIUM), > 7 (HIGH) | MEDIUM / HIGH |
| CONSUMPTION_OUTLIER | last 90 days, per series, `z = (x - median) / max(1.4826 MAD, sqrt(max(median, 1)))` > 8 (LOW), > 15 (MEDIUM); negative quantities | LOW / MEDIUM / HIGH |
| STALE_FACILITY | no data for more than `stale_after_days` (MEDIUM); more than twice that, or never (HIGH) | MEDIUM / HIGH |
| FUTURE_DATED | rows dated after the simulated today (one issue per table) | MEDIUM |

The detectors are vectorised with numpy. pandas was tried first and dropped, because importing it alone
cost about 1 s. Rows are capped at 200 per kind; summary counts are exact.

**Data trust score** (per facility, 0-100):
`100 - sum over issue kinds of min(30, sum of severity weights)`, with weights HIGH 15, MEDIUM 5, LOW 1,
floored at 0. Capping each kind means one noisy detector cannot zero a facility on its own.

## 3. Parameters

| name | value | where |
|---|---|---|
| guard band G / level window / dispersion window | 7 / 28 / 84 days | `scan.GUARD_DAYS`, `LEVEL_DAYS`, `DISP_DAYS` |
| warm-up | 63 days | `scan.WARMUP_DAYS` |
| scan radius / windows | 15 km / 2..7 days | `scan.RADIUS_KM`, `scan.WINDOWS` |
| replications / pooling | 199 / +-15 days | `scan.N_REPLICATIONS`, `scan.POOL_DAYS` |
| alarm threshold | p_pooled < 1/365, RR >= 1.5 | `scan.RECURRENCE_DAYS`, `scan.MIN_RR` |
| merge gap / attribution window | 7 / 7 days | `scan.MERGE_GAP_DAYS`, `scan.WINDOWS[-1]` |
| CUSUM k / EWMA lambda | 0.5 / 0.2 | `scan.CUSUM_K`, `scan.EWMA_LAMBDA` |
| network false-alarm budget (CUSUM, EWMA) | 0.5 per 30 days | `scan.TARGET_FA_PER_30D` |
| SPIKE CUSUM ARL0 | 730 days per series | `spikes.SPIKE_ARL0` |
| match grace | 5 days | `scan.MATCH_GRACE_DAYS` |

Randomness: `rng_for("scan", group, sim_date)`, `rng_for("cusum-h", sim_date)` and
`rng_for("ewma-h", sim_date)`, so the same seed and sim date give identical results.

## 4. API (all need a bearer token; pharmacists see only their own facility)

### GET /api/v1/signals?kind=&since=&limit=

Returns the signals of the latest run, newest first.

- `kind` is SPIKE or OUTBREAK (422 otherwise).
- `since` is an ISO date.
- `limit` is 1-2000 (default 200).
- A pharmacist sees a signal only when its facility, or one of its `details.facility_ids`, is their own.

```json
[{"id": 812, "run_id": "R20261209-3f2a1c", "kind": "OUTBREAK", "date": "2026-11-08",
  "therapeutic_group": "diarrhoea", "score": 32.055, "method": "SCAN",
  "facility": {"id": 7, "code": "PHC-02", "name": "Mynah Grove Primary Health Centre", "label": null},
  "medicine": null,
  "facilities": [{"id": 7, "code": "PHC-02", "name": "Mynah Grove Primary Health Centre", "label": null}],
  "details": {"method": "SCAN", "facility_ids": [7], "n_facilities": 1, "window_start": "2026-11-03",
              "window_end": "2026-11-08", "radius_km": 0.0, "observed": 63.0, "expected": 20.7,
              "relative_risk": 3.04, "llr": 27.1, "p_value": 0.00097, "p_value_mc": 0.005,
              "n_replications": 199, "p_alarm": 0.00274, "alarm_days": 5, "last_alarm": "2026-11-13",
              "peak": {"...": "..."}, "co_elevated_groups": []}}]
```

Values are illustrative of the shape. SPIKE rows carry `medicine` and
`details = {days, last_date, max_z, detectors}`.

### GET /api/v1/signals/eval

Returns the detector comparison of the latest run. The metrics are network-wide on simulated ground
truth, so every role can see them.

```json
{"run_id": "R20261209-...", "selected": "scan", "n_events": 5,
 "eval_start": "2026-02-10", "eval_end": "2026-12-08",
 "methods": [{"method": "scan", "precision": 1.0, "recall": 1.0, "f1": 1.0, "detection_lag_days": 4.0,
              "false_alarms_per_30d": 0.0, "false_alarms": 0, "n_signals": 6, "n_events": 5}, "..."],
 "events": {"scan": [{"event_id": 1, "group": "fever", "start": "2026-03-19", "detected": true, "lag_days": 1}, "..."]},
 "parameters": {"scan": {"replications": 199, "p_alarm": 0.00274, "...": "..."},
                "series_detectors": {"cusum_h": 18.441, "cusum_h_gaussian": 5.424, "ewma_h": 2.1452, "...": "..."},
                "spike_detectors": {"rule": 134, "cusum_confirmed": 39, "cusum_episodes": 123, "cusum_arl0_days": 730.0}}}
```

### GET /api/v1/quality/issues?severity=&facility_id=&kind=&limit=

Returns the data-quality issues of the latest run, sorted HIGH, MEDIUM, LOW.

- `severity` accepts a comma list (422 for an unknown value).
- Pharmacists are pinned to their own facility (403 for an explicit other `facility_id`).

```json
[{"id": 1, "run_id": "R2026...", "kind": "LARGE_ADJUSTMENT", "severity": "MEDIUM", "date": "2026-11-24",
  "facility": {"id": 3, "code": "CHC-01", "...": "..."}, "medicine": {"id": 5, "...": "..."},
  "details": {"qty": 120, "days_of_demand": 41.3, "robust_z": 4.12, "ledger_id": 50112}}]
```

### GET /api/v1/quality/summary

Returns counts and trust scores, lowest score first. A pharmacist gets only their own facility.

```json
{"run_id": "R2026...", "total": 1, "by_kind": {"LARGE_ADJUSTMENT": 1}, "by_severity": {"MEDIUM": 1},
 "facilities": [{"facility": {"id": 3, "...": "..."}, "trust_score": 95.0, "issues": 1,
                 "by_severity": {"HIGH": 0, "MEDIUM": 1, "LOW": 0}}, "..."],
 "trust_formula": "100 - sum over issue kinds of min(30, sum of severity weights HIGH 15 / MEDIUM 5 / LOW 1); floored at 0"}
```

### Step summaries (engine run)

- The `spikes` step summary keeps `precision, recall, n_events, n_signals` (now for the selected method,
  read by `/models/metrics` as `spike_eval`). It adds `f1, detection_lag_days, false_alarms_per_30d,
  method, methods` (the comparison table), `method_events, spike_detectors, scan, series_detectors`.
- The `validate` summary keeps its old keys and adds `dq_issues, dq_by_kind, dq_by_severity,
  dq_rows_stored, min_trust_score`.

## 5. Measured results

### 5.1 Outbreak detection on the seed

Evaluated over 302 days (10 Feb - 8 Dec 2026) against 5 simulated outbreaks (+150 % for 10 days at a PHC
and its 2 nearest PHCs).

| method | precision | recall | F1 | median lag (days) | false alarms / 30 d | signals |
|---|---|---|---|---|---|---|
| **scan (selected)** | **1.00** | **1.00** | **1.00** | **4** | **0.00** | 6 |
| ewma | 0.92 | 1.00 | 0.96 | 3 | 0.10 | 12 |
| cusum | 0.90 | 1.00 | 0.95 | 4 | 0.10 | 10 |
| rule (old D20) | 0.67 | 0.60 | 0.63 | 6 | 0.20 | 6 |

Per-event lag in days (events 1-5):

| method | lags |
|---|---|
| scan | 1, 1, 4, 7, 4 |
| cusum | 2, 1, 8, 7, 4 |
| ewma | 1, 3, 5, 6, 2 |
| rule | missed, missed, 6, 6, 0 |

The rule misses events 1 and 2 because their facilities are 22-30 km apart: the 15 km centroid rule
cannot fit them. The scan finds them through smaller circles inside the cluster.

**Target from the brief (recall > 0.6 at precision >= 0.8): reached by scan, CUSUM and EWMA.**

How it was measured: `run_pipeline` on the seed database. The summary's `methods` table is the source.
`test_seeded.py::test_detector_comparison_on_seed` re-checks it.

### 5.2 Scan threshold sweep on the seed (same run, only `p_alarm` changed)

| p_alarm | precision | recall | F1 | lag | false alarms / 30 d |
|---|---|---|---|---|---|
| **1/365 (used)** | 1.00 | 1.00 | 1.00 | 4 | 0 |
| 1/730 | 1.00 | 1.00 | 1.00 | 5 | 0 |
| 1/1000 | 1.00 | 0.80 | 0.89 | 3.5 | 0 |
| 1/2000 | 1.00 | 0.80 | 0.89 | 4 | 0 |
| 1/5000 | 1.00 | 0.80 | 0.89 | 4 | 0 |

### 5.3 How the design got here

Every step was measured on the same seed and the same 5 events, so this is in-sample design. The design
was not tuned per event, but it is not held-out evidence either.

| version | scan precision / recall | notes |
|---|---|---|
| v1: no trend, NB null without baseline re-estimation, Gumbel p < 1/365 | 0.33 / 1.00 | 14 false alarms; CUSUM 0.25 / 1.00 with Gaussian h |
| + pooled seasonal trend, bootstrap-calibrated CUSUM / EWMA h | 0.50 / 1.00 | 9 false alarms; EWMA 0.54 / 1.00 |
| + baseline re-estimated inside the null, RR >= 1.5, syndrome attribution | 0.78 / 1.00 | 2 false alarms (ORS rising in a fever outbreak) |
| + pooled Monte Carlo p-value instead of Gumbel | 1.00 / 1.00 | lag 4 days |

### 5.3b Out-of-sample power study (synthetic worlds, thresholds fixed beforehand)

This answers the "in-sample" objection. Run with `python -m app.tests.depth_signals.power_study 20 199`
(134 s).

- **World:** 12 facilities on a 3 x 4 grid about 10 km apart, NB(k = 6) demand with a weekday
  pattern, 200 days.
- **Outbreak:** a facility and its 2 nearest neighbours for 10 days from day 170, with multiplier m.
- **Replicates:** 20 independent worlds per m.
- **Detectors:** run exactly as in the pipeline, with R = 199. No parameter was tuned on these worlds.

recall (median lag in days):

| multiplier | scan | CUSUM | EWMA |
|---|---|---|---|
| 1.5 | 0.30 (7.5) | 0.65 (6.0) | **0.75** (6.0) |
| 2.0 | 0.95 (**2.0**) | 0.95 (3.0) | 0.95 (3.0) |
| 2.5 (the simulator's outbreaks) | 1.00 (**1.0**) | 1.00 (2.5) | 1.00 (1.0) |
| 3.0 | 1.00 (**1.0**) | 1.00 (2.0) | 1.00 (1.0) |

False alarms per 30 days (one group, 12 facilities):

| multiplier | scan | CUSUM | EWMA |
|---|---|---|---|
| 1.0 (no outbreak) | 0.142 | 0.186 | 0.230 |
| 1.5 | 0.120 | 0.099 | 0.208 |
| 2.0 | 0.120 | 0.066 | 0.110 |
| 2.5 | 0.120 | 0.044 | 0.099 |
| 3.0 | 0.088 | 0.033 | 0.033 |

What this shows:

1. For outbreaks of at least +100 %, the scan detects as often as CUSUM and EWMA and at least as fast:
   1-2 days against 2.5-3 for CUSUM.
2. For small outbreaks (+50 %), the per-series EWMA and CUSUM are clearly more sensitive. Two reasons:
   - the scan's relative-risk floor `MIN_RR = 1.5` discards clusters whose observed RR is just under
     1.5, which is about half of them at m = 1.5;
   - its multiple-testing penalty over about 60 zones x 6 windows costs power.
3. The scan's null false-alarm rate is 0.142 per 30 days per group, against a design rate of 30/365 =
   0.082. That is about 1.7x nominal, consistent with section 5.4. CUSUM and EWMA stay well under their
   budget of 0.5 per 30 days for the network.

### 5.4 Null calibration of the scan

Three synthetic worlds: 9 facilities on a 5.5 km grid, NB(k = 8) counts with a weekday pattern, 200 days,
R = 99 replications.

| p-value | share of days < 0.05 (nominal 0.05) |
|---|---|
| p_mc | 0.095 / 0.146 / 0.117 (mean 0.12) |
| p_pooled | 0.080 / 0.073 / 0.080 (mean 0.078) |
| p_gumbel | 0.153 / 0.182 / 0.124 (mean 0.15) |

For p_pooled < 0.01 the share is 0.007 / 0.007 / 0.029 (mean 0.014). **So the scan is somewhat
anti-conservative: about 1.5x nominal at alpha = 0.05.** The likely reason is that our null re-estimates
the level and trend but not phi or the weekday factors. Gumbel is worse and is therefore only reported.

On a synthetic injected cluster (x2.5 at 3 adjacent facilities for 4 days), the most likely cluster
contains the injected facilities plus at most one innocent neighbour, with p_mc <= 0.01 and
p_pooled < 0.001.

### 5.5 CUSUM and EWMA checks (synthetic N(0,1) residuals)

- Siegmund's h for ARL0 = 300 gives a simulated mean run length within +-30 % of 300 (400 chains).
- The Brook-Evans EWMA h for ARL0 = 400 gives a chain ARL within 2 % of 400, and the simulated run
  length is within +-30 %.
- On a +1.5 sd step, the median CUSUM delay is at most `(h + 1.166)/(1.5 - k) + 2` days.

### 5.6 Data quality

- **Seed:** 1 issue in total. It is a LARGE_ADJUSTMENT (MEDIUM): a Scenario 0 stock count of about 40
  days of demand, robust z about 4. The minimum facility trust score is 95. All other detectors find
  nothing, because the simulator's ledger is consistent (sum of the ledger equals on-hand stock).
- **Injected test world:** each injected anomaly is caught (negative balance, oversized issue,
  outlier day of 400 against a median of 10, 3000-unit adjustment, expiry before receipt, facility stale
  for 10 days). The clean version of the same world yields 0 issues and trust 100.

### 5.7 Runtime

Measured while other agents were running test suites on the same machine, so absolute numbers are
inflated. The back-to-back comparison below used the same load, the same seed and `--out` to a
scratch folder:

| | main tree (before this package) | depth/signals |
|---|---|---|
| seed wall time | 17.6 s | 20.2 s |
| pipeline duration | 9.9 s | 13.7 s |
| validate step | 0.07 s | 0.57 s |
| spikes step | 0.06 s | 4.5 s |

At session start, on a quieter machine, the original seed took 6.9 s. Scaling the measured overhead
suggests about 9-10 s on such a machine, but that was not measured. See section 6.

## 6. Limitations (honest)

- **One seed, 5 events, in-sample.** The design iterations (section 5.3) were judged on this seed.
  Precision 1.0 and recall 1.0 come from small numbers: one false alarm would move precision to 0.86.
  The synthetic power study (5.3b) is the out-of-sample check. It confirms the result for outbreaks
  of at least +100 %, and shows the scan is **weaker than EWMA and CUSUM for +50 % outbreaks**
  (recall 0.30 against 0.75 and 0.65). A pipeline that must catch small outbreaks should not rely on
  the scan's selection alone. The F1 selection on a seed whose outbreaks are all +150 % favours the
  scan. Outbreak shapes other than a 10-day step (ramps, single facilities) were not tested.
- **The scan null is about 1.5x anti-conservative** at alpha 0.05 on synthetic NB worlds (5.4). phi and
  the weekday factors are not re-estimated inside the null.
- **The seasonal trend is estimated, not known.** The pooled 28-day trend lags a fast seasonal
  acceleration, for example early October for fever. That was the main source of the remaining false
  alarms before the null re-estimation.
- **Matching gives credit for any facility overlap.** A single-facility signal at one of the three
  outbreak PHCs counts as a detection. The table reports facility counts, but cluster-shape accuracy is
  not scored.
- **Syndrome attribution compares point estimates of O/E.** With small counts (E around 4), ORS noise
  can still beat the fever RR. On the seed this no longer happens with the final alarm rule.
- **Runtime.** The spikes step rose from tens of milliseconds to about 4.5 s under load (199
  replications x 2 groups x baseline re-estimation, plus bootstrap calibration of h). The seed is about
  2.6 s slower than before in a back-to-back test (20.2 s against 17.6 s under the same heavy load).
  **The under-15 s seed target could not be confirmed during this session:** the machine was loaded and
  even the unchanged main tree took 17.6 s. Options if needed are fewer replications (R = 99: the pooled
  p-value still resolves about 1/3000), float32 replicate arrays, or caching the calibrated h per sim
  date.
- The data-quality detectors find almost nothing on the seed because the simulator writes consistent
  ledgers. Their value shows on uploaded or real data, which the tests emulate.
