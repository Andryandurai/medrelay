# MedRelay against the problem statement: an executable traceability matrix

Challenge: **"Essential Medicine Stockouts Before They Happen"**. This page maps every line of the
problem statement (as broken down in `docs/MedRelay-Plan.pdf` Section 3, pages 7-8, and the five core
features of Section 2.2) to what MedRelay does, where it is implemented, where a judge sees it, the
test that proves it, and the number that test measured on the seeded demo network.

**All data is simulated.** Facilities, people, stock and consumption are fictional ("Kaveri Valley
District (simulated)"). Every number below was measured by the checks in
`backend/app/tests/params_problem/checks.py` on a freshly built seed (`SIM_SEED=42`, simulated date
2026-12-09, no API key, so explanations are template text). Impact figures are simulated outcomes on
simulated data, not real-world results.

Status: **MET** = implemented and asserted by a passing test on the seed. **PARTIAL** = part of the
requirement exists; the missing part is stated. **GAP** = not built (said plainly).

## 1. Verify it yourself (2 commands)

```powershell
cd backend
.venv\Scripts\python.exe -m pytest app/tests/params_problem -q -p no:cacheprovider -o addopts=""   # 14 tests
cd ..
backend\.venv\Scripts\python.exe scripts\verify_problem_statement.py      # prints the matrix: 13/13 rows PASS
```

- The script builds a fresh seed, runs the same 13 checks as the tests, each on its own copy of the
  seed, and prints `[PASS]`/`[FAIL]` per row with the evidence numbers. Exit code 0 only if every row
  passes. Options: `--only F1,PREVENT`, `--seed backend\data\seed.db` (copied, never modified),
  `--json out.json`, `--quiet`.
- It clears `GEMINI_API_KEY` for the run (template mode, reproducible) and sets a throwaway JWT secret
  if none is set; it never prints a secret.
- Measured on 9 Dec 2026 at 22:55 IST, branch `params/problem` (base `574c525`), on a Windows laptop
  loaded by parallel agents: **13/13 rows PASS in 121.3 s**, including a 46.0 s seed build (the 10-step
  pipeline alone took 35.8 s under that load; 11.6 s on a quieter run). The two 7-day time-machine runs
  (`PREVENT`) take 48 s. With `--seed` on an existing seed: 13/13 PASS in 70.6 s.
- The pytest folder: 13 passed (plus the doc-sync test) in 128 s on the same machine.
- Full backend suite in this worktree on commit `b56fb2e` (23:03-23:23 IST, alongside other agents'
  suites): **561 passed, 0 failed, 0 skipped in 18 min 43 s** (547 existing tests + these 14).
  Command: `cd backend; .venv\Scripts\python.exe -m pytest app/tests -q -p no:cacheprovider -o addopts=""`.

## 2. Summary

| | Rows |
|---|---|
| Problem-statement lines and core features (Section 3 below) | **20 MET, 1 PARTIAL** |
| Depth features that serve the statement (Section 4) | 6, each measured |
| Add-ons not built or only partly built (Section 5) | 2 PARTIAL, 5 GAP |

The one PARTIAL core line is "poor visibility into medicine inventory": visibility is complete on the
simulated network, but real data enters only through CSV upload (no live connector to a real
inventory system).

## 3. Traceability matrix (problem statement line by line)

The "Test" column names the test function and, in brackets, the check key printed by the verify
script. The full `file::function` of every test is in Section 3.1. Facility A = Jasmine Hill District HQ
Hospital (DH-01), B = Kingfisher Bend CHC (CHC-01), C = Lotus Pond PHC (PHC-01); Medicine X = Amoxicillin
500 mg, Y = Metformin 500 mg, Z = Amlodipine 5 mg (DECISIONS D6, D9, D10).

| # | Problem statement line | What MedRelay does | Implementation | UI screen | Test (check key) | Measured on the seed | Status |
|---|---|---|---|---|---|---|---|
| 1 | "A patient needs an essential medicine, but the pharmacy has run out of stock." | Availability finder: nearest **shareable** stock of the medicine, sorted by travel time; catalogue = 20 essential medicines from NLEM 2022 (13 verified against the NLEM text, 7 from best knowledge, D10) | `GET /availability` (`api/v1/availability.py`), surplus step `engines/surplus.py`, `sim/catalogue.py` | Availability page (copilot panel being surfaced on `main`) | `test_visibility_availability_and_computed_kpis` (`VIS`) | X near A: PHC-02 is nearest (14.0 km) but has 0 shareable; **B: 67 shareable, 18.4 km, 37 min** is the first with stock | MET |
| 2 | "...available at another nearby healthcare facility, sitting unused..." | Network-wide stock by batch; surplus with reason (EXCESS / NEAR_EXPIRY) | `GET /inventory`, `GET /facilities`, `engines/surplus.py` | Command Centre map, Facility page, Medicine detail | `test_visibility_availability_and_computed_kpis` (`VIS`), `test_f3_constraints_respected_in_proposals` (`F3`) | 133 surplus rows, 5,054 shareable units; the officer sees B's 100 units of X; pharmacist A gets 403 on B's inventory but 200 on the finder (other facilities only as shareable stock, plan 7 "scoped") | MET |
| 3 | "...no effective way to identify this availability, predict shortages or coordinate..." | One platform: see (inventory), predict (risk), act (proposal -> approve -> dispatch -> receive across both facilities) | `engines/pipeline.py`, `services/transfers.py` | Command Centre, Redistribution Studio, Transfers board | `VIS`, `F1`, `test_human_in_the_loop_no_auto_approval` (`HITL`) | Engine run OK, 10/10 steps; a B->A transfer passes 5 audited states, acted on by 3 different people (row 14) | MET |
| 4 | "Unexpected shortages of essential medicines." | Early warning: Monte Carlo stockout probability; CRITICAL when P(7 days) >= 0.5 **or** stock + incoming within the lead time < demand over the lead time; alerts; demand-spike and outbreak signal | `engines/risk.py::risk_level`, `engines/notify.py`, `engines/spikes.py`, `GET /alerts`, `GET /signals` | Command Centre alerts and top risks; Models page (signals panel) | `test_f1_predicts_which_and_when` (`F1`), `test_depth_features_serve_the_statement` (`DEPTH`) | 8 CRITICAL, 11 HIGH of 248 series; alerts: 19 stock-out, 9 spike, 1 expiry; "Critical stock-out risk: Medicine X ... (Facility A) (5 capsules on hand, 86% chance of running out within 7 days, likely to run out in 4.0 days)"; outbreak detector precision 0.917, recall 1.0 on 5 simulated outbreaks, lag 3 days | MET |
| 5 | "Poor visibility into medicine inventory across facilities." | Data freshness per facility; data-quality validation; CSV upload (stock count, consumption) with a dry-run validation report | `engines/validate.py`, `GET /quality/*`, `GET/POST /uploads/*` (`services/uploads.py`) | Facility freshness badges; upload screen being surfaced on `main` (Data page), not in this branch's UI | `VIS` | 13/13 facilities fresh; 1 data-quality issue on the seed; a broken CSV (unknown facility code) is reported with 1/1 rows in error and `applicable: false` (nothing applied) | **PARTIAL**: real data enters only by CSV upload; no live connector (eVIN, HMIS, e-Aushadhi) |
| 6 | "Expiry of medicines due to poor demand planning." | FEFO projection of every batch against the demand forecast; INR at risk; action per batch | `engines/expiry.py`, `GET /expiry` | Expiry Radar; Medicine detail batches | `test_f2_expiry_actions_and_value` (`F2`) | 10 batches at risk in 90 days: 274 units, INR 185.8 (simulated prices) | MET |
| 7 | "Delayed procurement and replenishment." | Max-min reorder with safety stock and the replenishment lead time (+ supplier delay, D29) | `engines/procurement.py`, `engines/common.py::lead_time_days` | Procurement Planner | `test_f4_procurement_uses_lead_time_and_runs_after_transfers` (`F4`) | Every suggestion uses L = 7 days, z = 1.65, review period 7 days (row F4) | MET |
| 8 | "Inefficient distribution of available resources." | CP-SAT optimiser (shortfall x VED, waste, trip cost) under hard constraints; multi-stop route bundling | `engines/redistribute.py`, `engines/routing.py`, `GET /routing/plan` | Redistribution Studio (map arcs, checklist) | `F3`, `DEPTH` | 33 proposals, all solved by CP-SAT; bundled into 4 vehicle routes: 586.4 km vs 2,611.7 km for one round trip per transfer (-77.5%) | MET |
| 9 | "...not visible, predicted or allocated efficiently." | Command Centre shows all three on one screen; every KPI computed by the backend | `GET /dashboard/summary` (`engines/explain/facts.py::district_kpis`) | Command Centre | `VIS` | KPIs equal an independent recount from `/risks`, `/proposals`, `/expiry`: 8 critical, 9 facilities at risk, 33 pending approvals, INR 94.6 at expiry risk in 30 days | MET |
| 10 | "Build an AI-powered medicine supply intelligence platform..." | Web app with 6 demo accounts across 5 roles; 10-step engine pipeline with `run_id`; models and accuracy page | `app/main.py`, `core/rbac.py`, `engines/*` | All pages; Models page | `F1`, `HITL`, `test_four_data_inputs_reconcile` (`DATA`) | 248 forecast series; share beating seasonal-naive 0.871, median MASE 0.889, mean P90 coverage 0.908 | MET |
| 11 | "...predicts medicine shortages, identifies potential surplus... recommends stock redistribution..." | Three outputs: stockout risk, shareable surplus, transfer proposals | `engines/risk.py`, `engines/surplus.py`, `engines/redistribute.py` | Command Centre, Expiry Radar, Redistribution Studio | `F1`, `F2`, `F3` | 8 CRITICAL risks; 133 surplus rows; 33 proposals | MET |
| 12 | "...digital inventory records, historical consumption data, medicine expiry information and simulated supply-chain data." | Stock ledger + batches with expiry, 365 days of consumption, routes / lead times / suppliers / vehicles | `db/models.py`, `sim/*`, `db/seed_demo.py` | Facility and Medicine detail | `DATA` | 1,821 batches, all with an expiry date; 51,179 ledger rows reconcile with on-hand stock (0 mismatches); 83,220 consumption rows over 365 days; 156 routes, 20 lead times, 4 suppliers, 4 vehicles | MET |
| 13 | "...prevent medicine shortages before they happen rather than reacting after stock runs out." | Time machine (watch the prediction come true, with and without acting) and the impact simulator (3 policies, same seed) | `sim/clock.py`, `POST /sim/advance`, `sim/impact.py`, `POST /sim/impact` | Time Machine / Scenario Lab, Impact page | `test_prevents_shortage_before_it_happens` (`PREVENT`), `test_impact_proactive_beats_reactive` (`IMPACT`) | **Without action** A x X runs out on 2026-12-13, exactly the predicted P50 date (P10-P90: 2-7 days): 3 stockout days, 3 units unmet in 7 days, CRITICAL count 8 -> 20. **With the officer's approval and B's dispatch**: 0 stockout days, 16 units received on 2026-12-10, A x X LOW with 13 on hand afterwards. 90-day replay: stockout days 635 (reactive) / 30 (static max-min) / **12** (MedRelay) | MET (simulation) |
| F1 | "AI analyses historical consumption and current inventory to predict which medicines are likely to run out and when." | Demand classification (ADI/CV2) -> Holt-Winters or Croston-SBA/TSB; 60-day P10/P50/P90; 1,000-path Monte Carlo stockout days and probabilities; ranked by VED-weighted urgency | `engines/forecast.py`, `engines/risk.py`, `GET /risks`, `GET /forecasts/{f}/{m}` | Command Centre top risks; Medicine detail (band + stockout marker) | `F1` | **A x X: CRITICAL, 5 on hand, 1.21/day, stockout P50 4 days (P10 2, P90 7) = 2026-12-13, P(7 days) 0.864**; B x Y: CRITICAL, P50 4 days (2-6), P(7 days) 0.937; A x X is the top-ranked of 248 series; its model: Holt-Winters weekly, MASE 0.93, P90 coverage 0.875 | MET |
| F2 | "Identify medicines approaching expiry and recommend inventory actions..." | FEFO per batch: expected use before expiry, units and INR at risk, action (use first / transfer / return / write off) and a receiver | `engines/expiry.py`, `engines/redistribute.py` | Expiry Radar (heat strip, actions) | `F2` | **B x X: 100 units expire in 30 days, 43 at risk (plan: "about 40"), INR 94.6, TRANSFER** -> 4 receivers incl. A, 67 units, waste avoided INR 94.6. **C x Z: 120 units in 45 days, 74 at risk (plan: "about 75"), INR 33.3, TRANSFER** -> 6 receivers incl. B, 100 units | MET |
| F3 | "...match them with facilities facing predicted shortages, considering expiry dates and transportation constraints." | CP-SAT allocation with donor safety stock, shelf life on arrival, usable before expiry, cold chain, max distance, minimum quantity, receiver not flooded; checklist on every proposal, re-checked live on approve / edit / dispatch | `engines/redistribute.py::build_checks`, `services/transfers.py::check`, `GET /proposals/{id}/check` | Redistribution Studio constraint checklist | `F3` | 33/33 proposals carry the 7 checks; **231 checks re-verified from their values**: min shelf life on arrival 29 days (min 15), max distance 57.5 km (max 60); donor safety also holds **cumulatively** (all proposals of a donor approved together): 17 donor x medicine pairs, smallest margin above safety stock 14.1 units; B->A uses B's soonest-expiring batch; asking for all 100 of B's units fails `donor_safety_stock`, `usable_before_expiry` and `receiver_not_flooded`, and the edit is refused (HTTP 409) | MET |
| F4 | "...based on consumption trends, available stock, expected demand and replenishment lead times." | Max-min: SS = z x sigma x sqrt(L), min = mean x L + SS, max = mean x (L + R) + SS, pack-rounded; runs **after** redistribution so only the remaining need is bought; budget filled V -> E -> D, then ABC | `engines/procurement.py`, `GET /procurement/suggestions`, `POST /procurement/po` | Procurement Planner (budget slider, PO PDF) | `F4` | Pipeline order `... > optimise > procure > ...`; 32 suggestions all satisfy the formulas (L 7 days, z 1.65, R 7 days); 594 units of need covered by transfers. **Counterfactual, same run without the proposed transfers: A x X would buy 30 units (0 with transfers), B x Y 50 (0), B x Z 30 (0); network 839 -> 483 units** | MET |
| F5 | "Explain why a shortage may occur, which facilities are affected and which supply-chain action could reduce the risk." | Facts JSON -> template (EN/TA/HI) -> optional Gemini rewrite behind a numeric guard; drivers, affected facilities, recommended actions; daily briefing | `engines/explain/*` (`facts.py`, `render.py`, `numeric_guard.py`, `llm.py`), `GET /explanations/{type}/{id}`, `GET /briefing` | Why panel (facts toggle) on Medicine detail and proposals; AI briefing card | `test_f5_explanations_name_why_who_what` (`F5`) | A x X **why**: 4.1 days of cover, 86% in 7 days, stockout in 4.0 days, lead time 7.0 days, demand +24%; **who**: A and donor B; **what**: open proposal #4 (B->A). 62/62 subjects (19 CRITICAL/HIGH risks, 33 proposals, 10 expiry batches) explained with every number found in the facts; a fabricated "9137" is rejected; Tamil and Hindi text returned; the briefing starts with A x X | MET |
| EX | Example table (A, B, C x X, Y, Z) | Scenario 0 reproduces the table exactly and must also catch the Y and Z imbalances (plan 5.4) | `sim/scenario0.py`, `sim/catalogue.py` (`S0_STOCK`, `S0_RATES`, `S0_EXPIRY_DAYS`) | Command Centre on login; "Reset to Scenario 0" in the Time Machine | `test_example_table_exact_and_expected_outputs` (`EX`); also `app/tests/sim/test_seed.py::test_scenario0_stock_values` | Stock exactly X 5/100/20, Y 80/10/15, Z 20/15/120. A x X and B x Y CRITICAL (B x Z HIGH). Proposals **B->A X 16, A->B Y 37, C->B Z 18**. INR at risk B(X) 94.6, C(Z) 33.3. Donors stay above their safety stock even if all their proposals are approved: B keeps 30.8 units of X above it (4 proposals, 67 units), A 31.0 of Y, C 17.9 of Z (6 proposals, 100 units). A x Z is LOW, so no C->A Z ("to A if A has need") | MET |
| 14 | "...checks stock constraints and generates a transfer proposal for authorised personnel." | Engines only propose. Approve / reject (reason required) by authorised roles; dispatch only by the donor, receipt only by the receiver; every transition audited (hash chain); transfer note PDF; proposals expire after 48 simulated hours if nobody acts | `services/transfers.py`, `core/rbac.py`, `services/audit.py`, `GET /audit/verify`, `GET /transfers/{id}/note.pdf` | Redistribution Studio, Transfers board, Audit page | `HITL`, `PREVENT` | Seed output: 33 PROPOSED, 0 approved. Approve as pharmacist A, pharmacist B, warehouse, auditor: 403 each; officer: 200. Reject without reason: 422. Dispatch as receiver: 403, as donor: 200. Receive as donor: 403, as receiver: 200 -> CLOSED, 16/16 received. Audit: approve (Arun Prakash) -> dispatch, in transit (Ravi K.) -> receive, close (Fathima S.); hash chain verifies; transfer note PDF 4,506 bytes. 7 days with nobody acting: 0 approvals, 33 proposals expired unapproved | MET |
| 15 | "No physical intervention is expected... using simulated data." | Seeded simulator (365 days, seasonality, outbreaks); fictional names; "SIMULATED DATA" ribbon on every page; no patient data in the schema | `sim/*`, `db/seed_demo.py`, `frontend/src/components/SimulatedRibbon.tsx` | Ribbon in the app shell on every page; Impact page label | `test_simulated_data_only` (`SIM`); determinism: `app/tests/sim/test_seed.py::test_determinism` | District "Kaveri Valley District (simulated)"; 33 tables scanned, 0 patient columns; ribbon rendered by `AppShell.tsx`; SIM_SEED 42; 6 users, all `@medrelay.demo` (seeded only when DEMO_MODE=true); impact label "Simulated outcome on simulated data" | MET |

### 3.1 Test index (file::function)

| Check key | Test |
|---|---|
| `EX` | `backend/app/tests/params_problem/test_problem_statement.py::test_example_table_exact_and_expected_outputs` |
| `F1` | `backend/app/tests/params_problem/test_problem_statement.py::test_f1_predicts_which_and_when` |
| `F2` | `backend/app/tests/params_problem/test_problem_statement.py::test_f2_expiry_actions_and_value` |
| `F3` | `backend/app/tests/params_problem/test_problem_statement.py::test_f3_constraints_respected_in_proposals` |
| `F4` | `backend/app/tests/params_problem/test_problem_statement.py::test_f4_procurement_uses_lead_time_and_runs_after_transfers` |
| `F5` | `backend/app/tests/params_problem/test_problem_statement.py::test_f5_explanations_name_why_who_what` |
| `HITL` | `backend/app/tests/params_problem/test_problem_statement.py::test_human_in_the_loop_no_auto_approval` |
| `PREVENT` | `backend/app/tests/params_problem/test_problem_statement.py::test_prevents_shortage_before_it_happens` |
| `IMPACT` | `backend/app/tests/params_problem/test_problem_statement.py::test_impact_proactive_beats_reactive` |
| `VIS` | `backend/app/tests/params_problem/test_problem_statement.py::test_visibility_availability_and_computed_kpis` |
| `DATA` | `backend/app/tests/params_problem/test_problem_statement.py::test_four_data_inputs_reconcile` |
| `SIM` | `backend/app/tests/params_problem/test_problem_statement.py::test_simulated_data_only` |
| `DEPTH` | `backend/app/tests/params_problem/test_problem_statement.py::test_depth_features_serve_the_statement` |
| (doc) | `backend/app/tests/params_problem/test_problem_statement.py::test_matrix_doc_and_checks_stay_in_sync` |

`test_matrix_doc_and_checks_stay_in_sync` fails if a check key has no row on this page or if this page
cites a test that does not exist. The check functions are in `backend/app/tests/params_problem/checks.py`
(registry `CHECKS`); every check copies the seed, so the order of the checks does not matter.

## 4. Depth features that serve the statement (measured, `DEPTH` and linked docs)

| Depth feature | Serves | Measured | Where |
|---|---|---|---|
| Forecast evaluation (rolling-origin backtest, calibration, model selection) | F1: the "when" can be trusted | 248 series: share beating seasonal-naive 0.871, median MASE 0.889, mean P90 coverage 0.908 | `docs/depth/forecast.md`; `GET /models/metrics`; `DEPTH` |
| Outbreak signal (scan / CUSUM / EWMA, compared with simulator ground truth) | "Unexpected shortages" | EWMA: precision 0.917, recall 1.0 on 5 simulated outbreaks, lag 3 days, 0.11 false alarms per 30 days (small sample: 5 events) | `docs/depth/signals.md`; `GET /models/metrics`, `GET /signals`; `DEPTH` |
| Route bundling (pickup-and-delivery vehicle routing) | "Inefficient distribution" | 33 transfers (approved + proposed) in 4 vehicles: 586.4 km and INR 11,755, vs one round trip each (2,611.7 km, INR 56,910): saves 2,025 km (77.5%) and INR 45,155 (79.3%) | `docs/depth/optim.md`; `GET /routing/plan`; `DEPTH` |
| Decision copilot (read-only tools, numeric guard) | "No effective way to identify this availability" | "Where can Facility A get Medicine X?" -> 3 read-only tools (nearest_availability, get_risk, list_proposals); the answer names B's 67 capsules at 18.4 km and the pending 16-capsule transfer (RULES method, no key) | `docs/depth/copilot.md`; `POST /copilot/ask`; `DEPTH` |
| Uncertainty of the impact (20 demand replications, paired) | "Prevent ... rather than reacting", honestly | Stockout days per 90 days: reactive 635.7, static max-min 29.95, MedRelay **11.7** [p05-p95 6.9-18.1]; MedRelay wins 20/20 replications against both (sign test p = 1.9e-6). Quoted from the depth doc, not re-run by these checks (slow) | `docs/depth/impact.md`; `POST /sim/impact?replications=20` |
| Trust: tamper-evident audit chain, provenance trace, upload validation | "Authorised personnel", "poor visibility" | Audit chain verifies after the B->A lifecycle (5 rows checked); `GET /trace/risk/{id}` returns subject, run, inputs, lineage and method for A x X | `docs/depth/trust.md`; `HITL`, `DEPTH` |

## 5. Honest gaps and partials (plan add-ons and limits)

| Item | Status | What exists / why |
|---|---|---|
| Real inventory data ingestion | PARTIAL | CSV upload of stock counts and consumption with a validation report and an explicit apply step (`/uploads/*`, `docs/depth/trust.md`). No live integration with a real inventory or HMIS system; the demo runs only on the simulator. The upload screen is being added on `main` (Data page) and is not in this branch's UI. |
| Hindi | PARTIAL | Explanations and the briefing accept `lang=hi` and return Hindi text that passes the numeric guard (`F5`). The UI language switch offers English and Tamil only; Hindi UI strings were cut (plan 0.4, `frontend/src/i18n/index.ts`). |
| In-app messages between facilities on each transfer (plan 3, SHOULD) | GAP | Not built. Coordination happens through the transfer states, the reject / cancel reason, the transfer note PDF and the audit log. |
| Email / WhatsApp notifications | GAP | Cut (plan 0.4). In-app alerts and the daily briefing only. |
| Supplier reliability and late-delivery flags (plan 3, COULD) | GAP | `suppliers.reliability` is stored but not used; the supplier-delay scenario raises the lead time instead (D29). |
| Same-medicine alternatives (different brand or pack; plan 3, COULD) | GAP | Not built. MedRelay never suggests a therapeutic substitution (hard rule 4). |
| Real-world validation | GAP (by design) | All numbers are simulated outcomes on simulated data. Forecast, risk and impact are validated only against the simulator's own ground truth. |

Limits a judge should know when reading the numbers:

- **Money vs stockouts.** Simulated unit prices are small (Amoxicillin INR 2.20, Amlodipine INR 0.45),
  so expiry INR at risk is tiny (INR 185.8 network-wide) and MedRelay's transport cost in the 90-day
  replay (INR 59,964) is far larger than the waste it avoids (INR 142.6). On this data the case for
  MedRelay is stockout days avoided (635 -> 12, and 30 -> 12 against a well-run static max-min), not rupees.
- **Most of the gain against "reactive" comes from max-min ordering itself**: static max-min already
  reaches 30 stockout days; MedRelay's forecasts and transfers take it to 12. See the ablation in
  `docs/depth/impact.md`.
- **The time machine needs a human at each step.** Approval alone does not move stock: the donor must
  dispatch (demo script step 5). Without approval, proposals expire after 48 simulated hours (D32).
- **The officer approval threshold (INR 50,000)** is never reached by a seed proposal (the largest is
  INR 416), so the admin-only approval path is exercised by `app/tests/engines2/test_api.py::test_rbac`,
  not by these checks.
- **The LLM path is not measured here.** The checks run with no API key (the default deployment). The
  guarded Gemini rewrite is covered with a fake LLM by `app/tests/insights/test_numeric_guard.py`.
- **One seed.** The checks use the default seed (42). Scenario 0 stocks are set exactly; stockout days
  and units at risk come from seeded random demand, so another seed gives slightly different numbers.
  The assertions therefore use the plan's "about" wording as ranges (P50 stockout 3-5 days, units at
  risk within 25% of 40 and 75), not exact values.

## 6. Judge quick-check (5 minutes in the live app)

Every number below is the seed value. If someone else has clicked around, first press **Reset to
Scenario 0** in the Time Machine (admin).

1. **Log in**: on the login page click the card **Dr. Kavya Raman, District Drug Officer** (admin). The
   "SIMULATED DATA" ribbon is on every page. (row 15)
2. **Command Centre**: KPI cards show 8 critical medicines, 9 facilities at risk, 33 pending approvals and
   about INR 95 at expiry risk in 30 days. The first top risk is **Medicine X - Amoxicillin 500 mg at
   Jasmine Hill District HQ Hospital (Facility A), CRITICAL**, stockout in about 4 days. (rows 4, 9, F1, EX)
3. **Click that risk** -> Medicine detail: the P10-P90 forecast band and the projected stock reaching
   zero around 13 Dec 2026; the **Why** panel lists 4.1 days of cover, 86% chance within 7 days, lead
   time 7 days, demand +24% and the proposed transfer from Facility B; the facts toggle shows the raw
   numbers. (F1, F5)
4. **Redistribution Studio**: the proposal **Kingfisher Bend CHC (B) -> Jasmine Hill (A), 16 capsules of
   Medicine X**, batch AMX5-CHC-01-S0 expiring in 30 days, constraint checklist 7/7. Edit the quantity
   to 100: the live re-check fails on the donor's safety stock. Also see A -> B (Medicine Y, 37) and
   C -> B (Medicine Z, 18). (F3, EX)
5. **Expiry Radar**: B x X 43 units (INR 94.6) and C x Z 74 units (INR 33.3), action Transfer. (F2)
6. **Procurement Planner**: Facility A x Medicine X is not on the list because the transfer covers it;
   move the budget slider and see V items funded before E before D. (F4)
7. **Act as the people involved** (log out, pick a card): **Arun Prakash** (officer) approves the B -> A
   proposal and downloads the transfer note PDF; **Ravi K.** (pharmacist B) dispatches it on the
   Transfers board. A pharmacist has no Approve action (the API answers 403). (row 14)
8. **Time Machine** (admin): **+7 days**. Facility A never runs out of Medicine X. To see the opposite,
   Reset to Scenario 0 and advance 7 days without approving: A x X has stockout events from 13 Dec, the
   date predicted in step 3. (row 13)
9. **Impact** page: 90 days, three policies on the same simulated demand: stockout days 635 (reactive),
   30 (static max-min), 12 (MedRelay), labelled "Simulated outcome on simulated data". (row 13)
10. **Audit** page: the approve -> dispatch -> receive entries with who and when. (row 14)

No browser? `backend\.venv\Scripts\python.exe scripts\verify_problem_statement.py --only EX,F1,PREVENT`
prints the same evidence from the API in about a minute.

## 7. For the integrator (CHANGELOG.md is not owned by this package)

Suggested `docs/CHANGELOG.md` entry:

> **Problem-statement coverage (params/problem).** New `docs/PROBLEM-STATEMENT-COVERAGE.md`: a
> traceability matrix from every problem-statement line (plan Section 3) and core feature F1-F5 to
> implementation, UI screen, test and measured seed evidence (20 MET, 1 PARTIAL: real data only via CSV
> upload), with honest gaps and a 5-minute judge quick-check. Executable: 13 checks in
> `backend/app/tests/params_problem/checks.py`, 14 tests in `test_problem_statement.py` (one per row plus a
> doc-sync test), and `scripts/verify_problem_statement.py`, which builds a fresh seed and prints the matrix
> with PASS/FAIL and evidence (13/13 PASS, 121 s on the loaded laptop). No application code changed.
