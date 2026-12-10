# Depth package "signals": outbreak-detection science and data quality

Branch `depth/signals`. Code: `backend/app/engines/scan.py` (new), `backend/app/engines/spikes.py`,
`backend/app/engines/validate.py`, `backend/app/api/v1/signals.py` (new), `backend/app/api/v1/quality.py`
(new). Tests: `backend/app/tests/signals/` (24 tests, 9 of them added by the review in
`test_detector_prospectivity.py`). All data is SIMULATED; nothing here is clinical advice. Every number below was measured on
the deterministic demo seed (`python -m app.db.seed_demo`, SIM_SEED default, sim date 9 Dec 2026) or on
synthetic worlds in the tests. **An independent adversarial review (section 5.0) found two look-ahead
leaks in the first version, fixed them, and re-measured every number in this document. The headline
changed: the scan is no longer the best method on the seed.**

## 1. What changed, in one paragraph

Before: one hand-written rule (D20) detected outbreaks: >= 3 facilities within 15 km of their centroid
spiking on the same group within 5 days. Measured on the seed: precision 0.80, recall 0.60 (3 of 5
simulated outbreaks), median detection lag 6 days (0.67 / 0.60 over the first version's longer window,
which included one more rule false alarm in February). Two outbreaks were missed because their three
facilities are 22-30 km apart. Now: three statistical detectors share one prospective baseline. They are
a Kulldorff-style space-time scan statistic with a Monte Carlo null, a CUSUM and an EWMA. All four
methods (the three detectors plus the old rule) are scored against `outbreak_events` over the whole
year. The pipeline selects the method with the best F1, stores its signals plus the D20 rule's
non-duplicate rows (section 2.5), and keeps the full comparison. On the seed, **EWMA is selected:
precision 0.92, recall 1.00 (5/5), F1 0.96, median lag 3 days, 1 false alarm in 281 evaluated days**;
the stored union of EWMA and the rule scores 0.85 / 1.00 / 0.92. CUSUM reaches 0.89 / 0.80 and the scan
0.78 / 0.80 (it misses outbreak 2). These numbers are in-sample: there is one seed with 5 events (section 6). The first version of this
package reported scan precision and recall of 1.00; that result depended on a p-value that looked up to
15 days into the future (section 5.0). The validate step now writes `data_quality_issues` rows from 8
detectors and gives each facility a data trust score.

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
| overdispersion | `phi(t) = median over [t-G-84, t-G) of (x_u - B_u)^2 / B_u`, divided by 0.4549 (the median of chi2 with 1 d.o.f.), clipped to [1, 100]. These are our own one-step Pearson residuals, so phi includes the baseline's estimation error. The median keeps past outbreaks from inflating it. A cell is tested only once at least 14 past residuals exist; no later estimate is back-filled into earlier days. |
| warm-up | B exists from day 63 (`G + 56`); phi needs 14 more residual days plus the guard band, so **no detector runs before day 84** (3 Mar 2026 on the seed). |
| reporting gaps (review) | a facility x group day with no consumption row for any of the group's medicines is missing, not zero: it is left out of the weekday means, level and trend and never tested; a cell needs >= 14 reported days in its level window (and the trend uses only rows with >= 14 in both windows). With no gaps this is exactly the plain computation. |

Measured on the seed (6504 tested cells outside the outbreaks and the 6 days after each; re-measured
after the review): standardised residuals `z = (x - B)/sqrt(phi*B)` have mean -0.004 and sd 1.026. The
tails are heavier than normal: P(z > 3) is 1.03 % against 0.13 % for a normal distribution. The detectors therefore need simulation-calibrated thresholds rather than Gaussian ones.
Without the trend term, fever residuals averaged +0.35 sd in October and +0.33 sd in November (the
monsoon rise), and that bias produced most false alarms.

### 2.2 Space-time scan statistic (selected on the seed by the first version; not after the review)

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
  - `p_pooled`: pools the null maxima of the **trailing** 31 days `[t-30, t]` (31 x 199 draws), for a
    resolution of about 1/6000 with no parametric tail assumption. **This is the p-value the scan alarms
    on.** Only past and current days are pooled, so the historical evaluation replays exactly what a live
    run on that day computes. (The first version pooled +-15 days; a later day's null depends on data
    after t, see 5.0.)
- **Alarm:** `p_pooled < 1/365` and the cluster's relative risk `O/E >= 1.5` (like SaTScan's
  minimum-relative-risk restriction). 1/365 means about one false alarm per group-year when the null
  holds, chosen a priori.
- **Signals:** alarm days of a group are merged while facilities overlap and the gap is <= 7 days. The
  signal date is the first alarm day. Details record the onset cluster (facilities, window, O, E, RR,
  LLR, p-values) and the peak cluster.
- **Syndrome attribution:** a group-g signal is dropped when the other outbreak group is at least as
  elevated (O/E over the 7 days ending on the first alarm day, at the onset cluster's facilities) and
  its RR is >= 1.5. Example: ORS sits in the diarrhoea group but rises inside fever outbreaks. A kept
  signal lists any co-elevated groups. It cannot tell spillover from a concurrent outbreak (5.0, item 7).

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
  re-estimation using the same per-group trend pools as the data), run the detector over a grid of h,
  and keep the smallest h whose network false-alarm rate (alarm-days, so conservative for episodes) is
  at most the target.
- Measured on the seed: CUSUM h = 19.53 and EWMA h = 2.15 (first version: 18.44 and 2.15).
- h is calibrated once per run on the fitted null of the whole loaded history, then applied to every
  historical day. That is a mild look-ahead in the threshold (no outcome labels are used); a live
  system would re-calibrate as of each day.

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

All methods use the same evaluation period: from the first day a detector can fire (3 Mar 2026, day 84)
to the last history day (8 Dec 2026), 281 days. Selection: best F1, then precision, then shorter lag,
then the fixed order scan > cusum > ewma > rule. When no detector can fire yet (short histories), the
rule and its old evaluation are used. **The selection uses the simulator's ground truth
(`outbreak_events`).** A real deployment has no such labels, so it would have to fix the method in
advance; on the evidence here (5.1 and 5.3b) that would be EWMA or CUSUM for small outbreaks and the
scan only for large ones. Duplicate signals for one event all count as true positives, which favours
the per-facility CUSUM / EWMA in precision (one signal per outbreak facility).

**What is stored.** OUTBREAK rows = the selected method's signals **plus the D20 rule's signals that the
selected method does not already cover** (same group, a shared facility, dates within 7 days). The rule
was the shipped behaviour (alerts and briefings depend on it) and it is the fastest trigger when it
fires: on the demo's fever-outbreak scenario it fires on day 2, while EWMA needs about 7 days and the
scan's pooled p-value on day 4 is 0.002755, just above the 1/365 = 0.002740 threshold. The stored union
is scored the same way (`stored_eval` in the step summary, `stored` in `/signals/eval`): on the seed
**precision 0.85, recall 1.00, F1 0.92, median lag 3 days, 2 false alarms (0.21 per 30 days), 13
signals**.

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
| replications / pooling | 199 / trailing 30 days (31-day pool) | `scan.N_REPLICATIONS`, `scan.POOL_DAYS` |
| phi: minimum past residuals before a cell is tested | 14 | `scan.PHI_MIN_RESIDUALS` |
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

On the current seed EWMA is selected, so the stored OUTBREAK rows are single-facility EWMA rows, e.g.
`{"kind": "OUTBREAK", "date": "2026-11-06", "therapeutic_group": "diarrhoea", "score": 2.221, "method":
"EWMA", "details": {"method": "EWMA", "facility_ids": [7], "n_facilities": 1, "window_start":
"2026-11-06", "window_end": "2026-11-06", "radius_km": 0.0, "statistic": 2.221, "threshold": 2.145,
"alarm_days": 2, "last_alarm": "2026-11-11"}, ...}` (3 such rows in the last 60 days). Non-duplicate D20
rule rows are stored too, with `method` RULE (none in the last 60 days on the seed; one appears on day 2
of the fever-outbreak scenario). When the scan is selected, rows have this shape:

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

Values in the SCAN example are illustrative of the shape. SPIKE rows carry `medicine` and
`details = {days, last_date, max_z, detectors}`.

### GET /api/v1/signals/eval

Returns the detector comparison of the latest run. The metrics are network-wide on simulated ground
truth, so every role can see them.

```json
{"run_id": "R20261209-...", "selected": "ewma", "n_events": 5,
 "stored": {"methods": ["ewma", "rule"], "precision": 0.8462, "recall": 1.0, "f1": 0.9167,
            "detection_lag_days": 3.0, "false_alarms_per_30d": 0.2135, "false_alarms": 2, "n_signals": 13,
            "n_events": 5},
 "eval_start": "2026-03-03", "eval_end": "2026-12-08",
 "methods": [{"method": "scan", "precision": 0.7778, "recall": 0.8, "f1": 0.7887, "detection_lag_days": 3.5,
              "false_alarms_per_30d": 0.2135, "false_alarms": 2, "n_signals": 9, "n_events": 5}, "..."],
 "events": {"scan": [{"event_id": 1, "group": "fever", "start": "2026-03-19", "detected": true, "lag_days": 1}, "..."]},
 "parameters": {"scan": {"replications": 199, "p_alarm": 0.00274, "...": "..."},
                "series_detectors": {"cusum_h": 19.525, "cusum_h_gaussian": 5.424, "ewma_h": 2.1452, "...": "..."},
                "spike_detectors": {"rule": 134, "cusum_confirmed": 39, "cusum_episodes": 123, "cusum_arl0_days": 730.0}}}
```

### GET /api/v1/quality/issues?severity=&facility_id=&kind=&limit=

Returns the data-quality issues of the latest run, sorted HIGH, MEDIUM, LOW.

- `severity` accepts a comma list (422 for an unknown value).
- Pharmacists are pinned to their own facility (403 for an explicit other `facility_id`).

```json
[{"id": 1, "run_id": "R2026...", "kind": "LARGE_ADJUSTMENT", "severity": "MEDIUM", "date": "2026-12-08",
  "facility": {"id": 6, "code": "PHC-01", "...": "..."}, "medicine": {"id": 10, "...": "..."},
  "details": {"qty": 120, "days_of_demand": 120.0, "robust_z": 3.58, "ledger_id": 51112}}]
```

### GET /api/v1/quality/summary

Returns counts and trust scores, lowest score first. A pharmacist gets only their own facility. The
counts and scores here are computed from the **stored** rows, which are capped at 200 per kind; the
exact network counts are in the validate step summary (`dq_issues`, `dq_by_kind`). The two agree
whenever no kind exceeds 200 issues (true on the seed: 1 issue).

```json
{"run_id": "R2026...", "total": 1, "by_kind": {"LARGE_ADJUSTMENT": 1}, "by_severity": {"MEDIUM": 1},
 "facilities": [{"facility": {"id": 6, "...": "..."}, "trust_score": 95.0, "issues": 1,
                 "by_severity": {"HIGH": 0, "MEDIUM": 1, "LOW": 0}}, "..."],
 "trust_formula": "100 - sum over issue kinds of min(30, sum of severity weights HIGH 15 / MEDIUM 5 / LOW 1); floored at 0"}
```

### Step summaries (engine run)

- The `spikes` step summary keeps `precision, recall, n_events, n_signals` (now for the selected method,
  read by `/models/metrics` as `spike_eval`). It adds `f1, detection_lag_days, false_alarms_per_30d,
  method, methods` (the comparison table), `method_events, spike_detectors, scan, series_detectors`,
  and (review) `stored_methods, stored_eval` for the stored union.
- The `validate` summary keeps its old keys and adds `dq_issues, dq_by_kind, dq_by_severity,
  dq_rows_stored, min_trust_score`.

## 5. Measured results

### 5.0 Independent adversarial review (9 Dec 2026, 21:24-22:00 IST)

A second engineer tried to break the package. What was found, fixed and re-measured:

1. **Look-ahead in the scan's alarm p-value (fixed).** `p_pooled` for day t pooled the null maxima of
   days t-15..t+15. The null of day t+k is simulated from a baseline estimated from data before day
   t+k-7, so for k >= 9 it carries data from after t (up to t+7). The live run cannot do this on its
   last day (its pool was one-sided), so the historical evaluation did not replay the live system.
   Demonstration: with the old pooling, p for day 45 moved from 0.40 to 0.68 when only the null maxima
   after day 45 were changed (set to a large value).
   Fix: a trailing 31-day pool `[t-30, t]`, the same resolution. Test:
   `test_detector_prospectivity.py::test_pooled_p_value_uses_only_past_and_current_days`.
2. **Look-ahead in phi for the first 21 days after warm-up (fixed).** Days 63-83 had no phi estimate
   (fewer than 14 past residuals), so the first estimate (day 84, residuals up to day 76) was
   back-filled into them. Demonstration: phi on those days changed by up to 31.9 when only data after
   day 70 changed. Fix: a cell is tested only once phi has 14 past residuals; detection starts on
   day 84 and every method is scored from there (281 days instead of 302). Test:
   `test_baseline_is_prospective` (cuts at days 70, 90 and 150), plus `test_scan_statistic_is_prospective`.
3. **The CUSUM / EWMA calibration null pooled the seasonal trend over fever and diarrhoea together**,
   while the data baseline pools per group, so "same estimator" was not true there (fixed: the pools
   are passed through).
4. **Syndrome attribution used facilities from later merged alarm days** to judge the first alarm day
   (fixed: the onset cluster only; no change on the seed).
5. **Internal reporting gaps were read as zero demand (fixed).** The history fills days without a
   consumption row with 0 (only a trailing gap is imputed). After a 40-day gap the expected count was
   0 and the scan raised a false outbreak as soon as reporting resumed (relative risk undefined,
   p = 0.0003; a 14-day gap did not alarm). Fix: the baseline takes an `observed` mask (a facility x
   group day is reported when any of the group's medicines has a row). Unreported days are missing, not
   zero: they are left out of the weekday means, the level and the trend, they are never tested, and a
   cell needs at least 14 reported days in its level window. When every day is reported the
   computation is exactly the old one, so the seed (no gaps: 24 contiguous facility x group series) is
   unchanged. Tests: `test_internal_reporting_gap_is_read_as_zero_without_the_observed_mask`,
   `test_internal_reporting_gap_does_not_alarm` (scan and CUSUM), `test_observed_mask_all_true_is_identical`.
6. **The fixes broke a demo behaviour, which an existing test caught** (`test_seed.py::
   test_fever_outbreak_scenario_raises_signal`: switch on the fever outbreak, advance 4 days, expect an
   OUTBREAK signal at the cluster). With EWMA selected no stored signal appeared: EWMA needs about 7
   days at this size, and the scan's p on day 4 is 0.002755, just above its 0.002740 threshold (the
   first version passed by a similarly thin margin). Only the D20 rule fires (day 2). Fix, without
   touching the test: the rule's non-duplicate rows are stored next to the selected method's, and the
   stored union is scored and reported (section 2.5).
7. **Found, not changed: syndrome attribution costs a true detection on the seed.** Outbreaks 1 (fever,
   19-28 Mar, facilities 7, 9, 11) and 2 (diarrhoea, 26 Mar - 4 Apr, facilities 6, 9, 13) overlap at
   facility 9. The scan flags diarrhoea there on 26 Mar (lag 0), but attribution drops the signal
   because fever is at least as elevated at that facility: a real concurrent outbreak, not ORS
   spillover. Measured on the fixed code: without attribution the scan scores 0.80 / 1.00 / 0.89 (event
   2 at lag 0) instead of 0.78 / 0.80 / 0.79, EWMA detects event 2 at lag 0 instead of 3, and **no
   method loses a false alarm by having attribution** (scan 2, CUSUM 1, EWMA 1 either way). The heuristic
   was kept: removing it on the strength of these 5 events would be in-sample tuning, and the principled
   fix (attribute at medicine level: spillover shows up in ORS alone, a real diarrhoea outbreak in the
   whole group) did not fit the time box.

Ablation on the seed (spikes step re-run on the same database; precision / recall / F1):

| variant | scan | CUSUM | EWMA | rule | selected |
|---|---|---|---|---|---|
| first version | 1.00 / 1.00 / 1.00 | 0.90 / 1.00 / 0.95 | 0.92 / 1.00 / 0.96 | 0.67 / 0.60 / 0.63 | scan |
| fix 1 only (trailing pool) | 0.78 / 0.80 / 0.79 | unchanged | unchanged | unchanged | ewma |
| fix 2 only (no back-filled phi) | 0.88 / 1.00 / 0.93 | 1.00 / 0.80 / 0.89 | 0.92 / 1.00 / 0.96 | 0.80 / 0.60 / 0.69 | ewma |
| fix 3 only (calibration pools) | unchanged | unchanged | unchanged | unchanged | scan |
| all fixes (current) | 0.78 / 0.80 / 0.79 | 0.89 / 0.80 / 0.84 | 0.92 / 1.00 / 0.96 | 0.80 / 0.60 / 0.69 | **ewma** |

So the first version's perfect scan score came from the look-ahead in its p-value. A per-day
standardisation of the null maxima before pooling was also tried; it did not improve the null
calibration (p < 0.05 on 0.105 of null days against 0.091) and lowered the seed F1 to 0.73, so it was
not adopted.

### 5.1 Outbreak detection on the seed

Evaluated over 281 days (3 Mar - 8 Dec 2026) against 5 simulated outbreaks (+150 % for 10 days at a PHC
and its 2 nearest PHCs).

| method | precision | recall | F1 | median lag (days) | false alarms / 30 d | signals |
|---|---|---|---|---|---|---|
| **ewma (selected)** | **0.92** | **1.00** | **0.96** | **3** | **0.11** | 12 |
| cusum | 0.89 | 0.80 | 0.84 | 3 | 0.11 | 9 |
| scan | 0.78 | 0.80 | 0.79 | 3.5 | 0.21 | 9 |
| rule (old D20) | 0.80 | 0.60 | 0.69 | 6 | 0.11 | 5 |
| stored: ewma + non-duplicate rule rows | 0.85 | 1.00 | 0.92 | 3 | 0.21 | 13 |

Per-event lag in days (events 1-5):

| method | lags |
|---|---|
| ewma | 1, 3, 5, 6, 2 |
| cusum | 2, 1, missed, 8, 4 |
| scan | 1, missed, 8, 4, 3 |
| rule | missed, missed, 6, 6, 0 |

The rule misses events 1 and 2 because their facilities are 22-30 km apart: the 15 km centroid rule
cannot fit them. The scan finds event 1 through smaller circles inside the cluster. It also flags event 2
on its first day, but syndrome attribution drops that signal because event 1 (fever) is active at the
same facility (5.0, item 7).

**Target from the brief (recall > 0.6 at precision >= 0.8): reached by EWMA (selected) and CUSUM; not by
the scan (precision 0.78) or the rule (recall 0.60).**

How it was measured: `run_pipeline` on the seed database. The summary's `methods` table is the source.
`test_seeded.py::test_detector_comparison_on_seed` re-checks it. The per-series EWMA signals are single
facilities, so one 3-facility outbreak can give up to 3 true positives (section 2.5).

### 5.2 Scan threshold sweep on the seed (same run, only `p_alarm` changed; trailing pool)

| p_alarm | precision | recall | F1 | lag | false alarms / 30 d | signals |
|---|---|---|---|---|---|---|
| 1/182.5 | 0.78 | 0.80 | 0.79 | 3.5 | 0.21 | 9 |
| **1/365 (used, chosen a priori)** | 0.78 | 0.80 | 0.79 | 3.5 | 0.21 | 9 |
| 1/730 | 0.75 | 0.80 | 0.77 | 3.5 | 0.21 | 8 |
| 1/1000 | 0.71 | 0.80 | 0.75 | 3.5 | 0.21 | 7 |
| 1/2000 | 0.80 | 0.80 | 0.80 | 5 | 0.11 | 5 |
| 1/5000 | 1.00 | 0.80 | 0.89 | 6 | 0 | 4 |

No threshold reaches recall 1.0: event 2 is missed at every level down to 1/2000 (at 1/5000 event 3 is
missed instead). The threshold was left at its a-priori value rather than re-tuned on these 5 events.

### 5.3 How the design got here

Every step was measured on the same seed and the same 5 events, so this is in-sample design. The design
was not tuned per event, but it is not held-out evidence either.

| version | scan precision / recall | notes |
|---|---|---|
| v1: no trend, NB null without baseline re-estimation, Gumbel p < 1/365 | 0.33 / 1.00 | 14 false alarms; CUSUM 0.25 / 1.00 with Gaussian h |
| + pooled seasonal trend, bootstrap-calibrated CUSUM / EWMA h | 0.50 / 1.00 | 9 false alarms; EWMA 0.54 / 1.00 |
| + baseline re-estimated inside the null, RR >= 1.5, syndrome attribution | 0.78 / 1.00 | 2 false alarms (ORS rising in a fever outbreak) |
| + pooled Monte Carlo p-value instead of Gumbel | 1.00 / 1.00 | lag 4 days, **but with a +-15-day pool that looked ahead (5.0)** |
| review: trailing pool, no back-filled phi, per-group calibration pools | 0.78 / 0.80 | 2 false alarms; event 2 missed; EWMA now best |

### 5.3b Out-of-sample power study (synthetic worlds, thresholds fixed beforehand)

This answers the "in-sample" objection. Run with `python -m tools.power_study 20 199`
(268 s under load). Re-run after the review fixes; false alarms are now counted over the 116 days from
the first testable day (day 84) instead of from day 63.

- **World:** 12 facilities on a 3 x 4 grid about 10 km apart, NB(k = 6) demand with a weekday
  pattern, 200 days.
- **Outbreak:** a facility and its 2 nearest neighbours for 10 days from day 170, with multiplier m.
- **Replicates:** 20 independent worlds per m.
- **Detectors:** run exactly as in the pipeline, with R = 199. No parameter was tuned on these worlds.

recall (median lag in days):

| multiplier | scan | CUSUM | EWMA |
|---|---|---|---|
| 1.5 | 0.45 (5.0) | 0.70 (7.0) | **0.75** (7.0) |
| 2.0 | **1.00** (2.0) | 0.95 (3.0) | 0.95 (2.0) |
| 2.5 (the simulator's outbreaks) | 1.00 (1.0) | 1.00 (2.5) | 1.00 (1.0) |
| 3.0 | 1.00 (1.0) | 1.00 (2.0) | 1.00 (1.0) |

False alarms per 30 days (one group, 12 facilities):

| multiplier | scan | CUSUM | EWMA |
|---|---|---|---|
| 1.0 (no outbreak) | 0.207 | 0.194 | 0.259 |
| 1.5 | 0.142 | 0.065 | 0.181 |
| 2.0 | 0.155 | 0.091 | 0.142 |
| 2.5 | 0.155 | 0.052 | 0.078 |
| 3.0 | 0.129 | 0.026 | 0.065 |

(First version, with the look-ahead pool: scan recall 0.30 / 0.95 / 1.00 / 1.00 and null false alarms
0.142 per 30 days.)

What this shows:

1. For outbreaks of at least +100 %, the scan detects as often as CUSUM and EWMA and is as fast as EWMA
   (1-2 days) and faster than CUSUM (2-3 days).
2. For small outbreaks (+50 %), the per-series EWMA and CUSUM are clearly more sensitive (0.75 and 0.70
   against 0.45). Two reasons:
   - the scan's relative-risk floor `MIN_RR = 1.5` discards clusters whose observed RR is just under
     1.5;
   - its multiple-testing penalty over about 60 zones x 6 windows costs power.
3. The scan's null false-alarm rate is 0.207 per 30 days per group, against a design rate of 30/365 =
   0.082: **about 2.5x nominal**, consistent with section 5.4. CUSUM and EWMA stay under their budget of
   0.5 per 30 days for the network.
4. On the seed (5.1) the scan is the weakest method even though its outbreaks are +150 %. The seed's
   outbreaks are less clean than these worlds (seasonal drift, ORS rising in fever outbreaks, real
   facility geometry), so the power study is an optimistic reference for the scan.

### 5.4 Null calibration of the scan

Three synthetic worlds (the ones in `test_scan_fires_at_about_alpha_on_null_data`): 9 facilities on a
5.5 km grid, NB(k = 8) counts with a weekday pattern, 200 days, R = 99 replications, 116 evaluated days
each (days 84-199). Re-measured after the review fixes:

| p-value | share of days < 0.05 (nominal 0.05) |
|---|---|
| p_mc | 0.112 / 0.138 / 0.086 (mean 0.112) |
| p_pooled (trailing) | 0.129 / 0.121 / 0.103 (mean 0.118) |
| p_gumbel | 0.138 / 0.181 / 0.112 (mean 0.144) |

For p_pooled < 0.01 the share is 0.017 / 0.086 / 0.078 (mean 0.060). Over six worlds (seeds 11-16) the
p_pooled < 0.05 share is 0.091 and the p_pooled < 0.01 share 0.034. **So the scan's null is clearly
anti-conservative: about 2x nominal at alpha = 0.05 and 3-6x at 0.01.** The first version reported
0.078 and 0.014 for p_pooled; those figures came from the look-ahead pool. The small p-values cluster
in the first ~40 days of detection (days 93-125), when phi rests on few residuals and the null's scale
drifts, so pooling earlier days is not exchangeable there. The null re-estimates the level, trend and
weekday factors but not phi. At the operating threshold (p_pooled < 1/365 and RR >= 1.5) the six worlds
gave 3 false signals in 696 evaluated days, 0.13 per 30 days against the design rate of 0.082. The test
bound (mean p_pooled share <= 0.12) is met with 0.118, close to the limit. Gumbel is worse and is only
reported.

On a synthetic injected cluster (x2.5 at 3 adjacent facilities for 4 days), the most likely cluster
contains the injected facilities plus at most one innocent neighbour, with p_mc <= 0.01 and
p_pooled < 0.001.

### 5.5 CUSUM and EWMA checks (synthetic N(0,1) residuals)

- Siegmund's h for ARL0 = 300 gives a simulated mean run length within +-30 % of 300 (400 chains).
- The Brook-Evans EWMA h for ARL0 = 400 gives a chain ARL within 2 % of 400, and the simulated run
  length is within +-30 %.
- On a +1.5 sd step, the median CUSUM delay is at most `(h + 1.166)/(1.5 - k) + 2` days.

### 5.6 Data quality

- **Seed:** 1 issue in total. It is a LARGE_ADJUSTMENT (MEDIUM): the Scenario 0 stock count of +120
  units of amlodipine at PHC-01 on 8 Dec (ledger row 51112). Mean daily demand there is 1.0, so it is
  120 days of demand, robust z 3.58 (just over the 3.5 cut-off). It is a deliberate scenario adjustment,
  so on the demo it is a true "check this" item rather than an error, and it costs PHC-01 5 trust points
  (score 95, the minimum). All other detectors find nothing, because the simulator's ledger is
  consistent (sum of the ledger equals on-hand stock). Batches with stock but no ledger rows at all are
  not checked by BALANCE_MISMATCH.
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

At session start, on a quieter machine, the original seed took 6.9 s. Review measurements
(`build_seed` wall time, other agents' load unknown): 11.1 s at 21:31 with the leakage fixes, and
**8.2 s at 21:49 with all review fixes**, under the 15 s target in both. A spikes-only re-run on the seed database took 3.2-5.2 s in the
ablation runs (with the forecast step it depends on).

## 6. Limitations (honest)

- **One seed, 5 events, in-sample, and the selection uses the labels.** The design iterations
  (section 5.3) were judged on this seed, and the pipeline picks the method by F1 against the
  simulator's `outbreak_events`, which a real deployment would not have. With 5 events one missed
  outbreak moves recall by 0.2. The synthetic power study (5.3b) is the out-of-sample check.
  Outbreak shapes other than a 10-day step (ramps, single facilities) were not tested.
- **The first version's scan result (1.00 / 1.00) was an artefact of a look-ahead p-value** (5.0).
  After the fix the scan is the weakest of the three detectors on the seed (F1 0.79).
- **The scan null is anti-conservative**: about 2x nominal at alpha 0.05 and 3-6x at 0.01 on synthetic
  NB worlds, worst in the first ~40 days after detection starts (5.4). phi is not re-estimated inside
  the null.
- **Reporting gaps.** The outbreak detectors treat unreported days as missing (5.0, item 5). After a
  long gap a facility is not tested until its level window again holds 14 reported days, so a real
  outbreak right after a gap is missed by design. The per-medicine SPIKE CUSUM does not use the mask.
- **Stored signals mix two methods.** OUTBREAK rows come from the selected detector plus the D20 rule
  (2.5). `/models/metrics` (`spike_eval`) still reports the selected method; the stored union's
  metrics are in `stored_eval` and `/signals/eval` `stored`.
- **Thresholds are calibrated on the whole loaded history.** CUSUM / EWMA h comes from the fitted null
  of all days and is applied to every historical day (no outcome labels involved, but not re-calibrated
  as of each day as a live system would).
- **The SPIKE per-series CUSUM** estimates phi only for the last 61 days (to save time) and reuses the
  first of those estimates for earlier days. Those days are only used to build up the CUSUM state that
  enters the 60-day window, not to raise alarms.
- **The seasonal trend is estimated, not known.** The pooled 28-day trend lags a fast seasonal
  acceleration, for example early October for fever. That was the main source of the remaining false
  alarms before the null re-estimation.
- **Matching gives credit for any facility overlap.** A single-facility signal at one of the three
  outbreak PHCs counts as a detection, and several signals for one outbreak all count as true
  positives. The table reports facility counts, but cluster-shape accuracy is not scored.
- **Syndrome attribution compares point estimates of O/E and cannot tell spillover from a concurrent
  outbreak.** On the seed it drops the scan's day-0 detection of outbreak 2 (overlapping fever
  outbreak 1 at facility 9) and removes no false alarm (5.0, item 7). With small counts (E around 4), ORS
  noise can also beat the fever RR.
- **Runtime.** The spikes step rose from tens of milliseconds to about 3-5 s (199 replications x 2
  groups x baseline re-estimation, plus bootstrap calibration of h). The seed was about 2.6 s slower than
  before in a back-to-back test under heavy load (20.2 s against 17.6 s). Review measurements gave
  11.1 s and 8.2 s (5.7), under the 15 s target, but the machine load was not controlled. Options
  if needed are fewer replications (R = 99: the pooled p-value still resolves about 1/3000), float32
  replicate arrays, or caching the calibrated h per sim date.
- **Data-quality API counts** (`/quality/summary`, `/quality/issues`) come from the stored rows, capped
  at 200 per kind; the exact counts are in the validate step summary. They differ only when a kind has
  more than 200 issues.
- The data-quality detectors find almost nothing on the seed because the simulator writes consistent
  ledgers. Their value shows on uploaded or real data, which the tests emulate.
