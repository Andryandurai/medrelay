# Decisions

| # | Decision | Why |
|---|---|---|
| D1 | Project lives in `C:\Users\Andry\Projects\medrelay` (plan 1.1); moved from F: (exFAT) at 12:45. | NTFS: git ownership checks and reliable venv/node tooling. |
| D2 | Forecasting uses in-house numpy implementations (Croston-SBA, TSB, Holt-Winters/ETS with weekly seasonality, seasonal-naïve baseline) instead of `statsforecast`. | Plan 6.1 fallback: avoids numba compile / first-run delays in the Cloud Run build; everything is pre-computed at image build anyway. |
| D3 | Pinned deps via `uv pip compile` → `backend/requirements.txt` + `requirements-dev.txt` (pyproject holds tool config). | Reproducible installs on Windows and in the container. |
| D4 | One table `transfer_proposals` holds both proposals and the transfers they become (status lifecycle of plan 4.2, plus SUPERSEDED for engine proposals replaced by a newer run). | One id from proposal to receipt; simpler API and audit. |
| D5 | The district warehouse is not a donor/receiver in redistribution; it replenishes facilities (lead time `facility_lead_time_days`, default 7) and is replenished by suppliers (`lead_times`). | Keeps Scenario 0 transfers between facilities, matching the problem statement. |
| D6 | Scenario 0 maps Facilities A/B/C to the District HQ Hospital, one CHC and one PHC (`facilities.scenario_label`) and Medicines X/Y/Z to three catalogue medicines (`medicines.scenario_label`), labelled "Medicine X · <generic>". | Judges see their table, while data stays realistic. |
| D7 | Forecast input = `qty_issued + unmet_qty` (recorded demand), so stockout days don't bias demand down. | Censored-demand correction. |
| D8 | Multi-agent build: foundation contract first, then parallel slices with disjoint file ownership in one working tree (no worktrees: venv/node_modules are untracked). | Speed under the deadline without merge conflicts. |
