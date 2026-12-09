# Depth package "trust": governance, provenance and data ingestion

Branch `depth/trust` (from `b01b6c5`). Written 9 Dec 2026, 21:10-22:00 IST. Simulated data only.

| Item | What it does | Headline measured result (seed, 9 Dec 2026 sim date) |
|---|---|---|
| Tamper-evident audit log | SHA-256 hash chain over every `audit_log` row, `GET /audit/verify`, HMAC-signed checkpoints | Any edited field, deleted row or deleted chain entry is caught at that id. A FULL rewrite-and-rehash of the chain is caught by a signed checkpoint (20 tamper tests). 10,000 chained rows verified in 546 ms. Writing costs 1.26 ms per row. |
| CSV uploads | Templates, dry-run validation report, apply as ledger `ADJUSTMENT`s | Error injection: 11 rules × 20 defects, recall 1.00 for every rule. 0 / 200 false errors and 0 / 200 false warnings on clean counts. 5,000-row file: validation 0.56 s, apply 4.7 s, 0 ledger mismatches across all batches. |
| Consumption outlier rule | Robust z-score warning on uploaded consumption | Threshold 3.5 picked from a measured sweep. It flags 0.58 % of 6,840 real days. It catches 82 % of 5× spikes and 100 % of 10× spikes on series that average 1 unit/day or more. On low-volume series it catches 0 % at 5× and 59 % at 10× (see limits). |
| Provenance `/trace` | Run, inputs, parameters as they were at that run, lineage and explanation method behind any number | Median latency 24 ms (20 risk traces). Parameters changed after the run are rebuilt from the audit log (tested). |
| Live methodology `/methodology` | "How it works" for 9 engines, with numbers from the latest run | Median latency 83 ms. Every number is read from the run's step summaries or output tables (consistency test). |

Measurements come from `python -m app.tests.depth_trust.bench_trust --db <copy of seed.db>`, run on the development laptop while other agents were also running. Treat wall-clock times as indicative.

---

## 1. Tamper-evident audit log

**Files:** `backend/app/services/audit.py`, `backend/app/api/v1/audit.py`. The model is `AuditChain` in `models.py`, and that file was not edited.

### Method
Each `audit_log` row *i*, taken in id order, gets one `audit_chain` row:

```
payload_i = canonical_json({id, ts, sim_date, user_id, action, entity, entity_id, before, after, reason})
hash_i    = SHA-256( prev_hash_i || payload_i )        prev_hash_1 = "000…0" (64 zeros), prev_hash_i = hash_{i-1}
```

* **Canonical JSON:** keys are sorted, separators are `,`/`:` with no spaces, text is UTF-8 (Tamil text is not escaped), dates use ISO format, and `ts` keeps its microseconds. `before` and `after` are first normalised exactly as the JSON column stores them (`json.loads(json.dumps(v))`: integer keys become strings and tuples become lists). The hash computed at write time therefore equals the hash recomputed from the database (tested in `test_canonical_payload_is_stable_after_db_round_trip`).
* **`write_audit()`:** inserts the row, flushes, then calls `ensure_chain()`. All existing callers (transfers, procurement, settings, sim, engine, medicines) are chained automatically. The audit row and its chain row sit in the same transaction or savepoint, so a rolled-back pipeline step rolls back both.
* **`ensure_chain(session)`:** appends entries, in id order, for audit rows **newer than the chain head**. This covers rows written before this change or bulk-inserted without `write_audit` (for example the insights test fixtures). It is idempotent. It never chains a hole *below* the head, because a missing entry in the middle is evidence of tampering and is reported instead.
* **`verify_chain(session)`:** walks the chain in id order and reports four kinds of problem:

| kind | meaning |
|---|---|
| `ROW_ALTERED` | the recomputed hash differs from the stored hash (some audited field changed) |
| `LINK_BROKEN` | `prev_hash` does not equal the previous entry's hash (an entry was deleted, inserted or re-ordered) |
| `ROW_DELETED` | a chain entry exists but its audit row is gone |
| `UNCHAINED_ROW` | an audit row older than the head has no chain entry |
| `CHECKPOINT_MISMATCH` | a validly signed checkpoint no longer matches the stored chain at its `head_id` (history rewritten and re-hashed); `range` bounds where |
| `CHECKPOINT_FORGED` | a checkpoint's HMAC does not verify (the checkpoint row itself was edited) |

`first_bad_id` is the smallest id with a problem.

* **Concurrency (SQLite WAL):** pysqlite opens the write transaction at the first INSERT. A second writer waits on the lock and only then reads the head, so the chain cannot fork silently. A stale snapshot fails with `SQLITE_BUSY` rather than writing a wrong `prev_hash`.

### Endpoints (perm `audit:read`: ADMIN, AUDITOR)
`GET /api/v1/audit/verify` first backfills rows newer than the head (an idempotent write, reported as `backfilled`), then verifies.
```json
{"ok": true, "checked": 3, "audit_rows": 3, "unchained_tail": 0, "first_bad_id": null, "first_bad_kind": null,
 "problems": [], "problems_total": 0, "head_id": 3,
 "head_hash": "8f892c24f0e443cee998e5ae3a786a4a85510ab09eb99823dc9ff298c19143f9",
 "algorithm": "sha256(prev_hash || canonical_json(row))", "genesis": "000…000",
 "verified_at": "2026-12-09T15:40:39.550482Z", "duration_ms": 4.43, "backfilled": 0}
```
After `UPDATE audit_log SET action='forged' WHERE id=4`, the response is `{"ok": false, "first_bad_id": 4, "first_bad_kind": "ROW_ALTERED", …}`.

`GET /api/v1/audit/chain/{audit_id}` returns one entry with its canonical payload, so anyone can recompute the hash by hand:
```json
{"audit_id": 1, "algorithm": "sha256(prev_hash || canonical_json(row))", "prev_hash": "000…000",
 "hash": "4e4d565c…2682687",
 "canonical_payload": "{\"action\":\"upload.validate\",\"after\":{…},\"before\":null,\"entity\":\"upload_batch\",\"entity_id\":\"1\",\"id\":1,\"reason\":null,\"sim_date\":\"2026-12-09\",\"ts\":\"2026-12-09T15:40:39.388435\",\"user_id\":1}",
 "recomputed_hash": "4e4d565c…2682687", "matches": true}
```
`POST /api/v1/audit/checkpoint` (perm `audit:read`, an auditor action) signs the current head:
```
mac = HMAC-SHA256( key = SHA-256("medrelay-audit-checkpoint|" + JWT_SECRET), "head_id|head_hash" )
```
It stores `{head_id, head_hash, mac}` as an `audit.checkpoint` audit row, which is itself chained. `verify` then checks every checkpoint:
* an invalid MAC is `CHECKPOINT_FORGED` (the checkpoint row was edited);
* a valid MAC whose head hash no longer equals the stored chain hash at `head_id` is `CHECKPOINT_MISMATCH`. It is reported with the id range `[last matching checkpoint + 1, head_id]` in which history was rewritten.

Response: `{"checkpoint_id": 6, "head_id": 5, "head_hash": "…", "mac": "…", "algorithm": "HMAC-SHA256(…)"}`. `verify` adds `"checkpoints": {"count": 1, "valid": 1, "last_verified_head_id": 5}`.

`GET /audit` is unchanged.

### Measured
* Writing 10,000 rows through `write_audit` (commit every 500) costs **1.26 ms per row** in total. That includes the INSERT, the flush, the head lookup and the chain INSERT.
* `verify_chain` over 10,000 rows takes **546 ms** (`ok: true`).
* Tests in `test_audit_chain.py` (20):
  * altering each of the 9 audited fields (`ts`, `sim_date`, `user_id`, `action`, `entity`, `entity_id`, `before`, `after`, `reason`) fails at exactly that id with `ROW_ALTERED`;
  * a deleted row gives `ROW_DELETED`;
  * a deleted chain entry gives `UNCHAINED_ROW` at that id plus `LINK_BROKEN` at the next, and `ensure_chain` does not cover it up;
  * an attacker who re-hashes one entry breaks the next link;
  * appending keeps the chain `ok`, and 3 bulk-inserted rows are reported as `unchained_tail` and then backfilled;
  * RBAC: auditor and admin get 200; officer, pharmacist and warehouse get 403; no token gets 401;
  * `PUT /settings` writes are chained;
  * the strongest database-only attacker edits row 2, then recomputes EVERY chain entry so all links are consistent. That rewrite passes the plain chain check but fails on the signed checkpoint (`CHECKPOINT_MISMATCH`, range `[1, 5]`). Editing the checkpoint row as well gives `CHECKPOINT_FORGED`.

### Limitations
* A plain hash chain proves integrity only relative to a head hash kept somewhere else: someone with database write access could rewrite a row *and* recompute every later hash. Signed checkpoints close that gap **only while `JWT_SECRET` stays secret**. It lives in environment variables, never in the database; an attacker with both the database and the server environment can forge everything. Rows written after the last checkpoint are protected by the chain only, so checkpoints should be taken regularly. Today they are taken on demand, not on a schedule. The demo's default secret is public, so on the demo the protection is illustrative until `JWT_SECRET` is set.
* Appending forged rows at the tail with raw SQL looks the same as a legitimate bulk insert. `ensure_chain` will chain them.

---

## 2. CSV uploads (plan 3, SHOULD)

**Files:** `backend/app/services/uploads.py`, `backend/app/api/v1/uploads.py`. Only the standard-library `csv` module is used. `python-multipart` was already installed.

### Flow
1. Download a template.
2. `POST` the file. It is parsed and validated, a report is stored in `upload_batches`, and **nothing is applied**.
3. `POST …/apply`. The upload is re-validated against the database *as it is now* and applied only if there are zero errors.

Every step writes an audit row (`upload.validate`, `upload.apply`) to the hash chain.

| kind | columns |
|---|---|
| `stock_count` | `facility_code, medicine_code, lot_no, expiry_date, counted_qty, count_date` |
| `consumption` | `facility_code, medicine_code, date, qty_issued, unmet_qty` (`unmet_qty` optional, default 0) |

**Parsing.** The file is read as UTF-8 with or without a BOM, falling back to cp1252. The delimiter is sniffed from `,` `;` and tab, so Excel files from comma-decimal locales work (tested with BOM plus `;`). Headers are normalised (case, spaces). Empty lines are skipped, and row numbers follow spreadsheet numbering (header = row 1). Dates are ISO `YYYY-MM-DD`; `DD/MM/YYYY` is also accepted with a `DATE_FORMAT` warning. Quantities must be whole numbers, and `1,200`-style thousands separators are accepted. Limits: **2 MB** (larger files get 413) and **5,000 data rows** (`TOO_MANY_ROWS` rejects the file). A missing column, or an empty file or body, also gives status `REJECTED`. Uploading the same bytes again is flagged with `same_file_as` (SHA-256 of the content).

### Stock count semantics (the non-trivial part)
A count dated *c* is compared with the **book quantity at the close of day *c***, not with today's quantity:

```
book_c   = Σ ledger.qty over the lot's batch rows with sim_date ≤ c
variance = counted − book_c                 (unrecorded loss or gain up to c)
new_qty  = current_on_hand + variance       (recorded movements after c stay valid)
```

The variance is posted **today**, as `ADJUSTMENT` ledger rows (`ref_type = "UPLOAD"`, `ref_id = upload id`, with a note giving the count date, counted and book values). So `Σ ledger.qty == qty_on_hand` per batch keeps holding. After the flush the service checks this invariant for every touched batch and rolls back on any mismatch.

A lot can span several `batches` rows: the simulator opens a new row when a fully issued lot is received again with the same lot number and expiry. The lot is therefore counted as a whole (book and on-hand are summed). The variance is then split by `allocate()`: a gain goes to the newest row (stock on hand first), and a loss is taken from the largest holdings first, never below zero. The first version compared against one row only. The template round trip on the seed exposed that bug, and it was fixed before commit.

### Validation rules
Errors block the apply step; warnings do not.

| code | severity | rule |
|---|---|---|
| `MISSING_FIELD` | error | a required value is empty |
| `UNKNOWN_FACILITY` / `UNKNOWN_MEDICINE` | error | code not found (matching ignores case) |
| `OUT_OF_SCOPE` | error | the uploader is scoped to one facility and the row names another (defence in depth; today only ADMIN holds `upload:manage`) |
| `NOT_INTEGER` / `NEGATIVE_QTY` / `QTY_TOO_LARGE` | error | quantity is not a whole number, is < 0, or is > 10,000,000 |
| `BAD_DATE` | error | the date cannot be parsed |
| `FUTURE_DATE` | error | date is after the current simulated date |
| `OPEN_DAY` | error | consumption dated today (the day is closed by the simulator; `simulate_day` would delete it) |
| `EXPIRED_AT_COUNT` | error | `expiry_date ≤ count_date`; record a write-off instead |
| `EXPIRED_SINCE_COUNT` | error | the lot expired between the count and today |
| `NEGATIVE_RESULT` | error | stock issued since the count is more than was counted (`new_qty < 0`); recount |
| `DUPLICATE_KEY` | error | same key earlier in the file (stock: facility+medicine+lot; consumption: facility+medicine+date) with different values. Only rows that are otherwise valid take a key. |
| `DUPLICATE_ROW` | warning | exact duplicate of an earlier row; it is ignored when applying |
| `LOT_NOT_FOUND` | warning | lot not in the system; applying creates a new batch (`received_on` = count date) |
| `EXPIRY_MISMATCH` / `AMBIGUOUS_LOT` | warning | expiry differs from the system's (the system expiry is kept), or the lot has several expiries |
| `LARGE_VARIANCE` | warning | \|variance\| > max(25 % of book_c, 7 × mean daily demand, 1 pack). Mean daily demand comes from the latest run's `forecast_metrics`, and the message gives the variance in days of demand. |
| `STALE_COUNT` | warning | count older than 30 days |
| `REPLACES_EXISTING` | warning | consumption row exists with different values (old values in `detail`) |
| `OUTLIER_HIGH` | warning | robust z of demand (issued + unmet) against the 90 days before today is above 3.5 (next section) |
| `NOT_STOCKED` | warning | no history and no batches for this medicine at this facility |
| `OLD_DATE` | warning | older than the 180-day forecast fitting window (stored, but forecasts do not use it) |
| `EXTRA_COLUMNS` | file warning | unknown columns are ignored |

**Consumption apply.** Rows are upserted into `consumption_daily` with `demand = issued + unmet` and `stockout_flag = unmet > 0`. Stock does **not** move: stock is reconciled by counts, otherwise simulated issues would be counted twice.

**Freshness (both kinds).** `facilities.last_data_update` becomes `max(old, d + 1)`, capped at today. Data through day *d* therefore means fresh as of *d + 1*, the same convention as `app.sim.clock`, and the value never moves backwards.

**Optional recompute.** `?recompute=true` on apply re-runs the pipeline when the user holds `engine:recompute`, so the forecasts use the corrected history (tested).

### Outlier rule and how its threshold was chosen

```
z = (x − median_90d) / max(1.4826 · MAD_90d, √(mean_90d + 1))
```

This is a robust (modified) z-score. The √(mean + 1) floor is a Poisson-style scale. Without it, intermittent series with MAD = 0 would flag every non-zero day.

The sweep runs over the last 30 closed days of real seed demand: 6,840 series-days, each scored against its own previous 90 days. For each of 228 series it also injects one spike of *k* × the 90-day mean on the most recent closed day.

| threshold | flag rate on real days | 2× | 3× | 5× | 10× |
|---|---|---|---|---|---|
| 2.5 | 2.16 % | 0.4 % | 22.4 % | 58.3 % | 83.8 % |
| 3.0 | 1.15 % | 0 % | 11.0 % | 45.2 % | 81.6 % |
| **3.5 (chosen)** | **0.58 %** | 0 % | 6.6 % | 39.5 % | 79.0 % |
| 4.0 | 0.32 % | 0 % | 4.4 % | 32.9 % | 71.9 % |
| 5.0 (first version) | 0.06 % | 0 % | 0.4 % | 19.3 % | 61.4 % |

The first version used 5.0. It missed 81 % of 5× spikes, so the threshold was lowered to 3.5, the Iglewicz-Hoaglin recommended cut-off. At 3.5 the non-blocking warning fires on 0.58 % of real days. This is an upper bound on false alarms, because real days include the simulator's genuine outbreak spikes.

Split by volume at 3.5:
* Series averaging **≥ 1 unit/day** (110 series): 5× spikes caught **81.8 %**, 10× **100 %**.
* Series averaging **< 1 unit/day** (118 series): 5× **0 %**, 10× **59.3 %**. On these series a "10× spike" is often only 2-5 units, which is honestly not anomalous for intermittent demand.

### Error-injection evaluation of the validator (`GET /uploads/evaluation`)
The evaluation is deterministic per sim date (`rng_for(sim_date, "upload-eval")`) and read-only:
* **Clean file.** 200 random lots at non-warehouse facilities, counted at exactly their book quantity: **0 rows with errors and 0 rows with warnings** (false error rate 0.0, false warning rate 0.0).
* **Injections.** For each of 11 stock-count rules (`UNKNOWN_FACILITY`, `UNKNOWN_MEDICINE`, `NEGATIVE_QTY`, `NOT_INTEGER`, `BAD_DATE`, `FUTURE_DATE`, `EXPIRED_AT_COUNT`, `LOT_NOT_FOUND`, `LARGE_VARIANCE`, `DUPLICATE_ROW`, `DUPLICATE_KEY`), 20 defects were injected into lots disjoint from the clean sample: **20 / 20 caught for every rule, and no row was flagged with any other code**.
* **Caveat.** These rules are deterministic, so recall 1.0 confirms the implementation; it is not a statistical result. The informative numbers are the 0 % false-alarm rate on clean data and the outlier rule's trade-off above. `NEGATIVE_RESULT` is not injected by this evaluation. It is covered by a test that finds a real lot with issues in the last 10 days.

### Endpoints

| Method | Path | Perm | Response |
|---|---|---|---|
| GET | `/uploads/templates/{kind}` | any logged-in user (examples limited to own facility for pharmacists) | `text/csv`: header + 2 rows taken from current data (counted = book, so the round trip validates with 0 errors and 0 warnings) |
| POST | `/uploads/{kind}` | `upload:manage` | multipart `file` → `UploadOut & {file, file_warnings, rows[]}` |
| POST | `/uploads/{upload_id}/apply?recompute=false` | `upload:manage` | `{upload: UploadOut, applied: {...}, run: {id,status,duration_ms} \| null}`. Returns 409 if not `VALIDATED`, if it has errors, if already applied, or if the data changed since validation (the report is then updated). |
| GET | `/uploads?limit=50&kind=` | `upload:manage` or `audit:read` | `UploadOut[]` newest first |
| GET | `/uploads/{upload_id}` | `upload:manage` or `audit:read` | full report |
| GET | `/uploads/evaluation?per_rule=20&clean_rows=200` | `upload:manage` or `audit:read` | evaluation above |

```ts
type UploadOut = { id; kind: "stock_count"|"consumption"; filename; status: "VALIDATED"|"REJECTED"|"APPLIED";
  uploaded_by; uploaded_by_name; created_at; rows_total; rows_ok; rows_error; rows_warning; applicable: boolean;
  sim_date; summary: object; by_code: Record<string, number>; file_errors: {code,message}[]; applied: object|null;
  same_file_as: {id,status}|null };
```
Example report for 3 rows, trimmed. The rows are: a lot recounted at 350 (book 401), a new lot, and an unknown facility.
```json
{"id": 1, "status": "VALIDATED", "rows_total": 3, "rows_ok": 2, "rows_error": 1, "rows_warning": 1, "applicable": false,
 "summary": {"actions": {"ADJUST": 1, "NEW_BATCH": 1}, "net_adjustment_units": -11, "abs_adjustment_units": 91,
             "value_adjustment_inr": 70.15, "new_batches": 1, "errors": 1, "warnings": 1, "facilities": 1, "medicines": 2},
 "by_code": {"LOT_NOT_FOUND": 1, "UNKNOWN_FACILITY": 1},
 "rows": [
  {"row": 2, "status": "OK", "effect": {"action": "ADJUST", "batch_ids": [1507, 1676],
    "allocation": [{"batch_id": 1676, "delta": -51}], "system_qty_at_count": 401, "current_qty": 401,
    "variance": -51, "new_qty": 350, "value_inr": -17.85}},
  {"row": 3, "status": "WARNING", "warnings": [{"code": "LOT_NOT_FOUND", "field": "lot_no",
    "message": "lot NEW-LOT-7 not found at DH-01 for AMX500: a new batch will be created"}],
    "effect": {"action": "NEW_BATCH", "variance": 40, "new_qty": 40, "value_inr": 88.0}},
  {"row": 4, "status": "ERROR", "errors": [{"code": "UNKNOWN_FACILITY", "field": "facility_code",
    "message": "facility code 'PHC-99' not found"}], "effect": null}]}
```
Apply result (a file containing only row 2):
```json
{"ledger_rows": 1, "net_units": -51, "new_batches": 0, "consumption_rows": 0, "value_inr": -17.85,
 "facilities_refreshed": [], "ledger_check": {"batches_checked": 1, "mismatches": 0}, "medicines": ["PCM500"]}
```

### Measured
* **5,000-row stock count** (250 kB, all new lots): validation **0.56 s**, apply **4.7 s**. Apply covers re-validation, 5,000 batches, 5,000 ledger rows, the invariant check and the audit row. Afterwards **0 ledger mismatches across all 1,821 + 5,000 batches**.
* **Template round trip** (both kinds): 0 errors, 0 warnings; apply leaves the data unchanged.

### Limitations
* Each stock row sums its ledger rows with one query (5,000 rows validate in about 0.5 s), and apply adds rows one at a time with the ORM. That is fine at district scale; a bulk path would be needed for state-wide files.
* Consumption uploads do not move stock, by design (see above). A facility that reports consumption but never counts stock keeps the simulator's book.
* Only CSV. An Excel `.xlsx` upload would need `openpyxl`, which was not added (no new packages rule).
* Validation is not transactional with apply. Apply re-validates, which closes the gap, but two admins applying overlapping files at the same moment rely on SQLite's single writer.

---

## 3. Provenance: `GET /trace/{subject_type}/{subject_id}`

**File:** `backend/app/api/v1/trace.py`. Any logged-in user, scoped like the subject: a pharmacist gets 404 outside their own facility, and for proposals they must be donor or receiver.

`subject_type` is one of `risk | proposal | expiry | suggestion` (ids from their lists) or `forecast` (`subject_id = facility_id:medicine_id`, latest run).

Response:
* **`subject`:** type, id, facilities, medicine, and the subject's own values (for example p7/p14/p30, days-to-stock-out P10/P50/P90, on-hand).
* **`run`:** id, sim_date, trigger, status, engine_version, started/finished, duration_ms, `is_latest`, steps `[{name,status,ms}]`.
* **`inputs`:**
  * `params`: the parameters this subject type depends on, **as they were at that run**. Runs do not snapshot `EngineParams`, so if a `SETTINGS_UPDATE` audit row was written after `run.started_at`, the `before` image of the first such row *is* the parameter set the run used. The audit log doubles as a parameter history. `params_source` and `params_changed_since_run` say which case applies (tested by changing `mc_paths` after the run).
  * `series[]`: one per series; proposals have receiver and donor. Each holds:
    * `forecast`: model, demand class, ADI, CV², mean/sd, trend, seasonal factor, backtest MASE/WAPE/P90 coverage/naive MASE/beats_naive, and `forecast_eval` if another package filled it;
    * `history`: the 180-day fitting window, observed/missing/zero days, totals, stock-out days, last 14 days;
    * `batches`: `at_run` (the expiry step's FEFO snapshot) and `current`;
    * `incoming_shipments`: pending, within the horizon;
    * `last_data_update`;
    * `rng_stream`: for risk, the exact key of the deterministic Monte-Carlo stream, `sha256(SIM_SEED|sim_date|risk|f|m)`;
    * `stock_check`: `on_hand_at_run` vs `usable_on_hand_now` with `changed_since_run`, which tells the user whether the number is stale.
* **`lineage`:** the pipeline steps that produced the subject, each with status, ms, what it produced, its output table and its step summary. Risk = validate → forecast → risk. Proposal = validate → forecast → risk → expiry → surplus → optimise → explain. Suggestion = … → optimise → procure.
* **`method.formulas`:** the formulas as text.
* **`explanation_method`:** TEMPLATE / LLM (from stored explanations), whether the LLM is enabled, and the numeric-guard rule. Proposals also return `constraint_checks` and `alternatives_considered` (from `proposal_alternatives`, if the optimiser package fills it).

Example (`/trace/risk/23` = Facility A × Medicine X, CRITICAL, trimmed):
```json
{"subject": {"type": "risk", "id": "23", "medicine": {"code": "AMX500", "label": "X"},
   "values": {"level": "CRITICAL", "p_stockout_7d": 0.864, "p_stockout_14d": 0.999, "p_stockout_30d": 1.0,
              "days_to_stockout": {"p10": 2.0, "p50": 4.0, "p90": 7.0}, "on_hand": 5, "incoming_qty": 60}},
 "run": {"id": "R20261209-f974ef", "trigger": "seed", "status": "OK", "engine_version": "1.0.0", "is_latest": true},
 "inputs": {"params": {"forecast_horizon_days": 60, "mc_paths": 1000, "facility_lead_time_days": 7.0, …},
   "params_source": "current settings (unchanged since the run)", "risk_horizons_days": [7, 14, 30],
   "series": [{"forecast": {"model": "Holt-Winters weekly", "demand_class": "SMOOTH", "adi": 1.0909, "cv2": 0.1602,
       "mean_daily": 1.2111, "trend_pct": 24.14,
       "backtest": {"mase": 0.9265, "wape": 0.3971, "p90_coverage": 0.9048, "naive_mase": 1.0795, "beats_naive": true}},
     "history": {"window": {"from": "2026-06-12", "to": "2026-12-08", "days": 180}, "observed_days": 180,
                 "zero_days": 15, "total_issued": 213, "stockout_days": 0},
     "incoming_shipments": [{"qty": 60, "expected_date": "2026-12-24", "source": "REPLENISHMENT"}],
     "rng_stream": "sha256(SIM_SEED|2026-12-09|risk|2|3)",
     "stock_check": {"on_hand_at_run": 5, "usable_on_hand_now": 5, "changed_since_run": false}}]},
 "lineage": [{"step": "validate", "status": "ok"}, {"step": "forecast", "status": "ok", "table": "forecasts, forecast_metrics"},
             {"step": "risk", "status": "ok", "table": "stockout_risk"}],
 "explanation_method": {"method": "TEMPLATE", "llm_enabled": false}}
```
This one trace shows why A × X is CRITICAL. Cover is 4.1 days against a 7-day lead time. The only incoming stock (60 units) arrives on 24 Dec, after the P90 stock-out day of 7. Demand is trending up 24 %.

**Measured:** median **24 ms**, maximum 69 ms over 20 risk traces.

**Limitations:**
* `batches.at_run` only covers batches inside the expiry step's 365-day projection, so long-dated lots appear only under `current`.
* Incoming shipments are shown as they are now.
* Parameter rebuilding covers changes made through `PUT /settings` (audited), not direct database edits.
* No trace for briefing or alerts, which are built from the subjects above.

---

## 4. Live methodology: `GET /methodology`

**File:** `backend/app/api/v1/methodology.py`. Any logged-in user; the numbers are network aggregates.

Response:
* `run` (latest), `data` (volumes);
* nine `engines[]`, each with `technique`, `formulas[]`, `assumptions[]`, `validation[]` and `live{}`: forecasting, risk, expiry, optimisation, procurement, signals, explanations, impact, governance;
* `references` (plan Section 16).

Live numbers on the seed (latest run `seed`):

| engine | live numbers |
|---|---|
| data | 13 facilities (1 warehouse, 1 district hospital, 3 CHC, 8 PHC); 20 medicines (11 V / 4 E / 5 D, 2 cold-chain); 156 routes; 1,821 batches (344 with stock, 33,355 units); 51,179 ledger rows; 83,220 consumption rows over 365 days |
| forecasting | 248 series. SMOOTH 84 → Holt-Winters; INTERMITTENT 159 → Croston-SBA 97 / TSB 62; ERRATIC 3 → Holt-Winters; LUMPY 2 → SBA 1 / TSB 1. Median MASE 0.888 vs seasonal-naive 1.085; 87.1 % of series beat naive; mean P90 coverage 0.865 (target 0.90); median WAPE 0.807 |
| risk | 1,000 paths × 60 days; horizons 7/14/30; CRITICAL 8, HIGH 10, MEDIUM 17, LOW 213 |
| expiry | 63 batches projected; 7 TRANSFER; 291 units / ₹410 at risk |
| optimisation | 14 medicines solved by CP-SAT, 35 proposals, 544 units. Against the greedy baseline on the same data: objective 116,432 vs 135,186 (**13.9 % lower**), 31 vs 45 trips |
| procurement | 32 suggestions, ₹6,358.5 required and funded (budget ₹300,000); 544 units covered by transfers instead |
| signals | 134 spikes, 2 outbreak signals; precision 0.667, recall 0.60 against 5 ground-truth events |
| explanations | 60 stored, all TEMPLATE (no API key) |
| impact | shown only when already cached in-process (the replay is never started from this GET) |
| governance | audit rows, chain entries, chain head id and hash, uploads by status |

**Measured:** median **83 ms** (5 calls).

**Tests:** for every role it returns 200 (and 401 without a token). Its numbers equal the database: series count, levels sum, optimiser proposals equal to the step summary, consumption rows, audit rows equal to chain entries.

**Limitation:** the formulas are text written by hand that mirrors the engines (checked against `risk.py`, `forecast.py` and the plan). If an engine changes, its text needs updating; the numbers update themselves.

---

## 5. Tests and checks

* `backend/app/tests/depth_trust/` has 36 tests in 3 files:
  * `test_audit_chain.py` (20);
  * `test_uploads.py` (11, on a full seed copy): template round trip, stock-count rules, back-dated `NEGATIVE_RESULT`, apply plus ledger invariant over all batches, re-validation on apply, consumption rules plus apply plus recompute, file-level checks, RBAC and scope, service-level scope rule, robust z, evaluation endpoint;
  * `test_trace_methodology.py` (5).
* The session fixture builds the seed once, about 6-10 s.
* Command: `cd backend; .venv\Scripts\python.exe -m pytest app/tests/depth_trust -q -p no:cacheprovider -o addopts=""`: **36 passed**.
* Full suite in the worktree, final commit: `python -m pytest app/tests -q -p no:cacheprovider -o addopts=""` gave **312 passed, 0 failed, 0 skipped** in 279 s.
* `ruff check` passes on every owned file.
* Seed: `python -m app.db.seed_demo --out <tmp>/seed.db` was timed back to back under the same machine load (other agents were building): baseline `b01b6c5` took **11.0 s and 10.5 s**, this branch **10.9 s**, so there is no regression. The seed writes no audit rows, so the package adds nothing to the seed path. Machine load moved absolute times between 6 and 17 s during the session. **Scenario 0 is identical** to the baseline: A × X and B × Y are CRITICAL; the PROPOSED transfers are B→A 16 X, A→B 38 Y, C→B 21 Z and C→A 10 Z; risk levels are 8 / 10 / 17 / 213 in both.
* Benchmark: `python -m app.tests.depth_trust.bench_trust --db <copy of seed.db>` (not collected by pytest).

## 6. Not done
* Checkpoints are taken on demand (`POST /audit/checkpoint`), not on a schedule, and the head is not anchored outside the server (see section 1).
* No `.xlsx` uploads and no `batches` upload kind (the `UploadBatch.kind` comment mentions it).
* No exact replay check of a risk number. The RNG stream key is exposed, but replaying needs the run's unrounded forecast arrays, and `forecasts` stores them rounded to 3 decimals.
* Frontend screens for these endpoints (see the hand-off list).
