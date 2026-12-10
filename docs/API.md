# MedRelay API contract (`/api/v1`)

The shared contract between backend slices and the frontend. Shapes are TypeScript-style.
All responses are JSON unless noted. Auth: `Authorization: Bearer <token>` from `/auth/login`.
Errors: `{ "detail": string }` with 401 (not logged in), 403 (forbidden), 404, 409 (invalid state
transition / failed constraint), 422 (validation). Dates are ISO `YYYY-MM-DD` **simulated** dates.
Money is INR (simulated). Every number shown in the UI must come from these endpoints (no hard-coding).

Roles: `ADMIN | OFFICER | PHARMACIST | WAREHOUSE | AUDITOR`. Permission strings come from
`/auth/me.permissions` (see `backend/app/core/rbac.py`): `proposal:approve`, `proposal:approve_any`,
`proposal:reject`, `proposal:edit`, `proposal:create`, `transfer:dispatch`, `transfer:receive`,
`procurement:manage`, `engine:recompute`, `sim:control`, `impact:run`, `audit:read`,
`settings:manage`, `briefing:read`, `medicine:edit`.
Scope: PHARMACIST sees only their own facility in full (lists filtered to it; proposals/transfers
where they are donor or receiver); other roles see the whole network.

```ts
type Level = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
type FacilityRef = { id: number; code: string; name: string; label: string | null }; // label "A"/"B"/"C"
type MedicineRef = { id: number; code: string; name: string; display_name: string;   // display_name e.g. "Medicine X · Amoxicillin 500 mg"
                     label: string | null; ved_class: "V"|"E"|"D"; cold_chain: boolean; unit: string };
```

## Foundation (done)
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/health` | | `{status:"ok", version, sim_date, demo_mode, llm_enabled, routers:string[], routers_failed:{}}` |
| POST | `/auth/login` | `{email, password}` | `{access_token, token_type:"bearer", user: User}` |
| GET | `/auth/me` | | `User` |
| GET | `/auth/demo-accounts` | (public, DEMO_MODE only) | `{email,name,role,title,description,facility_name,password,available}[]` |
| POST | `/engine/recompute` | perm `engine:recompute` | `EngineRun` |
| GET | `/engine/runs?limit=20` | | `EngineRun[]` |
| GET | `/settings` | | `{params: Record<string,number>, defaults: Record<string,number>}` |
| PUT | `/settings` | perm `settings:manage`, partial params | same as GET |

```ts
type User = { id; email; name; title; role; facility_id: number|null; facility_name: string|null;
              facility_label: string|null; scope: "NETWORK"|"FACILITY"; permissions: string[] };
type EngineRun = { id: string; sim_date; trigger; status: "RUNNING"|"OK"|"PARTIAL"|"FAILED";
                   started_at; finished_at; duration_ms; engine_version;
                   steps: {name; status:"ok"|"error"|"skipped"; ms; summary: object; error: string|null}[] };
```

## Simulation slice
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/facilities` | | `FacilitySummary[]` |
| GET | `/facilities/{id}` | | `FacilitySummary & {inventory: InventoryRow[]}` |
| GET | `/medicines` | | `Medicine[]` |
| PATCH | `/medicines/{id}` | perm `medicine:edit`, `{ved_class}` | `Medicine` |
| GET | `/inventory?facility_id=&medicine_id=` | | `InventoryRow[]` |
| GET | `/availability?medicine_id=&near_facility_id=` | | `AvailabilityRow[]` sorted by travel time |
| GET | `/sim/state` | | `SimStateOut` |
| POST | `/sim/advance?days=1` | perm `sim:control`; days 1..30 | `{state: SimStateOut, run: EngineRun, events: SimEvent[]}` |
| POST | `/sim/scenarios/{key}?active=true` | perm `sim:control` | `{state: SimStateOut, run: EngineRun}` |
| POST | `/sim/reset` | perm `sim:control` | `SimStateOut` (re-copies seed DB: Scenario 0 state) |

```ts
type FacilitySummary = FacilityRef & { type: "WAREHOUSE"|"DISTRICT_HOSPITAL"|"CHC"|"PHC"; block: string|null;
  lat: number; lon: number; has_cold_chain: boolean; fridge_online: boolean;
  last_data_update: string|null; freshness_days: number|null; freshness: "OK"|"STALE";
  risk_counts: Record<Level, number>; worst_level: Level|null; value_at_risk_inr: number };
type Medicine = MedicineRef & { generic_name; strength; dosage_form; nlem_section; level; abc_class;
  unit_cost_inr: number; pack_size: number; min_remaining_shelf_days: number; therapeutic_group: string };
type InventoryRow = { facility: FacilityRef; medicine: MedicineRef; on_hand: number;
  batches: {id; lot_no; expiry_date; qty_on_hand; days_to_expiry}[];
  daily_p50: number|null; days_of_cover: number|null; lead_time_days: number;
  risk_level: Level|null; idle: boolean };
type AvailabilityRow = { facility: FacilityRef; shareable_units: number; on_hand: number;
  distance_km: number; travel_minutes: number; earliest_expiry: string|null; cold_chain_ok: boolean };
type SimStateOut = { current_sim_date: string; seed: number; scenario0_loaded: boolean;
  active_scenarios: string[]; latest_run_id: string|null; demo_mode: boolean; llm_enabled: boolean;
  scenarios: {key; name; description; active: boolean}[] };   // keys: fever_outbreak, supplier_delay, flood, cold_chain_failure, data_gap
type SimEvent = { date: string; type: string; message: string };  // e.g. STOCKOUT, RECEIPT, EXPIRY_WRITEOFF, TRANSFER_RECEIVED
```

## Engines I slice
| Method | Path | Query | Response |
|---|---|---|---|
| GET | `/forecasts/{facility_id}/{medicine_id}` | `history_days=120` | `ForecastOut` |
| GET | `/risks` | `level=&facility_id=&medicine_id=&limit=` | `RiskRow[]` sorted by `sort_score` desc |
| GET | `/expiry` | `horizon=90&facility_id=&medicine_id=` | `ExpiryOut` |
| GET | `/models/metrics` | | `ModelsOut` |

```ts
type RiskRow = { id: number; run_id: string; facility: FacilityRef; medicine: MedicineRef;
  on_hand: number; incoming_qty: number; daily_p50: number; days_of_cover: number|null; lead_time_days: number;
  p_stockout_7d: number; p_stockout_14d: number; p_stockout_30d: number;
  days_p10: number|null; days_p50: number|null; days_p90: number|null;   // null = no stockout within 60 days
  stockout_date_p50: string|null; level: Level; sort_score: number };
type ForecastOut = { facility: FacilityRef; medicine: MedicineRef; run_id: string; sim_date: string;
  history: {date; qty_issued; demand_recorded; stockout: boolean}[];
  forecast: {date; p10; p50; p90}[];                       // next 60 days
  projected_stock: {date; p10; p50; p90}[];                // stock level paths (P50 line + band)
  incoming: {date; qty; source}[];
  risk: RiskRow|null;
  model: {name; demand_class; adi; cv2; mase; wape; p90_coverage; beats_naive; trend_pct; seasonal_factor; low_confidence} | null;
  batches: {id; lot_no; expiry_date; qty_on_hand; days_to_expiry; expected_consumed_before_expiry; units_at_risk; action}[] };
type ExpiryRow = { id; batch_id; lot_no; facility: FacilityRef; medicine: MedicineRef; expiry_date; days_to_expiry;
  qty_on_hand; expected_consumed_before_expiry: number; units_at_risk: number; value_at_risk_inr: number;
  action: "NONE"|"USE_FIRST"|"TRANSFER"|"RETURN"|"WRITE_OFF"; expiry_week: string };   // ISO Monday of expiry week
type ExpiryOut = { horizon_days; total_units_at_risk; total_value_at_risk_inr; value_at_risk_30d_inr; items: ExpiryRow[] };
type ModelsOut = { run_id; n_series; share_beating_naive; median_mase; mean_wape; mean_p90_coverage;
  by_class: Record<string, {n; median_mase; share_beating_naive}>;
  series: {facility: FacilityRef; medicine: MedicineRef; demand_class; model; mase; wape; p90_coverage; beats_naive}[];
  spike_eval: {precision: number|null; recall: number|null; n_events: number; n_signals: number} | null;
  signals: {kind:"SPIKE"|"OUTBREAK"; facility: FacilityRef|null; medicine: MedicineRef|null; therapeutic_group; date; score; details}[] };
```

## Engines II slice
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/proposals` | `status=&medicine_id=&facility_id=` (status may be comma list) | `Proposal[]` |
| GET | `/proposals/{id}` | | `Proposal` |
| GET | `/proposals/{id}/check?qty=` | live re-check without saving | `{checks: Check[], all_passed: boolean}` |
| PATCH | `/proposals/{id}` | perm `proposal:edit`; `{qty}` | `Proposal` (checks recomputed; 409 if any check fails) |
| POST | `/proposals/{id}/approve` | perm `proposal:approve` (officer only ≤ threshold, else `proposal:approve_any`) | `Proposal` (409 if a check fails now) |
| POST | `/proposals/{id}/reject` | perm `proposal:reject`; `{reason}` (required) | `Proposal` |
| POST | `/proposals` | perm `proposal:create`; `{medicine_id, from_facility_id, to_facility_id, qty}` | `Proposal` (source USER) |
| GET | `/transfers` | `status=` (default: all non-PROPOSED lifecycle states) | `Proposal[]` |
| POST | `/transfers/{id}/dispatch` | perm `transfer:dispatch` (pharmacist/warehouse: own donor facility only) | `Proposal` |
| POST | `/transfers/{id}/receive` | perm `transfer:receive` (own receiving facility only); `{received_qty?}` | `Proposal` |
| POST | `/transfers/{id}/cancel` | approver (`proposal:reject`) or the requester; `{reason}` (required) | `Proposal` with status CANCELLED (409 unless PROPOSED or APPROVED) |
| GET | `/transfers/{id}/note.pdf` | | `application/pdf` |
| GET | `/procurement/suggestions` | `budget_inr=&facility_id=` | `ProcurementOut` |
| POST | `/procurement/po` | perm `procurement:manage`; `{suggestion_ids: number[], budget_inr?}` | `PurchaseOrderOut` |
| GET | `/procurement/pos` | | `PurchaseOrderOut[]` |
| GET | `/procurement/po/{id}.pdf` | | `application/pdf` |

```ts
type Check = { key: string; label: string; passed: boolean; detail: string; values: Record<string, number|string|boolean> };
type ProposalStatus = "PROPOSED"|"APPROVED"|"DISPATCHED"|"IN_TRANSIT"|"RECEIVED"|"CLOSED"|"REJECTED"|"CANCELLED"|"EXPIRED_PROPOSAL"|"SUPERSEDED";
type Proposal = { id; run_id: string|null; medicine: MedicineRef; from_facility: FacilityRef & {lat; lon}; to_facility: FacilityRef & {lat; lon};
  batch: {id; lot_no; expiry_date; days_to_expiry} | null; qty: number; packs: number; status: ProposalStatus;
  score: number; value_inr: number; waste_avoided_inr: number; shortfall_covered_units: number;
  distance_km: number; travel_minutes: number; constraint_checks: Check[]; all_passed: boolean;
  solver: "CP-SAT"|"GREEDY"|"USER"|null; source: "ENGINE"|"USER"; receiver_level: Level|null;
  requires_admin: boolean;  // value_inr > officer threshold
  created_by_name: string|null; approved_by_name: string|null; reason: string|null;
  created_sim_date; approved_sim_date; dispatched_sim_date; eta_sim_date; received_sim_date; received_qty: number|null; mismatch: boolean;
  allowed_actions: ("approve"|"reject"|"edit"|"dispatch"|"receive")[] };   // for the CURRENT user
type ProcurementOut = { budget_inr: number; total_required_inr: number; funded_inr: number; unfunded_inr: number;
  items: { id; facility: FacilityRef; medicine: MedicineRef; qty; packs; reorder_point; max_level; safety_stock;
           projected_position; mean_daily; lead_time_days; value_inr; priority; abc_class; risk_level: Level|null;
           transfer_covered_qty: number; budget_ok: boolean; status: "SUGGESTED"|"IN_PO" }[] };
type PurchaseOrderOut = { id; po_number; status; created_sim_date; created_by_name; budget_inr; total_inr;
  lines: {facility: FacilityRef; medicine: MedicineRef; qty; packs; value_inr}[]; pdf_url: string };
```

## Insights slice
| Method | Path | Query | Response |
|---|---|---|---|
| GET | `/explanations/{subject_type}/{subject_id}` | `lang=en|ta|hi`; subject_type `risk|proposal|expiry|suggestion` (ids from the lists above) | `ExplanationOut` |
| GET | `/briefing` | `lang=` ; perm `briefing:read` | `BriefingOut` |
| GET | `/alerts` | `unread_only=false&limit=50` | `AlertOut[]` |
| POST | `/alerts/{id}/read` | | `AlertOut` |
| GET | `/dashboard/summary` | | `DashboardOut` |
| GET | `/audit` | `entity=&entity_id=&user_id=&limit=200`; perm `audit:read` | `AuditOut[]` |

```ts
type ExplanationOut = { subject_type; subject_id; run_id; lang; text: string; method: "TEMPLATE"|"LLM";
  headline: string; drivers: {key; label; value: string; tone: "risk"|"good"|"neutral"}[];
  affected_facilities: FacilityRef[]; recommended_actions: {type; label; target_id: string|null}[];
  facts: object };   // facts toggle in the UI shows this raw object
type BriefingOut = { sim_date; run_id; lang; method: "TEMPLATE"|"LLM"; headline: string;
  items: {rank; severity: Level; title; text; facility: FacilityRef|null; medicine: MedicineRef|null;
          action: {type: "OPEN_PROPOSAL"|"OPEN_RISK"|"OPEN_EXPIRY"|"OPEN_PROCUREMENT"; id: string|null; label: string}}[] };
type AlertOut = { id; type; severity; facility: FacilityRef|null; medicine: MedicineRef|null; message: string;
  subject_type; subject_id; created_sim_date; read: boolean };
type DashboardOut = { sim_date; run_id; kpis: { facilities_at_risk: number; critical_medicines: number;
  expiry_value_30d_inr: number; pending_approvals: number; units_at_risk_30d: number; in_transit: number };
  activity: {ts; sim_date; kind: "ENGINE"|"AUDIT"; text: string}[] };
type AuditOut = { id; ts; sim_date; user_id; user_name: string|null; action; entity; entity_id; before; after; reason };
```

## Impact simulator (integration wave)
`POST /sim/impact?days=90` → `{days, seed, label: "Simulated outcome on simulated data", policies: {key:"REACTIVE"|"STATIC_MAXMIN"|"MEDRELAY", name, kpis:{stockout_days, unmet_units, units_expired, value_wasted_inr, transfers, transport_cost_inr, service_level}}[]}`

## Implementation notes (as built)
- Extra optional query params: `GET /proposals?limit=` (default 500); `GET /transfers?medicine_id=&facility_id=`;
  `GET /risks?level=` accepts a comma list (e.g. `CRITICAL,HIGH`). `GET /proposals` without status omits SUPERSEDED;
  `GET /transfers` without status returns APPROVED, DISPATCHED, IN_TRANSIT, RECEIVED, CLOSED.
- Nullable: `ForecastOut.batches[].expected_consumed_before_expiry`, `units_at_risk`, `action` (no FEFO projection
  for batches expiring > 365 days out); `ForecastOut.run_id` and model/risk before the first engine run.
- Extra fields (ignored safely by the UI): `FacilitySummary.storage_capacity`, `AvailabilityRow.route_available`,
  `AlertOut.message_key` + `params` (incl. `cleared`), `Proposal.packs` is `qty / pack_size` (1 decimal).
- `RiskRow.on_hand` / `days_of_cover` are net of APPROVED, not-yet-dispatched outgoing transfers.
- Briefing actions: OPEN_PROPOSAL / OPEN_RISK / OPEN_EXPIRY / OPEN_PROCUREMENT (id may be null). Explanation
  `recommended_actions` may also contain FIND_STOCK (target = medicine id) and OPEN_FORECAST.
- Scope: pharmacists get 403 for an explicit other `facility_id`, and 404 for out-of-scope proposals/explanations/PO PDFs.
- `POST /sim/impact?days=` (7..180, `impact:run`): also returns optional `start_date`, `end_date`, `notes`, and per policy
  `details {demand_units, units_transferred, trips, solvers}` and `series [{date, stockout_series_count, stock_value_inr}]`.
- `PUT /settings`: 422 with `detail: "Invalid settings: <key> must be between A and B (got X); ..."` for unknown keys,
  non-numbers or out-of-range values (ranges in `backend/app/api/v1/settings.py` RANGES); nothing is saved on error.
- `surplus.reason` may be `COLD_CHAIN` (fridge offline).

## Depth wave endpoints (as built, 9 Dec)
Full request/response examples live in `docs/engines/<pkg>.md`:
- forecast: `GET /models/metrics` (extended), `GET /models/backtest/{facility_id}/{medicine_id}`, `GET /models/eval`.
- signals: `GET /signals`, `GET /signals/eval`, `GET /quality/issues`, `GET /quality/summary`.
- optim: `GET /proposals/{id}` (+ `alternatives`), `GET /proposals/{id}/alternatives`, `GET /proposals/solver-stats`, `GET /routing/plan`.
- copilot: `POST /copilot/ask`, `GET /copilot/examples`.
- impact: `POST /sim/impact?days=&replications=&sensitivity=` (adds uncertainty, paired, sensitivity, cost_effectiveness), `GET /whatif/risk`.
- trust: `GET /audit/verify`, `POST /audit/checkpoint`, `GET /uploads/templates/{kind}`, `POST /uploads/{kind}`, `POST /uploads/{batch_id}/apply`, `GET /uploads`, `GET /trace/{subject_type}/{subject_id}`, `GET /methodology`.
