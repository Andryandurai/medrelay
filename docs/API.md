# MedRelay API contract (`/api/v1`)

The contract between the backend and the frontend, organised by domain. Shapes are TypeScript-style. The served
OpenAPI schema is at `/api/v1/openapi.json`, with interactive documentation at `/api/v1/docs`; the engine write-ups
in [`docs/engines/`](engines/) show full request and response examples.

- **Format.** All responses are JSON unless noted. Dates are ISO `YYYY-MM-DD` **simulated** dates; money is INR
  (simulated). Every number shown in the UI comes from these endpoints (no hard-coding).
- **Auth.** `Authorization: Bearer <token>` from `POST /auth/login`. A demo account's token is refused with 401
  ("Demo accounts are disabled") once `DEMO_MODE` is off.
- **Errors.** `{ "detail": string }` with 401 (not signed in), 403 (forbidden), 404, 409 (invalid state transition or
  failed constraint; a transfer action that lost a race with another one; a simulation write while another one
  runs), 413 (request body above 3 MB), 422 (validation, including ids outside 1..2^63-1, quantities, text lengths
  and list limits above their bounds, and non-finite numbers) and 429 (too many failed sign-ins, or more than 30
  copilot questions per user and minute, with `Retry-After`). Unhandled errors return 500
  `{"detail": "Internal error"}` without internals.
- **OpenAPI.** Every operation has a unique id; `HEAD /health` answers like `GET` but is not listed in the schema.
- **Roles.** `ADMIN | OFFICER | PHARMACIST | WAREHOUSE | AUDITOR`. Permission strings come from
  `/auth/me.permissions` (see `backend/app/core/rbac.py`): `proposal:approve`, `proposal:approve_any`,
  `proposal:reject`, `proposal:edit`, `proposal:create`, `transfer:dispatch`, `transfer:receive`,
  `procurement:manage`, `engine:recompute`, `sim:control`, `impact:run`, `audit:read`, `settings:manage`,
  `briefing:read`, `upload:manage`, `medicine:edit`. A row that names no permission and no role is open to every
  signed-in role, within the scope below.
- **Scope.** A PHARMACIST sees only their own facility in full: lists are filtered to it, and proposals and transfers
  only where they are donor or receiver. An explicit other `facility_id` returns 403 (on `GET /proposals` and `GET /transfers` it narrows the list to the
  transfers between the two facilities instead); an out-of-scope proposal,
  explanation or PO PDF returns 404. Other roles see the whole network.

```ts
type Level = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
type FacilityRef = { id: number; code: string; name: string; label: string | null }; // label "A"/"B"/"C"
type MedicineRef = { id: number; code: string; name: string; display_name: string;   // display_name e.g. "Medicine X · Amoxicillin 500 mg"
                     label: string | null; ved_class: "V"|"E"|"D"; cold_chain: boolean; unit: string };
```

## Auth, settings and service status
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/health` | (public) | `{status:"ok", version, sim_date, demo_mode, llm_enabled, routers:string[], routers_failed:{}}`; `routers_failed` maps a router to its exception type name |
| POST | `/auth/login` | (public) `{email, password}` | `{access_token, token_type:"bearer", user: User}`; 403 for a demo account when `DEMO_MODE=false`; 429 + `Retry-After` after repeated failures |
| GET | `/auth/me` | | `User` |
| GET | `/auth/demo-accounts` | (public, DEMO_MODE only) | `{email,name,role,title,description,facility_name,password,available}[]`; 404 when `DEMO_MODE=false` |
| GET | `/settings` | | `{params: Record<string,number>, defaults: Record<string,number>}` |
| PUT | `/settings` | perm `settings:manage`, partial params | same as GET; 422 with `detail: "Invalid settings: <key> must be between A and B (got X); ..."` for unknown keys, non-numbers or out-of-range values (ranges in `backend/app/api/v1/settings.py` RANGES); nothing is saved on error |

```ts
type User = { id; email; name; title; role; facility_id: number|null; facility_name: string|null;
              facility_label: string|null; scope: "NETWORK"|"FACILITY"; permissions: string[] };
```

## Network, stock and availability
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/facilities` | | `FacilitySummary[]` |
| GET | `/facilities/{id}` | | `FacilitySummary & {inventory: InventoryRow[]}`; pharmacists get 403 for any other id, so the answer does not reveal which ids exist |
| GET | `/medicines` | | `Medicine[]` |
| PATCH | `/medicines/{id}` | perm `medicine:edit`, `{ved_class}` | `Medicine` |
| GET | `/inventory?facility_id=&medicine_id=` | | `InventoryRow[]` |
| GET | `/availability?medicine_id=&near_facility_id=` | | `AvailabilityRow[]` sorted by travel time |

```ts
type FacilitySummary = FacilityRef & { type: "WAREHOUSE"|"DISTRICT_HOSPITAL"|"CHC"|"PHC"; block: string|null;
  lat: number; lon: number; has_cold_chain: boolean; fridge_online: boolean;
  last_data_update: string|null; freshness_days: number|null; freshness: "OK"|"STALE";
  risk_counts: Record<Level, number>; worst_level: Level|null; value_at_risk_inr: number;
  storage_capacity };   // storage_capacity: extra field, ignored safely by the UI
type Medicine = MedicineRef & { generic_name; strength; dosage_form; nlem_section; level; abc_class;
  unit_cost_inr: number; pack_size: number; min_remaining_shelf_days: number; therapeutic_group: string };
type InventoryRow = { facility: FacilityRef; medicine: MedicineRef; on_hand: number;
  batches: {id; lot_no; expiry_date; qty_on_hand; days_to_expiry}[];
  daily_p50: number|null; days_of_cover: number|null; lead_time_days: number;
  risk_level: Level|null; idle: boolean };
type AvailabilityRow = { facility: FacilityRef; shareable_units: number; on_hand: number;
  distance_km: number; travel_minutes: number; earliest_expiry: string|null; cold_chain_ok: boolean;
  route_available };   // route_available: extra field; a surplus row's reason may be COLD_CHAIN (fridge offline)
```

## Engine runs, forecast and risk
| Method | Path | Body / query | Response |
|---|---|---|---|
| POST | `/engine/recompute` | perm `engine:recompute` | `EngineRun`; 409 while another simulation write runs |
| GET | `/engine/runs?limit=20` | | `EngineRun[]` |
| GET | `/forecasts/{facility_id}/{medicine_id}` | `history_days=120` | `ForecastOut` |
| GET | `/risks` | `level=&facility_id=&medicine_id=&limit=`; `level` accepts a comma list (e.g. `CRITICAL,HIGH`) | `RiskRow[]` sorted by `sort_score` desc |
| GET | `/models/metrics` | | `ModelsOut` (extended with the forecast evaluation: see `docs/engines/forecast.md`) |
| GET | `/models/backtest/{facility_id}/{medicine_id}` | | rolling-origin backtest of one series: every candidate model's scores and the chosen model |
| GET | `/models/eval` | `facility_id=&medicine_id=&limit=` | per-series forecast evaluation (pinball loss, CRPS, calibration), paged with `total` |
| GET | `/signals` | `kind=&since=&limit=200` (kind `SPIKE` or `OUTBREAK`) | the demand-spike and outbreak signals of the latest run (`docs/engines/signals.md`) |
| GET | `/signals/eval` | | the outbreak detectors scored on the simulated ground truth (precision, recall, F1) and the selected method |

```ts
type EngineRun = { id: string; sim_date; trigger; status: "RUNNING"|"OK"|"PARTIAL"|"FAILED";
                   started_at; finished_at; duration_ms; engine_version;
                   steps: {name; status:"ok"|"error"|"skipped"; ms; summary: object; error: string|null}[] };
type RiskRow = { id: number; run_id: string; facility: FacilityRef; medicine: MedicineRef;
  on_hand: number; incoming_qty: number; daily_p50: number; days_of_cover: number|null; lead_time_days: number;
  p_stockout_7d: number; p_stockout_14d: number; p_stockout_30d: number;
  days_p10: number|null; days_p50: number|null; days_p90: number|null;   // null = no stockout within 60 days
  stockout_date_p50: string|null; level: Level; sort_score: number };
  // on_hand and days_of_cover are net of APPROVED, not-yet-dispatched outgoing transfers
type ForecastOut = { facility: FacilityRef; medicine: MedicineRef; run_id: string; sim_date: string;
  history: {date; qty_issued; demand_recorded; stockout: boolean}[];
  forecast: {date; p10; p50; p90}[];                       // next 60 days
  projected_stock: {date; p10; p50; p90}[];                // stock level paths (P50 line + band)
  incoming: {date; qty; source}[];
  risk: RiskRow|null;
  model: {name; demand_class; adi; cv2; mase; wape; p90_coverage; beats_naive; trend_pct; seasonal_factor; low_confidence} | null;
  batches: {id; lot_no; expiry_date; qty_on_hand; days_to_expiry; expected_consumed_before_expiry; units_at_risk; action}[] };
  // run_id, model and risk are null before the first engine run; a batch expiring more than 365 days out has
  // null expected_consumed_before_expiry, units_at_risk and action (no FEFO projection)
type ModelsOut = { run_id; n_series; share_beating_naive; median_mase; mean_wape; mean_p90_coverage;
  by_class: Record<string, {n; median_mase; share_beating_naive}>;
  series: {facility: FacilityRef; medicine: MedicineRef; demand_class; model; mase; wape; p90_coverage; beats_naive}[];
  spike_eval: {precision: number|null; recall: number|null; n_events: number; n_signals: number} | null;
  signals: {kind:"SPIKE"|"OUTBREAK"; facility: FacilityRef|null; medicine: MedicineRef|null; therapeutic_group; date; score; details}[] };
```

## Expiry
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/expiry` | `horizon=90&facility_id=&medicine_id=` | `ExpiryOut` |

```ts
type ExpiryRow = { id; batch_id; lot_no; facility: FacilityRef; medicine: MedicineRef; expiry_date; days_to_expiry;
  qty_on_hand; expected_consumed_before_expiry: number; units_at_risk: number; value_at_risk_inr: number;
  action: "NONE"|"USE_FIRST"|"TRANSFER"|"RETURN"|"WRITE_OFF"; expiry_week: string };   // ISO Monday of expiry week
type ExpiryOut = { horizon_days; total_units_at_risk; total_value_at_risk_inr; value_at_risk_30d_inr; items: ExpiryRow[] };
```

## Redistribution and transfers
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/proposals` | `status=&medicine_id=&facility_id=&limit=500` (status may be a comma list; without it, SUPERSEDED is left out) | `Proposal[]` |
| GET | `/proposals/solver-stats` | roles ADMIN, OFFICER, WAREHOUSE, AUDITOR | per-medicine CP-SAT statistics of the latest run (model size, time, status, gap, objective terms, greedy objective on the same instance) |
| GET | `/proposals/{id}` | | `Proposal` plus `alternatives` |
| GET | `/proposals/{id}/alternatives` | | the other donors the optimiser considered, each with the binding reason it was not chosen (`docs/engines/optim.md`) |
| GET | `/proposals/{id}/check?qty=` | live re-check without saving | `{checks: Check[], all_passed: boolean}` |
| PATCH | `/proposals/{id}` | perm `proposal:edit`; `{qty}` | `Proposal` (checks recomputed; 409 if any check fails) |
| POST | `/proposals/{id}/approve` | perm `proposal:approve` (officer only ≤ threshold, else `proposal:approve_any`) | `Proposal` (409 if a check fails now) |
| POST | `/proposals/{id}/reject` | perm `proposal:reject`; `{reason}` (required) | `Proposal` |
| POST | `/proposals` | perm `proposal:create`; `{medicine_id, from_facility_id, to_facility_id, qty}` | `Proposal` (source USER) |
| GET | `/transfers` | `status=&medicine_id=&facility_id=` (without status: APPROVED, DISPATCHED, IN_TRANSIT, RECEIVED, CLOSED) | `Proposal[]` |
| POST | `/transfers/{id}/dispatch` | perm `transfer:dispatch` (pharmacist/warehouse: own donor facility only) | `Proposal` |
| POST | `/transfers/{id}/receive` | perm `transfer:receive` (own receiving facility only); `{received_qty?}` | `Proposal` |
| POST | `/transfers/{id}/cancel` | approver (`proposal:reject`) or the requester; `{reason}` (required) | `Proposal` with status CANCELLED (409 unless PROPOSED or APPROVED) |
| GET | `/transfers/{id}/note.pdf` | | `application/pdf` |
| GET | `/routing/plan` | `include_proposed=false`; roles ADMIN, OFFICER, WAREHOUSE | multi-stop vehicle routes for the approved transfers (OR-Tools pickup and delivery), with the savings against one trip per transfer |

```ts
type Check = { key: string; label: string; passed: boolean; detail: string; values: Record<string, number|string|boolean> };
type ProposalStatus = "PROPOSED"|"APPROVED"|"DISPATCHED"|"IN_TRANSIT"|"RECEIVED"|"CLOSED"|"REJECTED"|"CANCELLED"|"EXPIRED_PROPOSAL"|"SUPERSEDED";
type Proposal = { id; run_id: string|null; medicine: MedicineRef; from_facility: FacilityRef & {lat; lon}; to_facility: FacilityRef & {lat; lon};
  batch: {id; lot_no; expiry_date; days_to_expiry} | null; qty: number; packs: number; status: ProposalStatus;   // packs = qty / pack_size, 1 decimal
  score: number; value_inr: number; waste_avoided_inr: number; shortfall_covered_units: number;
  distance_km: number; travel_minutes: number; constraint_checks: Check[]; all_passed: boolean;
  solver: "CP-SAT"|"GREEDY"|"USER"|null; source: "ENGINE"|"USER"; receiver_level: Level|null;
  requires_admin: boolean;  // value_inr > officer threshold
  created_by_name: string|null; approved_by_name: string|null; reason: string|null;
  created_sim_date; approved_sim_date; dispatched_sim_date; eta_sim_date; received_sim_date; received_qty: number|null; mismatch: boolean;
  allowed_actions: ("approve"|"reject"|"edit"|"dispatch"|"receive")[] };   // for the CURRENT user
```

## Procurement
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/procurement/suggestions` | `budget_inr=&facility_id=` | `ProcurementOut` |
| POST | `/procurement/po` | perm `procurement:manage`; `{suggestion_ids: number[], budget_inr?}` | `PurchaseOrderOut` |
| GET | `/procurement/pos` | | `PurchaseOrderOut[]` |
| GET | `/procurement/po/{id}.pdf` | | `application/pdf` |

```ts
type ProcurementOut = { budget_inr: number; total_required_inr: number; funded_inr: number; unfunded_inr: number;
  items: { id; facility: FacilityRef; medicine: MedicineRef; qty; packs; reorder_point; max_level; safety_stock;
           projected_position; mean_daily; lead_time_days; value_inr; priority; abc_class; risk_level: Level|null;
           transfer_covered_qty: number; budget_ok: boolean; status: "SUGGESTED"|"IN_PO" }[] };
type PurchaseOrderOut = { id; po_number; status; created_sim_date; created_by_name; budget_inr; total_inr;
  lines: {facility: FacilityRef; medicine: MedicineRef; qty; packs; value_inr}[]; pdf_url: string };
```

## Explanations, briefing and alerts
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/explanations/{subject_type}/{subject_id}` | `lang=` `en`, `ta` or `hi`; subject_type `risk`, `proposal`, `expiry` or `suggestion` (ids from the lists above) | `ExplanationOut` |
| GET | `/briefing` | `lang=` ; perm `briefing:read` | `BriefingOut` |
| GET | `/alerts` | `unread_only=false&limit=50` | `AlertOut[]` |
| POST | `/alerts/{id}/read` | | `AlertOut` |
| GET | `/dashboard/summary` | | `DashboardOut` |
| GET | `/trace/{subject_type}/{subject_id}` | subject_type `risk`, `proposal`, `expiry`, `suggestion` or `forecast` | provenance of a number: the engine run, its inputs, the parameters as they were at that run, the lineage and the explanation method (`docs/engines/trust.md`) |
| GET | `/methodology` | | "How it works" for every engine, with the numbers of the latest run |

```ts
type ExplanationOut = { subject_type; subject_id; run_id; lang; text: string; method: "TEMPLATE"|"LLM";
  headline: string; drivers: {key; label; value: string; tone: "risk"|"good"|"neutral"}[];
  affected_facilities: FacilityRef[]; recommended_actions: {type; label; target_id: string|null}[];   // types include FIND_STOCK (target = medicine id) and OPEN_FORECAST
  facts: object };   // facts toggle in the UI shows this raw object
type BriefingOut = { sim_date; run_id; lang; method: "TEMPLATE"|"LLM"; headline: string;
  items: {rank; severity: Level; title; text; facility: FacilityRef|null; medicine: MedicineRef|null;
          action: {type: "OPEN_PROPOSAL"|"OPEN_RISK"|"OPEN_EXPIRY"|"OPEN_PROCUREMENT"; id: string|null; label: string}}[] };
type AlertOut = { id; type; severity; facility: FacilityRef|null; medicine: MedicineRef|null; message: string;
  subject_type; subject_id; created_sim_date; read: boolean;
  message_key; params };   // extra fields (params may include `cleared`), ignored safely by the UI
type DashboardOut = { sim_date; run_id; kpis: { facilities_at_risk: number; critical_medicines: number;
  expiry_value_30d_inr: number; pending_approvals: number; units_at_risk_30d: number; in_transit: number };
  activity: {ts; sim_date; kind: "ENGINE"|"AUDIT"; text: string}[] };
```

## Copilot
| Method | Path | Body / query | Response |
|---|---|---|---|
| POST | `/copilot/ask` | `{question, lang}` (lang `en` or `ta`); 429 + `Retry-After` above 30 questions per user and minute | the answer text with its method (`RULES` or `LLM`), cards, suggestions and the tools used, each scoped to the caller's role and facility (`docs/engines/copilot.md`) |
| GET | `/copilot/examples` | `lang=en` | example questions, static and from the caller's data |

## Simulation, what-if and impact
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/sim/state` | | `SimStateOut` |
| POST | `/sim/advance?days=1` | perm `sim:control`; days 1..30 | `{state: SimStateOut, run: EngineRun, events: SimEvent[]}`; 409 while another simulation write runs |
| POST | `/sim/scenarios/{key}?active=true` | perm `sim:control` | `{state: SimStateOut, run: EngineRun}`; 409 while another simulation write runs |
| POST | `/sim/reset` | perm `sim:control`; demo mode only (404 otherwise) | `SimStateOut` (re-copies seed DB: Scenario 0 state); 409 without a seed DB or while another simulation write runs |
| POST | `/sim/impact` | perm `impact:run`; `days=90` (7..180), `replications=`, `sensitivity=` | `ImpactOut` |
| GET | `/whatif/risk` | `facility_id=&medicine_id=&demand_mult=&lead_time_days=&on_hand_delta=&incoming_delta=` | the stockout risk of one series recomputed under the changed inputs, next to the baseline (`docs/engines/impact.md`) |

```ts
type SimStateOut = { current_sim_date: string; seed: number; scenario0_loaded: boolean;
  active_scenarios: string[]; latest_run_id: string|null; demo_mode: boolean; llm_enabled: boolean;
  scenarios: {key; name; description; active: boolean}[] };   // keys: fever_outbreak, supplier_delay, flood, cold_chain_failure, data_gap
type SimEvent = { date: string; type: string; message: string };  // e.g. STOCKOUT, RECEIPT, EXPIRY_WRITEOFF, TRANSFER_RECEIVED
type ImpactOut = { days; seed; label: "Simulated outcome on simulated data"; start_date?; end_date?; notes?;
  policies: {key: "REACTIVE"|"STATIC_MAXMIN"|"MEDRELAY"; name;
    kpis: {stockout_days; unmet_units; units_expired; value_wasted_inr; transfers; transport_cost_inr; service_level};
    details?: {demand_units; units_transferred; trips; solvers}; series?: {date; stockout_series_count; stock_value_inr}[]}[] };
  // with replications or sensitivity: also uncertainty intervals, paired differences, sensitivity and cost_effectiveness
```

## Data trust, uploads and audit
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/audit` | `entity=&entity_id=&user_id=&limit=200`; perm `audit:read` | `AuditOut[]` |
| GET | `/audit/verify` | perm `audit:read`; optional receipt `head_id=&head_hash=&mac=` (all three or none) | every hash of the chain recomputed (new rows are chained first): intact, or where it breaks; with a receipt, the head is also checked against it |
| POST | `/audit/checkpoint` | perm `audit:read` | an HMAC-signed checkpoint receipt of the chain head, to be kept outside the system |
| GET | `/audit/chain/{audit_id}` | perm `audit:read` | one chain entry: the canonical payload, the stored and recomputed hashes, and whether they match |
| GET | `/uploads/templates/{kind}` | kind `stock_count` or `consumption` | `text/csv` template (header and 2 example rows from the current data) |
| POST | `/uploads/{kind}` | perm `upload:manage`; multipart `file` (CSV, at most 2 MB and 5,000 rows) | validation report; nothing is applied |
| POST | `/uploads/{upload_id}/apply` | perm `upload:manage`; `recompute=false` | applies a validated upload with zero errors as ledger adjustments |
| GET | `/uploads` | `limit=50&kind=`; needs `upload:manage` or `audit:read` | upload history, newest first |
| GET | `/uploads/{upload_id}` | needs `upload:manage` or `audit:read` | the full report, with per-row errors and warnings |
| GET | `/uploads/evaluation` | `per_rule=20&clean_rows=200`; needs `upload:manage` or `audit:read` | error-injection evaluation of the validator on the current data |
| GET | `/quality/issues` | `severity=&facility_id=&kind=&limit=` | data-quality issues of the latest run |
| GET | `/quality/summary` | | data-quality issue counts by kind and severity, and a trust score per facility with its formula |

```ts
type AuditOut = { id; ts; sim_date; user_id; user_name: string|null; action; entity; entity_id; before; after; reason };
```
