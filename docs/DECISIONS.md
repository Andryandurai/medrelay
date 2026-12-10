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

## Wave 1 decisions (agents, 12:55–13:50)

### Simulation (plan 5.3 assumptions — all simulated)
| # | Decision |
|---|---|
| D9 | Network: 13 fictional facilities in "Kaveri Valley District (simulated)": warehouse WH-01; DH-01 Jasmine Hill District HQ Hospital = **A**; CHC-01 Kingfisher Bend CHC = **B**; PHC-01 Lotus Pond PHC = **C** (A, B, C within 25 km). Cold chain at WH, DH, CHCs, PHC-02 and PHC-07. Routes = haversine × 1.3 at 30 km/h; cost ₹300 + ₹18/km. |
| D10 | Catalogue: 20 NLEM 2022 medicines; X = Amoxicillin 500 mg, Y = Metformin 500 mg, Z = Amlodipine 5 mg. 13 items verified against the NLEM 2022 PDF text (`catalogue.NLEM_VERIFIED`); 7 from best knowledge (ceftriaxone, zinc, amlodipine, insulin, magnesium sulphate, salbutamol, cetirizine). Iron-folic acid 45 mg + 400 mcg was deleted in NLEM 2022 → swapped for ferrous salts 60 mg (8.1). |
| D11 | Demand: negative binomial; mean = base rate by facility type × size × weekday (PHC Sunday ≈ 0.4) × season × outbreak; dispersion k = 12 / 8 / 5 (DH / CHC / PHC). Season: fever group peaks 1.45 in Nov (Oct–Dec), diarrhoea group peaks 1.5 in May (Apr–Jun), ORS both; chronic/maternal/general flat. |
| D12 | Outbreak ground truth: 4 historical clusters (PHC + 2 nearest PHCs, +150 % for 10 days) plus one recent diarrhoea outbreak 4–13 Nov 2026 at PHC-03/02/05 (the only PHC triangle within 15 km). |
| D13 | Replenishment: facilities order monthly (staggered) up to 45 days of recent demand, arriving after 7 days; warehouse reviews weekly from suppliers (Normal(mean + delay, sd), ≥ 3 days). Deliberate imbalances: CHC-02 and PHC-07 over-stock 5 medicines to 100 days; 8 random series get a bulk lot expiring 20–80 days after today. |
| D14 | Scenario 0: the 9 series use a low-noise generator at the plan rates; exact stocks set by ADJUSTMENT rows ("Scenario 0 stock count"); B×X expires in 30 days, C×Z in 45 days; other facilities hold ~16 days of X/Y/Z. |
| D15 | Scenario lab: fever_outbreak at PHC-03/02/05 for 10 days (signal appears after ~2 simulated days); supplier_delay +14 days for Riverstone Pharma Supply (anti-infectives incl. X); flood closes CHC-01↔PHC-07 and DH-01↔PHC-08 and triples A↔B travel time; cold_chain_failure at CHC-02; data_gap freezes PHC-05 for 5 days. |
| D16 | Determinism: all randomness from `rng_for(SIM_SEED, stage, date)`; identical seeds give identical totals (tested). Route `cold_chain_ok` depends on direction and the receiving facility. |

### Engines
| # | Decision |
|---|---|
| D17 | Forecast smoothing parameters chosen per series from a small grid by one-step SSE (no scipy.optimize). Trailing data gaps filled with the last-28-day mean and flagged low-confidence. |
| D18 | Expiry action order: WRITE_OFF > TRANSFER > USE_FIRST > RETURN (> 90 days left) > NONE; WRITE_OFF under the minimum shelf days only when units are at risk. |
| D19 | Surplus never exceeds on_hand − safety stock − reserved; risk and surplus subtract APPROVED-but-not-dispatched outgoing transfers (RiskRow.on_hand is net of them). |
| D20 | Spike rule tightened beyond the plan wording to cut false alarms (min excess max(3 units, 50 % of mean); z > 3 must also beat the trailing 28-day max). Outbreak = ≥ 3 facilities within 15 km of the cluster centroid spiking on the fever or diarrhoea group in 5 days. |
| D21 | Redistribution: transit days = max(1, ceil(minutes/1440)); receiver buffer = 2 days of P50; effective min shelf = max(medicine, global); dispatch re-checks the hard rules (donor safety stock, shelf life, usable before expiry, cold chain, route). |
| D22 | Procurement follows plan 6.6 literally; budget funds strictly V → E → D then ABC and stops at the first item that does not fit. Old un-ordered suggestions are replaced each run. |
| D23 | Pharmacists asking for out-of-scope items get 404 (proposals, explanations) or 403 (explicit facility_id on risks/expiry/forecasts/facilities). |

### Insights and frontend
| # | Decision |
|---|---|
| D24 | Template text is rendered fresh per request; only accepted Gemini rewrites are cached (by facts_hash). The briefing rewrites only its headline with the LLM. Guard false positives fall back to the always-safe template. |
| D25 | Alert severities: expiry HIGH ≤ 7 days else MEDIUM; outbreak HIGH; spike and stale data MEDIUM. Caps: 60 stock-out and 30 expiry alerts per run. Read alerts are kept and marked `cleared`. |
| D26 | KPI "critical medicines" counts CRITICAL facility × medicine rows. |
| D27 | Frontend: page strings live in per-area i18n bundles merged at runtime; charts use one unit per chart (no dual axes); query cache cleared on user switch; crash screens keep the SIMULATED DATA ribbon. |

## Integration decisions (18:31–19:10)
| # | Decision |
|---|---|
| D28 | Impact simulator replays N days (default 90) in memory from the current DB state with identical seeded demand for all three policies; MedRelay transfer horizon = 7 days (the facility lead time), measured on the seed: 12 stock-out days / 84 trips vs 28 / 219 at 14 days. Cached by run id + state fingerprint + days. |
| D29 | Supplier delay: a facility's lead time = `facility_lead_time_days` + the medicine supplier's `delay_days`, so the scenario raises facility risk and changes procurement. |
| D30 | Cold-chain failure: cold-chain stock at a facility whose fridge is offline is fully shareable (surplus reason `COLD_CHAIN`) and weighted 10× an unmet unit in the optimiser; evacuation still respects "receiver not flooded", so stock no receiver can use stays and counts as waste. |
| D31 | "Reset demo" restores the seed in place with SQLite's online backup API (falls back to replacing the file), because Windows refuses to delete a DB file another request still has open (WinError 32). |
| D32 | The time machine applies only the network's routine monthly replenishment; MedRelay proposals and POs need human approval. Advancing without approving therefore shows new risks accumulating (seed: 8 CRITICAL → 20 after 7 idle days, 17 stock-out facility-days); approving the demo transfers removes A×X from CRITICAL. This is intended (human in the loop). |
| D33 | `PUT /settings` validates every value against a RANGES table (422, nothing saved on error). |

## Depth wave decisions (20:45)
| # | Decision |
|---|---|
| D34 | Depth packages run in isolated git worktrees (`medrelay-depth/<pkg>`, branches `depth/<pkg>`) so they cannot disturb the concurrent UI wave and its browser tests; merged into `main` after independent review. |
| D35 | Depth data lives in NEW tables only (no new columns on existing tables), so existing SQLite files keep working: startup `create_all` adds missing tables. |

## Code-quality decisions (10 Dec)
| # | Decision |
|---|---|
| D36 | Backend tests are organised by domain (`forecast_risk_expiry`, `redistribution_procurement`, `copilot`, `security`, `api_contract_rbac`, ...) instead of by build phase; files were renamed one to one, so every test id maps to its old one and the collected set is unchanged apart from new tests. |
| D37 | Docs are split into `docs/engines/` (how each engine works and what it measured) and `docs/evaluation/` (evidence per judging area), with `ARCHITECTURE.md` and `CONTRIBUTING.md` at the root. |
| D38 | Frontend lint is ESLint 9 with typescript-eslint, react-hooks (the two classic rules) and jsx-a11y (recommended), at zero warnings. ESLint stays on 9 because eslint-plugin-jsx-a11y 6.10 supports ESLint up to 9. The existing hook-dependency suppressions stay, because changing a dependency array changes effect timing. |
| D39 | Prettier formats the frontend and the e2e specs with `endOfLine: "auto"`: git stores LF (`.gitattributes`), while Windows working trees may hold CRLF. |
| D40 | Python is formatted with `ruff format` (120 columns, double quotes); the formatting commit was verified to leave the AST of every file unchanged (docstrings aside). |
| D41 | Enforced gates: ruff C901 (complexity at most 15) and D100/D101/D104 (module, class and package docstrings, google convention). `sim/history.py::generate` keeps a reasoned `noqa: C901`: one RNG stream drives all 365 simulated days, so a split would have to keep every draw in order. Method and function docstrings (D102/D103) are not enforced yet. |
| D42 | The copilot and explanation logic moved out of the package `__init__` modules into `copilot/service.py` and `explain/service.py` (the packages re-export the public names), and functions above the complexity cap were split into helpers. Engine outputs (15 digests), simulator tables and 24 API bodies were compared before and after the refactor and are identical. |
| D43 | Accessibility is checked automatically with axe-core in the Playwright suite (`e2e/tests/a11y.spec.ts`): every route, two roles, light and dark, English and Tamil, zero WCAG 2.0/2.1/2.2 A and AA violations. It runs locally with the other end-to-end tests, because they drive the installed Microsoft Edge. |
