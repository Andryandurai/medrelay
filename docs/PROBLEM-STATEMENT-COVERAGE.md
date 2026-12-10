# MedRelay against the problem statement: an executable traceability matrix

Challenge: **"The Last-Mile Healthcare Crisis: Preventing Essential Medicine Stockouts Before They Happen"**. This page maps every line of the
problem statement (its problem lines and its five core features) to what MedRelay does, where it is
implemented, where a judge sees it, the test that proves it, and the number that test measured on the
seeded demo network.

**All data is simulated.** Facilities, people, stock and consumption are fictional ("Kaveri Valley
District (simulated)"). Every number below was measured by the checks in
`backend/app/tests/problem_statement/checks.py` on a freshly built seed (`SIM_SEED=42`, simulated date
2026-12-09, no API key, so explanations are template text). Impact figures are simulated outcomes on
simulated data, not real-world results.

Status: **MET** = implemented and asserted by a passing test on the seed. **PARTIAL** = part of the
requirement exists; the missing part is stated. **GAP** = not built (said plainly).

References such as "plan 3", "plan 5.4" or "plan Section 13" are section numbers of the original
implementation plan, which is not published in this repository.

## 1. Verify it yourself (2 commands)

```powershell
cd backend
.venv\Scripts\python.exe -m pytest app/tests/problem_statement -q -p no:cacheprovider -o addopts=""   # 26 tests: 25 pass, 1 xfail (Section 8)
cd ..
backend\.venv\Scripts\python.exe scripts\verify_problem_statement.py      # prints the matrix: 13/13 rows PASS
```

- The script builds a fresh seed, runs the same 13 checks as the tests, each on its own copy of the
  seed, and prints `[PASS]`/`[FAIL]` per row with the evidence numbers. Exit code 0 only if every row
  passes. Options: `--only F1,PREVENT`, `--seed backend\data\seed.db` (copied, never modified),
  `--json out.json`, `--quiet`.
- It clears `GEMINI_API_KEY` for the run (template mode, reproducible) and sets a throwaway JWT secret
  if none is set; it never prints a secret.
- Measured on 9 Dec 2026 at 22:55 IST (base `574c525`), on a heavily loaded Windows laptop:
  **13/13 rows PASS in 121.3 s**, including a 46.0 s seed build (the 10-step
  pipeline alone took 35.8 s under that load; 11.6 s on a quieter run). The two 7-day time-machine runs
  (`PREVENT`) take 48 s. With `--seed` on an existing seed: 13/13 PASS in 70.6 s.
- The pytest folder: 13 passed (plus the doc-sync test) in 128 s on the same machine.
- Full backend suite on commit `b56fb2e` (23:03-23:23 IST, machine under load):
  **561 passed, 0 failed, 0 skipped in 18 min 43 s** (547 existing tests + these 14).
  Command: `cd backend; .venv\Scripts\python.exe -m pytest app/tests -q -p no:cacheprovider -o addopts=""`.
- **Independent re-measurement** (adversarial reviewer, 23:28 IST, fresh seed): 13/13 rows PASS in
  75.6 s (seed built in 13.0 s); every evidence number in this page was identical. The reviewer's 9
  extra tests (Section 8) now keep the headline numbers of this page equal to a fresh seed.
- Full backend suite after the first review (9 Dec 23:43 - 10 Dec 00:01 IST): 569 passed, 1 xfailed
  in 17 min 29 s; that log was not kept, so round 2 re-ran the suite (next bullet).
- **Review round 2** (10 Dec, Section 8.1): the verify script on a fresh seed, 06:04 IST: 13/13 PASS in
  73.3 s (seed 22.3 s), every evidence number identical. The `problem_statement` test folder, 06:13-06:19 IST:
  **25 passed, 1 xfailed in 315 s** (the xfail is the open defect of Section 8; the slowest test is
  that time-machine probe, 91 s). The 3 round-2 tests and the 2 doc-sync tests re-run on the final
  files: 5 passed in 62 s.
- Full backend suite, round 2, run 1 (code of commit `f3f7ae6`, 06:18-06:40 IST, machine under heavy
  load; same command): **571 passed, 1 failed, 1 xfailed in 22 min 7 s** (573 tests = 547 existing + 26
  problem-statement tests). The failure is a wall-clock budget in another area,
  `app/tests/forecast_risk_expiry/test_pipeline_perf.py::test_engines_i_fast_on_13x20x365`
  (engines I in under 30 s: 35.0 s under that load); alone at 06:40 it passed in 10.1 s. No
  application code differs from the base `574c525`. Every problem-statement test passed (the xfail is
  the open defect of Section 8).
- Full backend suite, round 2, run 2 (`621e6b0`, 06:41-06:50 IST, quiet machine; same command): **572 passed, 1 xfailed, 0 failed, 0 skipped in 9 min 24 s**.

## 2. Summary

| | Rows |
|---|---|
| Problem-statement lines and core features (Section 3 below) | **20 MET, 1 PARTIAL** |
| Depth features that serve the statement (Section 4) | 6, each measured |
| Add-ons not built or only partly built (Section 5) | 3 PARTIAL, 6 GAP |
| Defects found by the independent review (Section 8) | 1 open (app code; executable `xfail` test) |

The one PARTIAL core line is "poor visibility into medicine inventory": visibility is complete on the
simulated network, but real data enters only through CSV upload on the Data & trust page (no live
connector to a real inventory system).

The open defect concerns row 13 and F1 on one path only: if the officer approves a transfer and the
donor **never dispatches it**, the forecast keeps counting it as arriving tomorrow, so the warning for
the receiver disappears until after it has run out (Section 8). The designed workflow (approve, then
dispatch) prevents the stockout, as row 13 shows.

## 3. Traceability matrix (problem statement line by line)

The "Test" column names the test function and, in brackets, the check key printed by the verify
script. The full `file::function` of every test is in Section 3.1. Facility A = Jasmine Hill District HQ
Hospital (DH-01), B = Kingfisher Bend CHC (CHC-01), C = Lotus Pond PHC (PHC-01); Medicine X = Amoxicillin
500 mg, Y = Metformin 500 mg, Z = Amlodipine 5 mg (DECISIONS D6, D9, D10).

| # | Problem statement line | What MedRelay does | Implementation | UI screen | Test (check key) | Measured on the seed | Status |
|---|---|---|---|---|---|---|---|
| 1 | "A patient needs an essential medicine, but the pharmacy has run out of stock." | Availability finder: nearest **shareable** stock of the medicine, sorted by travel time; catalogue = 20 essential medicines from NLEM 2022 (13 verified against the NLEM text, 7 from best knowledge, D10) | `GET /availability` (`api/v1/availability.py`), surplus step `engines/surplus.py`, `sim/catalogue.py` | Availability finder (search a medicine, *Request transfer*); **Ask MedRelay** copilot on every page (Ctrl + /); its answer to "Where can Facility A get Medicine X?" is in Section 4 | `test_visibility_availability_and_computed_kpis` (`VIS`) | X near A: PHC-02 is nearest (14.0 km) but has 0 shareable; **B: 67 shareable, 18.4 km, 37 min** is the first with stock | MET |
| 2 | "...available at another nearby healthcare facility, sitting unused..." | Network-wide stock by batch; surplus with reason (EXCESS / NEAR_EXPIRY); "idle stock" flag (stock on hand, nothing issued in 30 days) | `GET /inventory`, `GET /facilities`, `engines/surplus.py`, `sim/views.py` (idle flag) | Command Centre map, Facility page, Medicine detail | `test_visibility_availability_and_computed_kpis` (`VIS`), `test_f3_constraints_respected_in_proposals` (`F3`), `test_idle_stock_badge_matches_consumption` (review) | 133 surplus rows, 5,054 shareable units; the officer sees B's 100 units of X; pharmacist A gets 403 on B's inventory but 200 on the finder (other facilities only as shareable stock, plan 7 "scoped"); the idle flag equals an independent recount from the consumption table on every inventory row | MET |
| 3 | "...no effective way to identify this availability, predict shortages or coordinate..." | One platform: see (inventory), predict (risk), act (proposal -> approve -> dispatch -> receive across both facilities) | `engines/pipeline.py`, `services/transfers.py` | Command Centre, Redistribution Studio, Transfers board; Ask MedRelay copilot | `VIS`, `F1`, `test_human_in_the_loop_no_auto_approval` (`HITL`) | Engine run OK, 10/10 steps; a B->A transfer passes 5 audited states, acted on by 3 different people (row 14) | MET |
| 4 | "Unexpected shortages of essential medicines." | Early warning: Monte Carlo stockout probability; CRITICAL when P(7 days) >= 0.5 **or** stock + incoming within the lead time < demand over the lead time; alerts; demand-spike and outbreak signal | `engines/risk.py::risk_level`, `engines/notify.py`, `engines/spikes.py`, `GET /alerts`, `GET /signals` | Command Centre alerts and top risks; Models page (signals panel) | `test_f1_predicts_which_and_when` (`F1`), `test_depth_features_serve_the_statement` (`DEPTH`), `test_early_warning_is_lead_time_aware` (review: CRITICAL with a 7-day probability of only 0.1 when stock + arrivals within the lead time cannot cover lead-time demand), `test_lead_time_rule_fires_on_the_seed` (review, round 2) | 8 CRITICAL, 11 HIGH of 248 series; the lead-time rule on seed data: 1 CRITICAL series with P(7 days) under 0.5 (PHC-01 x MGS50, P(7 days) 0.48, 0 on hand; its 10 incoming units are due on 22 Dec, after the 7-day lead time); alerts: 19 stock-out, 9 spike, 1 expiry; "Critical stock-out risk: Medicine X ... (Facility A) (5 capsules on hand, 86% chance of running out within 7 days, likely to run out in 4.0 days)"; outbreak detector precision 0.917, recall 1.0 on 5 simulated outbreaks, lag 3 days | MET |
| 5 | "Poor visibility into medicine inventory across facilities." | Data freshness per facility; data-quality validation with a trust score per facility; CSV upload (stock count, consumption) with a dry-run validation report and an explicit Apply step | `engines/validate.py`, `GET /quality/*`, `GET/POST /uploads/*` (`services/uploads.py`), `frontend/src/pages/Data.tsx` | Facility page freshness badge; Command Centre data-trust indicator; **Data & trust** page: Uploads tab (CSV templates, dry-run report, Apply; admin), Data quality tab (issues, trust score per facility, stale facilities; every role) | `VIS` | 13/13 facilities fresh; 1 data-quality issue on the seed; a broken CSV (unknown facility code) is reported with 1/1 rows in error and `applicable: false` (nothing applied) | **PARTIAL**: real data enters only by CSV upload (Data & trust page, admin); no live connector (eVIN, HMIS, e-Aushadhi); an Excel workbook (`.xlsx`) must first be saved as CSV (Section 5) |
| 6 | "Expiry of medicines due to poor demand planning." | FEFO projection of every batch against the demand forecast; INR at risk; action per batch | `engines/expiry.py`, `GET /expiry` | Expiry Radar; Medicine detail batches | `test_f2_expiry_actions_and_value` (`F2`) | 10 batches expire within 90 days; the 6 with units at risk hold 274 units, INR 185.8 (simulated prices), and every one of them has an action (all 6 TRANSFER, asserted); the other 4 are used up before expiry (action NONE). The plan's "stop reordering" hint (SHOULD) is not built (Section 5) | MET |
| 7 | "Delayed procurement and replenishment." | Max-min reorder with safety stock and the replenishment lead time (+ supplier delay, D29); reorder needs appear as Procurement Planner suggestions, not as entries in the alert feed (Section 5) | `engines/procurement.py`, `engines/common.py::lead_time_days` | Procurement Planner | `test_f4_procurement_uses_lead_time_and_runs_after_transfers` (`F4`); supplier delay: `app/tests/scenarios/test_scenarios.py::test_supplier_delay_raises_lead_time_and_risk_and_changes_procurement` | Every suggestion uses L = 7 days, z = 1.65, review period 7 days (row F4) | MET |
| 8 | "Inefficient distribution of available resources." | CP-SAT optimiser (shortfall x VED, waste, trip cost) under hard constraints; multi-stop route bundling | `engines/redistribute.py`, `engines/routing.py`, `GET /routing/plan` | Redistribution Studio (map arcs, checklist, alternatives considered); Trip plan on the Transfers board (multi-stop van routes; admin, officer, warehouse) | `F3`, `DEPTH`; `test_approving_every_proposal_moves_no_shortage_to_a_donor` (review, round 2) | 33 proposals, all solved by CP-SAT; bundled into 4 vehicle routes: 586.4 km vs 2,611.7 km for one round trip per transfer (-77.5%). The shortage is not moved elsewhere: approving all 33 proposals together, every approval passes the live re-check; after a recompute none of the 17 donor x medicine pairs is at risk (all LOW) and no receiver is CRITICAL or HIGH; network CRITICAL 8 -> 6, HIGH 11 -> 3 (the series still CRITICAL received no proposal and are left to procurement); purchase 483 -> 483 units, donors 0 -> 0 (the F4 saving is not shifted to the donors) | MET |
| 9 | "...not visible, predicted or allocated efficiently." | Command Centre shows all three on one screen; every KPI computed by the backend | `GET /dashboard/summary` (`engines/explain/facts.py::district_kpis`) | Command Centre | `VIS` | KPIs equal an independent recount from `/risks`, `/proposals`, `/expiry`: 8 critical, 9 facilities at risk, 33 pending approvals, INR 94.6 at expiry risk in 30 days | MET |
| 10 | "Build an AI-powered medicine supply intelligence platform..." | Web app with 6 demo accounts across 5 roles; 10-step engine pipeline with `run_id`; models and accuracy page | `app/main.py`, `core/rbac.py`, `engines/*` | All pages; Models page; How it works page (every engine with its live numbers) | `F1`, `HITL`, `test_four_data_inputs_reconcile` (`DATA`) | 248 forecast series; share beating seasonal-naive 0.871, median MASE 0.889, mean P90 coverage 0.908 | MET |
| 11 | "...predicts medicine shortages, identifies potential surplus... recommends stock redistribution..." | Three outputs: stockout risk, shareable surplus, transfer proposals | `engines/risk.py`, `engines/surplus.py`, `engines/redistribute.py` | Command Centre, Expiry Radar, Redistribution Studio | `F1`, `F2`, `F3` | 8 CRITICAL risks; 133 surplus rows; 33 proposals | MET |
| 12 | "...digital inventory records, historical consumption data, medicine expiry information and simulated supply-chain data." | Stock ledger + batches with expiry, 365 days of consumption, routes / lead times / suppliers / vehicles | `db/models.py`, `sim/*`, `db/seed_demo.py` | Facility and Medicine detail; How it works page ("Data behind the numbers"); Data & trust page (uploads, data quality) | `DATA` | 1,821 batches, all with an expiry date; 51,179 ledger rows reconcile with on-hand stock (0 mismatches); 83,220 consumption rows over 365 days; 156 routes, 20 lead times, 4 suppliers, 4 vehicles | MET |
| 13 | "...prevent medicine shortages before they happen rather than reacting after stock runs out." | Time machine (watch the prediction come true, with and without acting) and the impact simulator (3 policies, same seed) | `sim/clock.py`, `POST /sim/advance`, `sim/impact.py`, `POST /sim/impact` | Time Machine / Scenario Lab, Impact page (20-replication intervals on request: *Show uncertainty*, "Is the difference real?") | `test_prevents_shortage_before_it_happens` (`PREVENT`), `test_impact_proactive_beats_reactive` (`IMPACT`) | **Without action** A x X runs out on 2026-12-13, exactly the predicted P50 date (P10-P90: 2-7 days): 3 stockout days, 3 units unmet in 7 days, CRITICAL count 8 -> 20. **With the officer's approval and B's dispatch**: 0 stockout days; 16/16 received, the receipt dated 2026-12-10 (the ETA) and booked by the simulator when the clock passes that day (`test_forecast_counts_approved_and_in_transit_transfers`); A x X LOW with 13 on hand afterwards. 90-day replay: stockout days 635 (reactive) / 30 (static max-min) / **12** (MedRelay). Not covered: approval **without** dispatch hides the warning (open defect, Section 8) | MET (simulation; designed workflow) |
| F1 | "AI analyses historical consumption and current inventory to predict which medicines are likely to run out and when." | Demand classification (ADI/CV2) -> Holt-Winters or Croston-SBA/TSB; 60-day P10/P50/P90; 1,000-path Monte Carlo stockout days and probabilities; ranked by VED-weighted urgency | `engines/forecast.py`, `engines/risk.py`, `GET /risks`, `GET /forecasts/{f}/{m}` | Command Centre top risks; Medicine detail (band + stockout marker, *What if…?* panel: demand, lead time, stock and incoming changed); Trace drawer on each top risk and on Medicine detail (risk, forecast) | `F1`; `test_top_ranked_risk_is_facility_a_medicine_x`, `test_forecast_counts_approved_and_in_transit_transfers` (review) | **A x X: CRITICAL, 5 on hand, 1.21/day, stockout P50 4 days (P10 2, P90 7) = 2026-12-13, P(7 days) 0.864**; B x Y: CRITICAL, P50 4 days (2-6), P(7 days) 0.937; A x X is the top-ranked of 248 series (asserted) and the first briefing item; its model: Holt-Winters weekly, MASE 0.93, P90 coverage 0.875. Plan add-on "accounts for incoming shipments and approved transfers": after the officer approves and B dispatches the 16 capsules, a recompute gives A x X **LOW, P(7 days) 0.002**; while A -> B (Medicine Y, 37) is approved but not dispatched, A's own Y counts 80 -> 43 on hand. Caveat: an approval that is never dispatched keeps counting (Section 8) | MET |
| F2 | "Identify medicines approaching expiry and recommend inventory actions..." | FEFO per batch: expected use before expiry, units and INR at risk, action (use first / transfer / return / write off) and a receiver | `engines/expiry.py`, `engines/redistribute.py` | Expiry Radar (heat strip, actions, Trace drawer on each row) | `F2` | **B x X: 100 units expire in 30 days, 43 at risk (plan: "about 40"), INR 94.6, TRANSFER** -> 4 receivers incl. A, 67 units, waste avoided INR 94.6. **C x Z: 120 units in 45 days, 74 at risk (plan: "about 75"), INR 33.3, TRANSFER** -> 6 receivers incl. B, 100 units | MET |
| F3 | "...match them with facilities facing predicted shortages, considering expiry dates and transportation constraints." | CP-SAT allocation with donor safety stock, shelf life on arrival, usable before expiry, cold chain, max distance, minimum quantity, receiver not flooded; checklist on every proposal, re-checked live on approve / edit / dispatch | `engines/redistribute.py::build_checks`, `services/transfers.py::check`, `GET /proposals/{id}/check` | Redistribution Studio constraint checklist; *Alternatives considered* (each other facility holding the medicine, with the reason it was not chosen) | `F3`; `test_constraints_rederived_from_primary_data` (review) | 33/33 proposals carry the 7 checks; **231 checks re-verified from their values**; the review re-derives the hard rules from the primary tables instead of the engine's own check values (donor's own batch of the same medicine, units promised per batch <= its stock, open route <= 60 km from the route table, shelf life on arrival from batch expiry and travel time, cold chain end to end, each proposal covers a predicted shortfall or avoids waste): 0 violations on 33 proposals; min shelf life on arrival 29 days (min 15), max distance 57.5 km (max 60); donor safety also holds **cumulatively** (all proposals of a donor approved together): 17 donor x medicine pairs, smallest margin above safety stock 14.1 units; B->A uses B's soonest-expiring batch; asking for all 100 of B's units fails `donor_safety_stock`, `usable_before_expiry` and `receiver_not_flooded`, and the edit is refused (HTTP 409) | MET |
| F4 | "...based on consumption trends, available stock, expected demand and replenishment lead times." | Max-min: SS = z x sigma x sqrt(L), min = mean x L + SS, max = mean x (L + R) + SS, pack-rounded; runs **after** redistribution so only the remaining need is bought; budget filled V -> E -> D, then ABC | `engines/procurement.py`, `GET /procurement/suggestions`, `POST /procurement/po` | Procurement Planner (budget slider, PO PDF) | `F4`; `test_budget_cap_funds_a_strict_v_e_d_priority_prefix` (review, round 2) | Pipeline order `... > optimise > procure > ...`; 32 suggestions all satisfy the formulas (L 7 days, z 1.65, R 7 days); 594 units of need covered by transfers; a budget of 30%, 60% or 90% of the INR 6,358.5 required funds a strict prefix of the V -> E -> D priority list. **Counterfactual, same run without the proposed transfers: A x X would buy 30 units (0 with transfers), B x Y 50 (0), B x Z 30 (0); network 839 -> 483 units** | MET |
| F5 | "Explain why a shortage may occur, which facilities are affected and which supply-chain action could reduce the risk." | Facts JSON -> template (EN/TA/HI) -> optional Gemini rewrite behind a numeric guard; drivers, affected facilities, recommended actions; daily briefing | `engines/explain/*` (`facts.py`, `render.py`, `numeric_guard.py`, `llm.py`), `GET /explanations/{type}/{id}`, `GET /briefing` | Why panel (facts toggle) on Medicine detail and proposals; AI briefing card; Trace drawer ("How this was computed") on risks, forecasts, proposals and expiry rows | `test_f5_explanations_name_why_who_what` (`F5`) | A x X **why**: 4.1 days of cover, 86% in 7 days, stockout in 4.0 days, lead time 7.0 days, demand +24%; **who**: A and donor B; **what**: open proposal #4 (B->A). 62/62 subjects (19 CRITICAL/HIGH risks, 33 proposals, 10 expiry batches) explained with every number found in the facts; a fabricated "9137" is rejected; Tamil and Hindi text returned; the briefing starts with A x X | MET |
| EX | Example table (A, B, C x X, Y, Z) | Scenario 0 reproduces the table exactly and must also catch the Y and Z imbalances (plan 5.4) | `sim/scenario0.py`, `sim/catalogue.py` (`S0_STOCK`, `S0_RATES`, `S0_EXPIRY_DAYS`) | Command Centre on login; "Reset to Scenario 0" in the Time Machine | `test_example_table_exact_and_expected_outputs` (`EX`); also `app/tests/sim/test_seed.py::test_scenario0_stock_values` | Stock exactly X 5/100/20, Y 80/10/15, Z 20/15/120. A x X and B x Y CRITICAL (B x Z HIGH). Proposals **B->A X 16, A->B Y 37, C->B Z 18** on Windows; the Linux CI run (and the Linux-built Docker image) measures B->A X 16, A->B Y 37, C->B Z 20 (same code and pinned versions; the platform changes this one quantity). INR at risk B(X) 94.6, C(Z) 33.3. Donors stay above their safety stock even if all their proposals are approved: B keeps 30.8 units of X above it (4 proposals, 67 units), A 31.0 of Y, C 17.9 of Z (6 proposals, 100 units). A x Z is LOW, so no C->A Z ("to A if A has need") | MET |
| 14 | "...checks stock constraints and generates a transfer proposal for authorised personnel." | Engines only propose. Approve / reject (reason required) by authorised roles; dispatch only by the donor, receipt only by the receiver; every transition audited (hash chain); transfer note PDF; proposals expire after 48 simulated hours if nobody acts | `services/transfers.py`, `core/rbac.py`, `services/audit.py`, `GET /audit/verify`, `GET /transfers/{id}/note.pdf` | Redistribution Studio, Transfers board, Audit page; Audit integrity tab of Data & trust (chain check, checkpoint receipt; admin, auditor) | `HITL`, `PREVENT`; `test_quantity_edit_before_approval_is_rechecked_live_and_audited` (review: auditor, pharmacist A and pharmacist B get 403 on an edit; the officer's edit 16 -> 10 is re-checked, audited as `proposal.edit` by Arun Prakash, then approved at 10); 48-hour expiry: `app/tests/redistribution_procurement/test_state_machine.py::test_auto_progress_receives_and_expires` | Seed output: 33 PROPOSED, 0 approved. Approve as pharmacist A, pharmacist B, warehouse, auditor: 403 each; officer: 200. Reject without reason: 422. Dispatch as receiver: 403, as donor: 200. Receive as donor: 403, as receiver: 200 -> CLOSED, 16/16 received. Audit: approve (Arun Prakash) -> dispatch, in transit (Ravi K.) -> receive, close (Fathima S.); hash chain verifies; transfer note PDF 4,506 bytes. 7 days with nobody acting: 0 approvals, 33 proposals expired unapproved | MET |
| 15 | "No physical intervention is expected... using simulated data." | Seeded simulator (365 days, seasonality, outbreaks); fictional names; "SIMULATED DATA" ribbon on every page; no patient data in the schema; Scenario lab (outbreak, supplier delay, flood / road closure, cold-chain failure) | `sim/*`, `db/seed_demo.py`, `frontend/src/components/SimulatedRibbon.tsx`, `POST /sim/scenarios/{key}` | Ribbon in the app shell on every page; Impact page label; Time Machine / Scenario Lab | `test_simulated_data_only` (`SIM`); determinism: `app/tests/sim/test_seed.py::test_determinism`; ribbon rendered: `frontend/src/components/layout/AppShell.test.tsx`, `e2e/tests/demo-flow.spec.ts`; scenarios: `app/tests/scenarios/test_scenarios.py::test_cold_chain_failure_evacuates_cold_chain_stock` | District "Kaveri Valley District (simulated)"; 33 tables scanned, 0 tables or columns named like "patient" (a name scan, not a content audit); ribbon rendered by `AppShell.tsx`; SIM_SEED 42; 6 users, all `@medrelay.demo` (seeded only when DEMO_MODE=true); impact label "Simulated outcome on simulated data" | MET |

### 3.1 Test index (file::function)

| Check key | Test |
|---|---|
| `EX` | `backend/app/tests/problem_statement/test_problem_statement.py::test_example_table_exact_and_expected_outputs` |
| `F1` | `backend/app/tests/problem_statement/test_problem_statement.py::test_f1_predicts_which_and_when` |
| `F2` | `backend/app/tests/problem_statement/test_problem_statement.py::test_f2_expiry_actions_and_value` |
| `F3` | `backend/app/tests/problem_statement/test_problem_statement.py::test_f3_constraints_respected_in_proposals` |
| `F4` | `backend/app/tests/problem_statement/test_problem_statement.py::test_f4_procurement_uses_lead_time_and_runs_after_transfers` |
| `F5` | `backend/app/tests/problem_statement/test_problem_statement.py::test_f5_explanations_name_why_who_what` |
| `HITL` | `backend/app/tests/problem_statement/test_problem_statement.py::test_human_in_the_loop_no_auto_approval` |
| `PREVENT` | `backend/app/tests/problem_statement/test_problem_statement.py::test_prevents_shortage_before_it_happens` |
| `IMPACT` | `backend/app/tests/problem_statement/test_problem_statement.py::test_impact_proactive_beats_reactive` |
| `VIS` | `backend/app/tests/problem_statement/test_problem_statement.py::test_visibility_availability_and_computed_kpis` |
| `DATA` | `backend/app/tests/problem_statement/test_problem_statement.py::test_four_data_inputs_reconcile` |
| `SIM` | `backend/app/tests/problem_statement/test_problem_statement.py::test_simulated_data_only` |
| `DEPTH` | `backend/app/tests/problem_statement/test_problem_statement.py::test_depth_features_serve_the_statement` |
| (doc) | `backend/app/tests/problem_statement/test_problem_statement.py::test_matrix_doc_and_checks_stay_in_sync` |
| review: F1 | `backend/app/tests/problem_statement/test_independent_checks.py::test_top_ranked_risk_is_facility_a_medicine_x` |
| review: F1, 13 | `backend/app/tests/problem_statement/test_independent_checks.py::test_forecast_counts_approved_and_in_transit_transfers` |
| review: F3 | `backend/app/tests/problem_statement/test_independent_checks.py::test_constraints_rederived_from_primary_data` |
| review: 14 | `backend/app/tests/problem_statement/test_independent_checks.py::test_quantity_edit_before_approval_is_rechecked_live_and_audited` |
| review: 4 | `backend/app/tests/problem_statement/test_independent_checks.py::test_early_warning_is_lead_time_aware` |
| review: 2 | `backend/app/tests/problem_statement/test_independent_checks.py::test_idle_stock_badge_matches_consumption` |
| review: 13 (xfail) | `backend/app/tests/problem_statement/test_independent_checks.py::test_an_undispatched_approval_does_not_silence_the_warning` |
| review: doc | `backend/app/tests/problem_statement/test_independent_checks.py::test_doc_cites_only_tests_files_and_endpoints_that_exist` |
| review: doc | `backend/app/tests/problem_statement/test_independent_checks.py::test_doc_headline_numbers_equal_a_fresh_seed` |
| review 2: 8, F3, F4 | `backend/app/tests/problem_statement/test_matrix_claims.py::test_approving_every_proposal_moves_no_shortage_to_a_donor` |
| review 2: F4 | `backend/app/tests/problem_statement/test_matrix_claims.py::test_budget_cap_funds_a_strict_v_e_d_priority_prefix` |
| review 2: 4 | `backend/app/tests/problem_statement/test_matrix_claims.py::test_lead_time_rule_fires_on_the_seed` |

`test_matrix_doc_and_checks_stay_in_sync` fails if a check key has no row on this page or if this page
cites a test that does not exist. The check functions are in `backend/app/tests/problem_statement/checks.py`
(registry `CHECKS`); every check copies the seed, so the order of the checks does not matter.
The review tests add two guards on this page itself: every file, `file::function` and endpoint it cites
must exist, and 17 headline statements (40 numbers: Scenario 0 outputs, F1-F4, KPIs, impact, data
volumes, routing) must equal what the checks measure on a fresh seed.

### 3.2 The tests the plan asked for (Section 13) and where they live

| Plan Section 13 test | What it proves | Where it is (name in the repo) |
|---|---|---|
| `test_scenario0_end_to_end` | The example produces the expected risks and proposals | `backend/app/tests/problem_statement/test_problem_statement.py::test_example_table_exact_and_expected_outputs`; `app/tests/redistribution_procurement/test_redistribution.py::test_scenario0_proposals` |
| `test_ledger_reconciles` (property) | Ledger movements sum to on-hand stock per batch | `app/tests/sim/test_seed.py::test_ledger_reconciles_after_seed`; `app/tests/sim/test_sim_edge_cases.py::test_ledger_reconciles_without_transfers_service` |
| `test_redistribution_constraints` (property) | Donor safety stock, usable before expiry, cold chain, distance, minimum quantity | `app/tests/redistribution_procurement/test_redistribution.py::test_redistribution_constraints_cpsat` (and `_greedy`); review: `test_constraints_rederived_from_primary_data` |
| `test_risk_monotonic` | More stock never raises stockout probability; more demand never lowers it | `app/tests/forecast_risk_expiry/test_risk.py::test_risk_monotonic_in_stock`, `::test_risk_monotonic_in_demand`; `app/tests/forecast_risk_expiry/test_edge_cases.py::test_risk_monotonic_property` |
| `test_fefo_projection` | Units at risk in expiry order; never negative; never above quantity | `app/tests/forecast_risk_expiry/test_expiry_surplus.py::test_fefo_projection_consumes_in_expiry_order`; `F2` (0 <= units at risk <= on hand for every batch at risk on the seed) |
| `test_procurement_after_transfers` | Purchase quantity falls when transfers cover the need | `app/tests/redistribution_procurement/test_procurement.py::test_procurement_after_transfers`; counterfactual in `F4` |
| `test_numeric_guard` | An LLM text with an unknown number is rejected | `app/tests/insights/test_numeric_guard.py::test_guard_accepts_facts_numbers_and_rejects_fabricated` |
| `test_rbac_matrix` | Each role can and cannot reach each endpoint | `app/tests/sim/test_sim_edge_cases.py::test_rbac_matrix_and_audit`; `HITL` |
| `test_state_machine` | Only valid transitions; each audited | `app/tests/redistribution_procurement/test_state_machine.py::test_full_lifecycle_audited_and_ledger_reconciles` |
| Playwright `demo-flow.spec` / `rbac.spec` | Demo steps and "a pharmacist cannot approve" in a real browser | `e2e/tests/demo-flow.spec.ts`, `e2e/tests/rbac.spec.ts` (local Playwright suite) |

## 4. Depth features that serve the statement (measured, `DEPTH` and linked docs)

| Depth feature | Serves | Measured | Where |
|---|---|---|---|
| Forecast evaluation (rolling-origin backtest, calibration, model selection) | F1: the "when" can be trusted | 248 series: share beating seasonal-naive 0.871, median MASE 0.889, mean P90 coverage 0.908 | `docs/engines/forecast.md`; `GET /models/metrics`; `DEPTH`; Models page |
| Outbreak signal (scan / CUSUM / EWMA, compared with simulator ground truth) | "Unexpected shortages" | EWMA: precision 0.917, recall 1.0 on 5 simulated outbreaks, lag 3 days, 0.11 false alarms per 30 days (small sample: 5 events) | `docs/engines/signals.md`; `GET /models/metrics`, `GET /signals`; `DEPTH`; Models page |
| Route bundling (pickup-and-delivery vehicle routing) | "Inefficient distribution" | 33 transfers (approved + proposed) in 4 vehicles: 586.4 km and INR 11,755, vs one round trip each (2,611.7 km, INR 56,910): saves 2,025 km (77.5%) and INR 45,155 (79.3%) | `docs/engines/optim.md`; `GET /routing/plan`; `DEPTH`; Trip plan on the Transfers board |
| Decision copilot (read-only tools, numeric guard) | "No effective way to identify this availability" | "Where can Facility A get Medicine X?" -> 3 read-only tools (nearest_availability, get_risk, list_proposals); the answer names B's 67 capsules at 18.4 km and the pending 16-capsule transfer (RULES method, no key) | `docs/engines/copilot.md`; `POST /copilot/ask`; `DEPTH`; Ask MedRelay on every page (Ctrl + /) |
| Uncertainty of the impact (20 demand replications, paired) | "Prevent ... rather than reacting", honestly | Stockout days per 90 days: reactive 635.7, static max-min 29.95, MedRelay **11.7** [p05-p95 6.9-18.1]; MedRelay wins 20/20 replications against both (sign test p = 1.9e-6). Quoted from the depth doc, not re-run by these checks (slow) | `docs/engines/impact.md`; `POST /sim/impact?replications=20`; Impact page, *Show uncertainty* |
| Trust: tamper-evident audit chain, provenance trace, upload validation | "Authorised personnel", "poor visibility" | Audit chain verifies after the B->A lifecycle (5 rows checked); `GET /trace/risk/{id}` returns subject, run, inputs, lineage and method for A x X | `docs/engines/trust.md`; `HITL`, `DEPTH`; Data & trust page, Trace drawer |

## 5. Honest gaps and partials (plan add-ons and limits)

| Item | Status | What exists / why |
|---|---|---|
| Real inventory data ingestion | PARTIAL | CSV upload of stock counts and consumption with a validation report and an explicit apply step (`/uploads/*`, `docs/engines/trust.md`). In the app this is the Uploads tab of the **Data & trust** page (`frontend/src/pages/Data.tsx`): CSV templates, the dry-run report with per-row errors, Apply and the upload history; only the admin role may upload and apply (`upload:manage`), the auditor sees the history and reports. No live integration with a real inventory or HMIS system; the demo runs only on the simulator. The plan says "CSV/Excel": an Excel workbook (`.xlsx`) is not parsed; it must be saved as CSV (comma, semicolon or tab) or as Excel "Unicode Text", which the decoder reads (`services/uploads.py::decode`; found in review round 2). |
| Hindi | PARTIAL | Explanations and the briefing accept `lang=hi` and return Hindi text that passes the numeric guard (`F5`). The UI language switch offers English and Tamil only; Hindi UI strings were cut (plan 0.4, `frontend/src/i18n/index.ts`). |
| In-app messages between facilities on each transfer (plan 3, SHOULD) | GAP | Not built. Coordination happens through the transfer states, the reject / cancel reason, the transfer note PDF and the audit log. |
| Email / WhatsApp notifications | GAP | Cut (plan 0.4). In-app alerts and the daily briefing only. |
| Supplier reliability and late-delivery flags (plan 3, COULD) | GAP | `suppliers.reliability` is stored but not used; the supplier-delay scenario raises the lead time instead (D29). |
| Same-medicine alternatives (different brand or pack; plan 3, COULD) | GAP | Not built. MedRelay never suggests a therapeutic substitution (hard rule 4). |
| "Stop reordering" hint when stock already covers demand (plan 3, row 6, SHOULD) | GAP | Not built (found in review: no such hint in the expiry engine, API or UI). Procurement already skips series whose projected position is above the reorder point, so nothing is bought for them, but the Expiry Radar does not say "stop reordering". |
| Reorder alerts that account for supplier lead time (plan 3, row 7) | PARTIAL | The lead-time-aware reorder need is computed (max-min, row F4) and listed in the Procurement Planner; the alert feed has no REORDER type (its types: stock-out risk, expiry, spike, outbreak, data gap). |
| Warning while an approved transfer waits for dispatch | DEFECT (open) | Found in review. See Section 8. |
| Real-world validation | GAP (by design) | All numbers are simulated outcomes on simulated data. Forecast, risk and impact are validated only against the simulator's own ground truth. |

Limits a judge should know when reading the numbers:

- **Money vs stockouts.** Simulated unit prices are small (Amoxicillin INR 2.20, Amlodipine INR 0.45),
  so expiry INR at risk is tiny (INR 185.8 network-wide) and MedRelay's transport cost in the 90-day
  replay (INR 59,964) is far larger than the waste it avoids (INR 142.6). On this data the case for
  MedRelay is stockout days avoided (635 -> 12, and 30 -> 12 against a well-run static max-min), not rupees.
- **Most of the gain against "reactive" comes from max-min ordering itself**: static max-min already
  reaches 30 stockout days; MedRelay's forecasts and transfers take it to 12. See the ablation in
  `docs/engines/impact.md`.
- **The time machine needs a human at each step.** Approval alone does not move stock: the donor must
  dispatch (demo script step 5). Without approval, proposals expire after 48 simulated hours (D32).
  Worse, an approved transfer that is never dispatched silences the receiver's warning until after the
  stockout day (Section 8).
- **The officer approval threshold (INR 50,000)** is never reached by a seed proposal (the largest is
  INR 416), so the admin-only approval path is exercised by `app/tests/redistribution_procurement/test_api.py::test_rbac`,
  not by these checks.
- **The LLM path is not measured here.** The checks run with no API key (the default deployment). The
  guarded Gemini rewrite is covered with a fake LLM by `app/tests/insights/test_numeric_guard.py`.
- **One seed.** The checks use the default seed (42). Scenario 0 stocks are set exactly; stockout days
  and units at risk come from seeded random demand, so another seed gives slightly different numbers.
  The assertions therefore use the plan's "about" wording as ranges (P50 stockout 3-5 days, units at
  risk within 25% of 40 and 75), not exact values.

## 6. Judge quick-check (5 minutes in the live app)

Every number below is the seed value. If someone else has clicked around, first press **Reset to
Scenario 0** in the Time Machine (admin). Keep the order: the Impact replay and the Audit page depend
on the simulated date and on the database, which the Time Machine and Reset change. (Order corrected
by the independent review: in the first version the Impact and Audit steps came after a Reset and
+7 days, so their numbers and entries could not match.) These steps were checked against the
frontend source strings and routes, not clicked through in a browser.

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
   C -> B (Medicine Z, 18 on Windows, 20 on Linux). (F3, EX)
5. **Expiry Radar**: B x X 43 units (INR 94.6) and C x Z 74 units (INR 33.3), action Transfer. (F2)
6. **Procurement Planner**: Facility A x Medicine X is not on the list because the transfer covers it;
   move the budget slider and see V items funded before E before D. (F4)
7. **Impact** page (admin), **before any time travel**: 90 days, three policies on the same simulated
   demand: stockout days 635 (reactive), 30 (static max-min), 12 (MedRelay), labelled "Simulated
   outcome on simulated data". (row 13) The replay starts at the current simulated date, so after
   step 9 it shows different numbers.
8. **Act as the people involved** (log out, pick a card): **Arun Prakash** (officer) approves the B -> A
   proposal and downloads the transfer note PDF; **Ravi K.** (pharmacist B) dispatches it on the
   Transfers board. A pharmacist has no Approve action (the API answers 403). (row 14)
9. **Time Machine** (log in as admin again): **+7 days**. Facility A never runs out of Medicine X; the
   16 capsules are booked as received on 10 Dec by the simulator. (row 13)
10. **Audit** page (admin): approve (Arun Prakash) -> dispatch and in transit (Ravi K.) -> receive and
    close (booked by the simulator, so no user name). (row 14)
11. **Last, optional: the opposite.** Reset to Scenario 0 and press +7 days without approving: A x X has
    stockout events from 13 Dec, the date predicted in step 3. Reset replaces the whole database with
    the seed, so the approvals and audit entries of steps 8-10 are gone afterwards. (row 13)

No browser? `backend\.venv\Scripts\python.exe scripts\verify_problem_statement.py --only EX,F1,PREVENT`
prints the same evidence from the API in about a minute.

## 7. How this evidence was built

> **Problem-statement coverage.** `docs/PROBLEM-STATEMENT-COVERAGE.md` is a
> traceability matrix from every problem-statement line (plan Section 3) and core feature F1-F5 to
> implementation, UI screen, test and measured seed evidence (20 MET, 1 PARTIAL: real data only via CSV
> upload), with honest gaps and a 5-minute judge quick-check. Executable: 13 checks in
> `backend/app/tests/problem_statement/checks.py`, 14 tests in `test_problem_statement.py` (one per row plus a
> doc-sync test), and `scripts/verify_problem_statement.py`, which builds a fresh seed and prints the matrix
> with PASS/FAIL and evidence (13/13 PASS, 121 s on the loaded laptop). No application code changed.
> Independent adversarial review: 9 more tests in `test_independent_checks.py` (constraints re-derived
> from the primary tables, approved and in-transit transfers in the forecast, quantity edit before
> approval, lead-time-aware warning, idle stock, doc references and headline numbers equal a fresh seed);
> quick-check order corrected; 1 open app defect documented with an `xfail` test (an approved transfer
> that is never dispatched hides the receiver's warning until the stockout day). Review round 2: 3 more
> tests in `test_matrix_claims.py` (approving all 33 proposals moves no shortage or purchase to
> the donors; the budget cap funds a strict V -> E -> D prefix; the lead-time rule fires on seed data),
> `F2` asserts an action for every batch with units at risk, and the "10 batches at risk" wording is
> corrected (10 expire within 90 days, 6 have units at risk).

## 8. Independent adversarial review (9-10 Dec 2026)

An independent review re-ran every measurement on this page and tried to break it. It changed only this
page, `backend/app/tests/problem_statement/test_independent_checks.py` (new) and
`scripts/verify_problem_statement.py` (finding 10); nothing in the app.

**Re-measured.** `scripts/verify_problem_statement.py` on a fresh seed: 13/13 PASS in 75.6 s (seed
13.0 s); every evidence number identical to Sections 3-5. Every file, `file::function` and endpoint
cited on this page exists (now a test).

**Findings and what was done.**

| # | Finding | Severity | Action |
|---|---|---|---|
| 1 | Quick-check (Section 6): the Impact and Audit steps came after "+7 days" and "Reset to Scenario 0". The impact replay starts at the current simulated date, and Reset replaces the database, so the stated 635 / 30 / 12 and the approve -> dispatch -> receive entries could not be seen | High (judge path) | Fixed: steps reordered, Reset moved last, the reason stated |
| 2 | **Open defect (app code).** If the officer approves B -> A and B never dispatches, the forecast counts the 16 capsules as arriving "tomorrow" every day (`app/engines/risk.py`: overdue incoming -> tomorrow). Measured with the time machine: A x X shows **LOW** on 10, 11, 12 and 13 Dec while on hand falls 4 -> 4 -> 2 -> 1 (P(7 days) 0.0 -> 0.33), with no alert; A runs out on 13 Dec (the date predicted on 9 Dec) and the risk turns CRITICAL only when the clock reaches 14 Dec. On this path MedRelay reacts after the stock runs out | High (statement line 13, F1) | Open: a change to the risk engine, not made in this pass. Executable `xfail` test `test_an_undispatched_approval_does_not_silence_the_warning`; reported to the integrator with a fix: stop counting an approved transfer's incoming once its dispatch is overdue (or count it only after dispatch) and raise an alert for approved transfers not dispatched in time |
| 3 | MET rows leaned on plan add-ons that no check executed: the forecast counting approved and in-transit transfers (F1), quantity edit before approval (row 14), the lead-time rule of the warning (row 4), the idle-stock badge (row 2), "A x X is top-ranked" (only printed, not asserted) | Medium | 6 new tests; all pass (numbers in rows 2, 4, 13, 14, F1) |
| 4 | F3's "231 checks re-verified" re-reads the values the engine wrote into its own checklist, so a wrong value would pass | Medium | New test re-derives the hard rules from the batches, routes, medicines and facilities tables: 0 violations |
| 5 | Plan Section 3 add-ons missing from the matrix: "stop reordering" hint (not built), reorder alerts (suggestions only), Scenario lab and idle stock (built, not mentioned) | Medium | Section 5 now lists the GAP and the PARTIAL; rows 2, 6, 7 and 15 updated |
| 6 | "16 units received on 2026-12-10" (row 13) was not measured by any check; true only as the receipt date: the simulator books the receipt when the clock passes 10 Dec (the transfer is still IN_TRANSIT while it is 10 Dec) | Low | Measured by a test; wording corrected |
| 7 | "0 patient columns" is a column-name scan, not a content audit | Low | Wording made precise (row 15) |
| 8 | The plan's Section 13 test names are not in the repo under those names | Low | Section 3.2 maps each to the test that covers it |
| 9 | A few checks pin implementation details rather than the statement: the exact audit action names (`HITL`), 13 facilities (`VIS`), the ribbon found by reading the `AppShell.tsx` source (`SIM`; a real render test exists in `frontend/src/components/layout/AppShell.test.tsx`) | Low | Kept (a test is never weakened); a rename in the app will need these expectations updated |
| 10 | `scripts/verify_problem_statement.py` said it removes its temp files, but every run left a `medrelay-verify-*` folder with the app's `work.db` (308 KB): the app's own SQLite engine still held the file open, and on Windows `rmtree(..., ignore_errors=True)` then fails silently (5 such folders found from earlier runs). The header also printed the configured start date instead of the seed file's own date, and `--only` with an unknown key returned without cleaning up | Low | Fixed: the app engine is disposed before cleanup (measured: no folder left after a run), the header reads the seed file's own sim date and SIM_SEED (read-only), a missing `--seed` file exits 2 with a message |

**Statuses after the review.** Still 20 MET and 1 PARTIAL for the 21 statement lines: each MET row is
asserted by a passing test for the designed workflow. Row 13 is marked "MET (simulation; designed
workflow)" because finding 2 is open. Add-ons: 3 PARTIAL, 6 GAP, 1 open defect.

**Reproduce the review.**

```powershell
cd backend
.venv\Scripts\python.exe -m pytest app/tests/problem_statement/test_independent_checks.py -q -p no:cacheprovider -o addopts="" -rxX
```

Measured at 23:36-23:38 IST on the loaded laptop, first version: 1 xfailed, 7 passed and 1 failed in
81 s (seed build 10.5 s; the xfail time-machine probe 42 s; approved and in-transit transfers 17 s;
the rest under 7 s each). The failure was the reviewer's own endpoint matcher (FastAPI's
`app.routes` hides included routers); it now reads the OpenAPI paths and passes. In the full suite
that session recorded (Section 1) all 9 ran: 8 passed, 1 xfailed; round 2 re-ran them (Section 1).

**Not done by the review.** No browser click-through (the quick-check was checked against the frontend
routes and strings only); the 20-replication impact figures were not re-run; the Gemini path was not
measured; only seed 42 was used.

### 8.1 Review round 2 (10 Dec 2026, 06:00-06:50 IST)

The first review was interrupted before it committed its last doc lines. A third agent resumed it,
kept its work (every claim below was re-checked) and tried to break the matrix again. Changed: this
page, `backend/app/tests/problem_statement/test_matrix_claims.py` (new, 3 tests), one extra
assertion in `checks.py` (`F2`) and one corrected phrase in `test_independent_checks.py`; nothing in
the app.

**Re-measured.** `scripts/verify_problem_statement.py` on a fresh seed (06:04 IST): **13/13 PASS in
73.3 s** (seed built in 22.3 s), exit code 0, and every evidence number on this page was identical
(third independent seed build with the same result). No `medrelay-verify-*` folder was left behind
(listed before and after the run). The one folder dated 10 Dec 00:01 holds a seed and an empty
`copies` folder: a run that was killed with the interrupted session, not a regression of finding 10
(a killed run cannot clean up after itself).

| # | Finding | Severity | Action |
|---|---|---|---|
| 11 | Row 6 said "10 batches at risk in 90 days": 10 is the number of batches that expire within 90 days; only 6 have units at risk (the other 4 are used up before expiry, action NONE). The F2 check never asserted that a batch with units at risk gets an action | Low (wording), Medium (missing assertion) | Wording corrected; `F2` now fails if a batch with units at risk has action NONE (seed: all 6 are TRANSFER); the headline-number test now checks the corrected sentence |
| 12 | Redistribution was never checked from the donors' side. The F4 counterfactual removes only the receivers' cover, and the procurement step does not subtract PROPOSED outflows from donors, so "839 -> 483 units" could have hidden purchases pushed onto donors; each proposal's donor check also sees one transfer at a time | Medium | New test approves all 33 proposals together and recomputes: every approval passes the live re-check, none of the 17 donor x medicine pairs becomes at risk, no receiver stays CRITICAL or HIGH, and purchases stay at 483 units (donors 0). The claim holds; row 8 now states it |
| 13 | Plan add-on F4 (S) "budget cap with VED/ABC priority" was asserted only as a sort order | Low | New test: a budget of 30%, 60% or 90% of the requirement funds a strict prefix of the priority list, within budget, V before E before D |
| 14 | Row 4's lead-time rule was tested only by calling `risk_level` with made-up numbers | Low | New test finds it on seed data (PHC-01 x MGS50, P(7 days) 0.48, CRITICAL by the lead-time rule) and re-derives on hand + arrivals within the lead time from the tables |
| 15 | Plan row 5 promises "CSV/Excel" upload; an `.xlsx` workbook is not parsed | Low | Stated in Section 5 (the existing PARTIAL row); no status change |
| 16 | Section 1 carried a full-suite result written by the interrupted session, with no log | Low (process) | Labelled as such; the suite was re-run in round 2 (Section 1) |
| 2 | Open defect (approved, never dispatched) | High | Still open: `test_an_undispatched_approval_does_not_silence_the_warning` still xfails in round 2 (re-confirmed in the runs of Section 1) |

**Checked and found correct (no change).** The F4 counterfactual is valid: `procurement.run_step`
deletes the run's own suggestions before it writes new ones, so "without transfers" is not added on
top of "with". The 21 matrix rows match plan Section 3 row by row (13 statement lines, F1-F5, the
example table, authorised personnel, simulated data); every plan add-on is either asserted by this
package, listed in Section 5, or covered by an existing test outside it (upload rules:
`app/tests/audit_trust/test_uploads.py`; all five expiry actions: `app/tests/forecast_risk_expiry/test_expiry_surplus.py`;
the UI-only network map and role-aware navigation, grouped See / Predict / Act / Learn in `Sidebar.tsx`:
`frontend/src/components/NetworkMap.test.tsx` and `frontend/src/components/layout/AppShell.test.tsx`,
which this review did not run). The copilot answer quoted in Section 4 was read in full (the verify
script prints only its first 160 characters): it names B's 67 capsules at 18.4 km (37 min) and the
pending 16-capsule transfer.

**Still not done.** No browser click-through; the 20-replication impact run and the Gemini path were
not measured; only seed 42.
