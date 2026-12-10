# Optimisation depth: explainable allocation and multi-stop route bundling

Package `optim` of the depth wave (9 Dec 2026). Everything runs on **simulated data**. The engines propose and
people decide (plan 12.1 #3). No clinical advice is given and no medicine is substituted for another.

| Piece | Where | What it adds |
|---|---|---|
| Alternatives considered | `app/engines/redistribute.py` (`binding_reason`, `_write_alternatives`, `_price_alternative`), table `proposal_alternatives` | For every proposal, the other donors the engine looked at and the **binding reason** each was not chosen. A donor that passes every rule is priced by a **forced CP-SAT re-solve**. |
| Solver transparency | `redistribute.py` (`_solve_cpsat` stats, `_medicine_stats`, `solver_totals`) | Model size, solve time, status, best bound and gap, branches and conflicts, the objective split into its 4 terms, and the greedy objective on the **same instance**, for each medicine. |
| Route bundling | `app/engines/routing.py`, `app/api/v1/routing.py` | Approved transfers become vehicle routes: an OR-Tools **pickup-and-delivery VRP** with capacities, cold chain, a cold-box time limit, an 8 h shift and closed roads. A heuristic is the fallback, and the plan is compared with one trip per transfer. |
| API | `app/api/v1/proposals.py`, `app/api/v1/routing.py` | `GET /proposals/solver-stats`, `GET /proposals/{id}/alternatives`, `alternatives` added to `GET /proposals/{id}`, and `GET /routing/plan` |
| Exactness check | `routing.exhaustive_plan()` | Exact enumeration of small instances. It proves the plan optimal for up to 4 transfers, and was used to measure how close OR-Tools and the heuristic get to the optimum. |
| Tests | `app/tests/optimisation_routing/` (41 tests) | One built case for each reason, property tests (hypothesis), routing feasibility, exactness, determinism, fallback, an end-to-end test on the seed, RBAC, and an independent adversarial review (`test_optimiser_edge_cases.py`, section 6) |

---

## 1. Alternatives considered (why not another donor?)

### Method

When the optimise step writes the proposals for one medicine, `_write_alternatives` runs once for each
receiver `j` that has a need of its own (`need_j > 0`):

1. **Candidates.** Network facilities (never the warehouse) that hold the medicine (`on_hand > 0`), leaving out
   the receiver and every donor already chosen for `(medicine, j)`. They are sorted by road distance to `j`
   (`routes` row, or a straight-line estimate × road factor), nearest first. The nearest
   `MAX_ALTERNATIVES = 5` are kept.
2. **Binding reason.** `binding_reason()` applies the optimiser's own rules in a fixed order. The **first**
   rule that fails is the binding one:

   | # | Key | Rule (same as `run_step` / `_pairs`) | Numbers stored in `details` |
   |---|---|---|---|
   | 1 | `OWN_RISK` | donor risk level is CRITICAL or HIGH (except stock being evacuated from a failed fridge) | `level, on_hand` |
   | 2 | `SAFETY_STOCK` | `capacity = floor(on_hand - committed_out - SS) <= 0` with `SS = z * sigma_d * sqrt(L)` | `on_hand, committed_out, safety_stock` |
   | 3 | `NO_SURPLUS` | no shareable units after the surplus engine (6.4) | `on_hand, safety_stock, capacity_above_safety_stock` |
   | 4 | `ROUTE_CLOSED` | the directed route is unavailable (flood or road closure) | `route_available` |
   | 5 | `DISTANCE` | `distance_km > max_transfer_km` (60) | `distance_km, max_transfer_km` |
   | 6 | `COLD_CHAIN` | cold-chain medicine and (no cold-chain route, or `travel_h > 4`, or the receiver has no working fridge) | the four flags and hours |
   | 7 | `SHELF_LIFE` | for every batch, `days_to_expiry - transit_days < min_shelf` (15) | `remaining_on_arrival, min_remaining_shelf_days` |
   | 8 | `USABLE_BEFORE_EXPIRY` | for every batch, `min(avail, dailyP50_j * (dte - transit - min_shelf), need_j + buffer_j) < min_qty` | `max_usable_units, min_qty, usable_days` |
   | 9 | `HIGHER_COST` | the pair is **feasible**: the solver chose not to use it | see below |

   A receiver without a need of its own (a pure evacuation target) may only receive cold-chain stock evacuated
   from a failed fridge, exactly as in `_pairs`; a candidate without such stock gets `NO_SURPLUS` with
   `details.receiver_need`. (The pipeline never asks for these receivers, see below; the review found that
   `binding_reason()` wrongly returned "feasible" for them and fixed it.)

3. **Pricing a feasible candidate (marginal objective).** This uses the same CP-SAT model plus one constraint:

   ```
   y[i*, j] = 1            (the trip candidate i* -> receiver j must be used, so x >= min_qty units move)
   delta_objective = OPT(model + constraint) - OPT(model)     >= 0  (a restriction cannot improve an optimum)
   ```

   Both optima are scored with the same `evaluate()` (`alpha * VED * unmet + beta * waste + gamma * trip_cost
   + delta * trips`). The `>= 0` is exact for the solver's own objective when both solves are OPTIMAL.
   `evaluate()` leaves out the solver's stockout-level tie-break (at most 0.3 points per unmet unit), so a
   stored delta could in theory be slightly negative; the text then says "equally good". If the main solve
   stopped at its time limit (status FEASIBLE) and forcing the trip finds a better plan, the text says so
   instead (tested). On the seed every delta is positive (min 25).
   `details` keeps `objective_chosen`, `objective_if_forced`, `delta_objective`,
   `delta_unmet_units`, `delta_waste_units`, `delta_trips`, the trip costs of the candidate and the chosen donor,
   and `units_given_to_other_receivers`. So "a nearer donor was not used" is explained by numbers. For example,
   its stock already covers another receiver, so forcing it would leave 12 more units unmet.
   Prices are cached per `(candidate, receiver)`. The run allows at most `MAX_ALT_RESOLVES = 60` forced solves
   (2 s each at most, so the worst case is 120 s per run; a count cap was kept instead of a wall-clock budget
   so that the output stays deterministic. On the seed: 46 re-solves, about 0.6 s in total). After that, or
   when the medicine was solved by the greedy fallback, the price falls back to an estimate: the trip-cost
   difference only, `details.method = "estimate ..."`.

The rows are written to `proposal_alternatives` with these fields: `proposal_id, run_id, facility_id, batch_id,
available_units, distance_km, reason_key, reason, details`. When several proposals go to the same receiver
for the same medicine, each of them gets the same candidate rows.

**Consistency guarantee (tested).** For any donor, receiver and route, `binding_reason(...) is None` holds
**exactly when** the optimiser's `_pairs()` has a feasible pair. Hypothesis property tests check this on
150 random cases (`test_binding_reason_is_none_exactly_when_the_optimiser_has_a_feasible_pair`) and on 200
wider ones (receivers without a need, evacuated cold-chain stock, donor risk levels through run_step's donor
filter; `test_optimiser_edge_cases.py`). On the **real seed**, the review re-ran the optimise step, captured the exact
solver inputs and checked all 175 stored rows: every `HIGHER_COST` row is a feasible pair whose forced
re-solve really uses the trip, every other reason has no feasible pair, no chosen donor is listed, and the
rows are identical to the ones the seed build wrote in another process. So the reason shown is never a
guess that disagrees with the solver.

### RBAC

`GET /proposals/{id}/alternatives` and the `alternatives` field use the same visibility as the proposal: a
pharmacist sees only proposals that involve their own facility (404 otherwise). Pharmacists see other
facilities only in aggregate (the same rule as the availability finder). Each row keeps `reason_key`,
`available_units` and `distance_km`. `reason` is replaced by a sentence without numbers, `details` is `{}` and
`batch_id` is `null`.

## 2. Solver transparency

For each medicine, `_solve_cpsat` records the following (from `CpModel.proto` and `CpSolver`):
`variables`, `constraints`, `status`, `wall_ms`, `branches`, `conflicts`, `solver_objective`, `best_bound` and
`gap_pct = 100 * (obj - bound) / obj`. `run_step` also measures the wall time of `solve_medicine`
(`solve_ms`). OR-Tools is imported before the clock starts, so import time is not counted. The CP-SAT
allocation and the greedy heuristic's allocation on the **same instance** are scored with the same objective,
split into terms:

```
total = shortfall + waste + trip_cost + trips
shortfall = alpha * VED_w * unmet_units         (alpha = 100, VED_w = V 3 / E 2 / D 1)
waste     = beta * expiring_units (+ evacuation weight for stock left at a failed fridge)   (beta = 10)
trip_cost = gamma * sum route.cost_per_trip_inr                                           (gamma = 1)
trips     = delta * number_of_trips                                                       (delta = 5)
improvement_pct = 100 * (greedy_total - cpsat_total) / greedy_total
```

The step summary keeps `solver_stats = {medicines: [...], totals: {...}}`. The `totals` block holds model
size, time, the count of OPTIMAL solves, the largest gap, both objectives, improvement %, the number of
medicines improved, tied and worse, and the unmet, waste, trips and trip-cost totals for both solvers. The
older `greedy_baseline` block is unchanged.

## 3. Multi-stop route bundling (plan 3, "bundling several transfers into one vehicle trip")

### Formulation (pickup-and-delivery VRP)

* **Transfers in scope:** status `APPROVED` (not yet dispatched). With `include_proposed=true`, `PROPOSED`
  transfers are added too, for planning.
* **Nodes:** each transfer `t` has a pickup node `P_t` at the donor and a delivery node `D_t` at the receiver.
  Each vehicle's base facility is its start and end depot (several depots).
* **Vehicles:** rows of the `vehicles` table: `capacity_units`, `cold_chain`, `base_facility_id`. The seed has
  4 vans: 2 cold-chain vans (3,000 and 2,000 units) and 2 normal vans (8,000 and 6,000 units), based at WH-01
  and DH-01.
* **Cost model:** a least-squares fit on the `routes` table, `cost_per_trip_inr = fixed + per_km * km`. On the
  seed it gives `fixed = ₹300.05`, `per_km = ₹17.9992`, R² = 1.0000 over 156 routes. The simulator prices
  routes as `300 + 18 km`, rounded.
* **Objective (minimised, in paise):** `sum over arcs of per_km * km(directed route) + fixed * vehicles used
  + 10^10 * dropped nodes`. This is the trip cost in INR, which is total distance plus a charge for each van
  used.
* **Time model:** `transit(i, j) = travel_minutes(route i -> j) + service(i)`. `service = 15 min` is charged
  when the vehicle **leaves** a facility. Several actions in a row at one facility count as one stop, and
  leaving the last stop for the base also charges it. Travel times are rounded **up** to whole seconds, so a
  plan that OR-Tools finds feasible is also feasible in exact arithmetic.
* **Constraints:**
  * pickup and delivery on the same vehicle: `VehicleVar(P_t) == VehicleVar(D_t)`, and `AddPickupAndDelivery`;
  * pickup before delivery: `Time(P_t) <= Time(D_t)`;
  * capacity: a `Load` dimension (`+qty` at P, `-qty` at D) with each vehicle's capacity;
  * shift: the `Time` dimension capacity is 480 min, start time is 0 at the base, and the return to base is
    included;
  * cold chain: a cold-chain medicine may only use cold-chain vans (`VehicleVar` domain = compatible vans), and
    **cold box** `Time(D_t) - Time(P_t) <= max_cold_chain_hours * 60` (240 min);
  * closed roads: an unavailable directed route is a **forbidden arc** (`NextVar(i).RemoveValue(j)`). Routes
    are directed (flood scenarios close single directions).
  * every node is in a disjunction with penalty `10^10`. A transfer that cannot be served is dropped and
    reported, and the solver never fails because of it.
* **Unassigned reasons:** before solving, only *structural* reasons apply: `NO_COLD_CHAIN_VAN`, and
  `OVER_CAPACITY` (more than any compatible van holds). A closed **direct** road is *not* a reason to give up
  in advance, because inside a bundle the van can go around it through another stop. This is tested: with
  `2->3` closed, transfer `2->3` alone is `ROUTE_CLOSED`, but together with a `2->4` transfer it is served as
  `2 -> 4 -> 3`. For each transfer the solver drops, `drop_reason()` says why: `ROUTE_CLOSED`, `COLD_BOX_TIME`,
  `SHIFT_TOO_SHORT` or `UNREACHABLE` when even a dedicated trip is impossible, otherwise `FLEET_FULL` (no
  vehicle time or capacity left in today's shifts).
* **Search:** the first solution is `PARALLEL_CHEAPEST_INSERTION`, then `GREEDY_DESCENT` local search runs to a
  local optimum. It stops by itself, so the result is **deterministic as long as it finishes before the cap**
  (`solver.status = SUCCESS`). `time_limit_s = min(5, opt_time_limit_s)` is a safety cap. Measured by the
  review on the seed fleet with the seed's 35 transfers repeated: 70 transfers finish in 3.3 to 4.8 s
  (SUCCESS), but at 105 the cap binds (`PARTIAL_SUCCESS_LOCAL_OPTIMUM_NOT_REACHED`, 5.0 s). Two runs still
  gave the same plan, but above about 100 transfers the plan can depend on machine speed. Measured on the
  seed's 35-transfer instance (72 nodes): guided local
  search for the full 5 s found **no cheaper plan** than greedy descent (both ₹11,537.14). Guided search is
  therefore not the default, because it runs until the clock stops and its result depends on timing.
* **Fallback and comparator:** a pure-Python cheapest-insertion heuristic. It inserts the most expensive
  dedicated trip first, at the best (vehicle, pickup position, delivery position), then applies relocate moves
  until nothing improves. Up to `HEURISTIC_COMPARATOR_MAX_JOBS = 40` transfers it runs as a comparator, and
  the returned plan is the better one by (fewer dropped transfers, then lower cost). Its cost grows about as
  n^4: the review measured 1.8 to 2.0 s for the seed's 35 transfers and **9.5 s for 70** (where it served only
  56 of 70, against OR-Tools' 70). So above 40 transfers it runs only as the fallback when OR-Tools fails
  (`solver.heuristic_skipped = true`). This took the 70-transfer plan from about 14 s (4.8 s OR-Tools +
  9.5 s heuristic, measured separately) to 3.4 to 4.0 s. If OR-Tools raises an error, the heuristic plan is returned and the error is shown in
  `solver.ortools_error`.
* **Exactness check (proof of optimality):** up to `EXACT_MAX_JOBS = 4` transfers, `exhaustive_plan()` also
  enumerates every assignment of transfers to vans (or dropped) and every visit order with pickup before
  delivery. That is `(2k)!/2^k` orders for `k` transfers on one van (1, 6, 90, 2,520). The plan is then
  **proven optimal** for the model: `solver.proved_optimal = true`, with `exact_cost_inr` and `exact_ms`.
  With the seed's 4 vans this takes about 8 ms for 3 transfers, 0.2 to 0.3 s for 4, and 11 to 14 s for 5,
  hence the limit of 4. The usual demo case (a few approved transfers today) is therefore certified.
* **Safety net:** every route from every candidate is **re-simulated** in plain Python (`simulate()`), which
  checks order, capacity, cold chain, cold box, closed roads and shift. A candidate with an infeasible route is
  discarded (tested with a fake OR-Tools bug).

### Baseline and savings

Baseline: **one dedicated round trip per served transfer**, `base -> pickup -> delivery -> base`, with the
cheapest compatible vehicle, the same cost model and the same service times. The savings are
`baseline - plan` in km, minutes, INR and trips, so they measure the effect of bundling alone. A transfer
that only a bundle can serve (its direct road is closed) has no dedicated trip. It is counted in
`baseline.served_only_by_bundling`, adds to the plan's cost and adds nothing to the baseline, so the savings
are then understated.

**When the savings are guaranteed to be at least 0 (and tested).** Take one depot, road distances that obey the
triangle inequality (true for the simulator's haversine × 1.3 network), and no binding shift, capacity or
cold-box limit. Adding a transfer at the end of an existing route then adds `d(last, P) + d(P, D) + d(D, base)
- d(last, base) <= d(base, P) + d(P, D) + d(D, base)` km. That is at most the dedicated trip's km, without the
fixed cost. Cheapest insertion therefore never costs more than the dedicated trips, relocate moves only
improve, and the planner keeps the cheaper of the two plans. So `plan_cost <= baseline_cost`. A hypothesis
property test checks this on 15 random instances. The argument needs the heuristic among the candidates,
so it holds up to `HEURISTIC_COMPARATOR_MAX_JOBS = 40` transfers; above that the OR-Tools plan's savings
are measured, not guaranteed. With several depots and a tight shift the bound is not a theorem either: the
savings are still reported honestly and could in principle be negative. On the seed they are
large and positive (below).

## 4. Endpoints

### `GET /api/v1/proposals/solver-stats`

Roles: ADMIN, OFFICER, AUDITOR, WAREHOUSE. PHARMACIST gets 403 and an unauthenticated call gets 401. It
returns the latest run's optimise-step statistics. The route is declared before `/{proposal_id}`. The example below
is from the pre-merge seed; the merged seed's totals are in the seed note under "Optimiser transparency".

```json
{
  "run_id": "R20261209-a05f45", "sim_date": "2026-12-09", "step_status": "ok", "step_ms": 3147,
  "medicines": [
    {"medicine_id": 4, "medicine": {"id": 4, "code": "...", "name": "Azithromycin 500 mg", "label": null, "...": "..."},
     "ved_class": "V", "cold_chain": false, "solver": "CP-SAT", "status": "OPTIMAL", "solve_ms": 13.0,
     "variables": 22, "constraints": 44, "branches": 91, "conflicts": 2, "best_bound": 1340.0, "gap_pct": 0.0,
     "donors": 7, "receivers": 1, "batches": 10, "feasible_pairs": 8, "allocations": 2,
     "objective": {"total": 1340.0, "shortfall": 0.0, "waste": 0.0, "trip_cost": 1335.0, "trips": 5.0,
                   "unmet_units": 0.0, "waste_units": 0.0, "trip_count": 1.0, "trip_cost_inr": 1335.0},
     "greedy":    {"total": 4128.0, "shortfall": 0.0, "waste": 0.0, "trip_cost": 4108.0, "trips": 20.0,
                   "unmet_units": 0.0, "waste_units": 0.0, "trip_count": 4.0, "trip_cost_inr": 4108.0},
     "improvement_pct": 67.54}
  ],
  "totals": {"medicines": 14, "cpsat_medicines": 14, "greedy_medicines": 0, "no_feasible_pair_medicines": 0,
             "optimal": 14, "variables": 460, "constraints": 794, "solve_ms": 2052.7, "max_gap_pct": 0.0,
             "objective_cpsat": 116432.0, "objective_greedy": 135186.0, "improvement_pct": 13.87,
             "medicines_improved": 11, "medicines_worse": 0,
             "unmet_units": {"cpsat": 365.0, "greedy": 382.0}, "waste_units": {"cpsat": 10.0, "greedy": 5.0},
             "trips": {"cpsat": 31.0, "greedy": 45.0}, "trip_cost_inr": {"cpsat": 25677.0, "greedy": 39711.0}},
  "greedy_baseline": {"cpsat_objective": 116432.0, "greedy_objective": 135186.0, "medicines": 14.0, "...": "..."},
  "alternatives": {"rows": 175, "resolves": 46, "estimates": 0},
  "objective": {"alpha_shortfall_x_ved": 100.0, "beta_waste": 10.0, "gamma_trip_cost": 1.0, "delta_trips": 5.0,
                "time_limit_s": 5.0, "ved_weight": {"V": 3.0, "E": 2.0, "D": 1.0}}
}
```

Rows are sorted by `improvement_pct` (largest first). In the seed shown, `solve_ms` of the first medicine
(1,930 ms) included the OR-Tools import. That has since been fixed: the module is imported before the clock
starts.

### `GET /api/v1/proposals/{id}/alternatives` (and `alternatives` in `GET /api/v1/proposals/{id}`)

Any logged-in user who can see the proposal. Pharmacists get redacted rows (section 1). Real response, seed
proposal 1 (Paracetamol 125 mg/5 mL, PHC-06 to PHC-05):

```json
[
  {"facility": {"id": 4, "code": "CHC-02", "name": "Peacock Ridge Community Health Centre", "label": null, "lat": 11.32, "lon": 78.84},
   "available_units": 0, "distance_km": 12.7, "reason_key": "OWN_RISK",
   "reason": "It is itself at CRITICAL stockout risk for this medicine, so it never gives it away.",
   "details": {"level": "CRITICAL", "on_hand": 11}, "batch_id": null, "run_id": "R20261209-a05f45"},
  {"facility": {"code": "PHC-02", "...": "..."}, "available_units": 12, "distance_km": 27.4, "reason_key": "HIGHER_COST",
   "reason": "Feasible, but choosing it would worsen the plan by 385 objective points: 12 more units of need left unmet; 12 more units expiring unused; trip cost -185 INR vs the chosen donor (its stock already covers 10 units for other receivers).",
   "details": {"method": "forced re-solve (CP-SAT, y[candidate, receiver] = 1)", "objective_chosen": 1833.0,
               "objective_if_forced": 2218.0, "delta_objective": 385.0, "delta_unmet_units": 12.0,
               "delta_waste_units": 12.0, "delta_trips": -1.0, "alt_trip_cost_inr": 793.0,
               "chosen_trip_cost_inr": 978.0, "delta_trip_cost_inr": -185.0, "alt_distance_km": 27.4,
               "chosen_distance_km": 37.7, "units_given_to_other_receivers": 10, "forced_status": "OPTIMAL"}},
  {"facility": {"code": "PHC-03", "...": "..."}, "available_units": 0, "distance_km": 29.3, "reason_key": "NO_SURPLUS",
   "reason": "No surplus: its 8 units are needed for its own projected demand and safety stock.",
   "details": {"on_hand": 8, "safety_stock": 2.9, "shareable_units": 0, "capacity_above_safety_stock": 5}}
]
```

The HIGHER_COST sentence above uses the final wording. The seed DB measured in section 5 was built before
that wording was finalised, and its numbers are the same. This example is useful because the nearer and
cheaper donor, PHC-02, was **not** chosen: its stock was already the best use for another receiver.

### `GET /api/v1/routing/plan?include_proposed=false`

Roles: ADMIN, OFFICER, WAREHOUSE. PHARMACIST and AUDITOR get 403, and an unauthenticated call gets 401. Real
response after approving the three Scenario-0 proposals on the seed (trimmed):

```json
{
  "sim_date": "2026-12-09", "include_proposed": false, "transfers_considered": 3,
  "vehicles": [{
    "vehicle": {"id": 4, "code": "VAN-02", "cold_chain": false, "capacity_units": 6000,
                "base": {"code": "DH-01", "label": "A", "lat": 11.15, "lon": 79.02, "...": "..."}},
    "stops": [
      {"seq": 1, "facility": {"id": 2, "code": "DH-01", "label": "A", "lat": 11.15, "lon": 79.02, "...": "..."}, "action": "PICKUP",
       "transfer_ids": [16], "medicines": [{"transfer_id": 16, "medicine": {"label": "Y", "name": "Metformin 500 mg", "...": "..."},
       "qty": 38, "cold_chain": false, "status": "APPROVED"}], "arrive_minute": 0.0, "load_after": 38},
      {"seq": 2, "facility": {"code": "PHC-01", "label": "C", "...": "..."}, "action": "PICKUP", "transfer_ids": [18],
       "medicines": [{"transfer_id": 18, "medicine": {"label": "Z", "name": "Amlodipine 5 mg", "...": "..."}, "qty": 21, "...": "..."}],
       "arrive_minute": 53.5, "load_after": 59},
      {"seq": 3, "facility": {"code": "CHC-01", "label": "B", "...": "..."}, "action": "DELIVERY", "transfer_ids": [16, 18],
       "arrive_minute": 123.7, "load_after": 0, "...": "..."},
      {"seq": 4, "facility": {"code": "CHC-01", "...": "..."}, "action": "PICKUP", "transfer_ids": [3],
       "medicines": [{"transfer_id": 3, "medicine": {"label": "X", "name": "Amoxicillin 500 mg", "...": "..."}, "qty": 16, "...": "..."}],
       "arrive_minute": 123.7, "load_after": 16},
      {"seq": 5, "facility": {"code": "DH-01", "...": "..."}, "action": "DELIVERY", "transfer_ids": [3], "arrive_minute": 175.5, "load_after": 0, "...": "..."}
    ],
    "transfers": 3, "distance_km": 65.2, "duration_min": 190.5, "cost_inr": 1473.6, "max_load": 59,
    "utilisation_pct": 1.0, "shift_used_pct": 39.7}],
  "idle_vehicles": [{"code": "VAN-CC-01", "...": "..."}, {"code": "VAN-CC-02", "...": "..."}, {"code": "VAN-01", "...": "..."}],
  "unassigned": [],
  "totals": {"vehicles_used": 1, "transfers": 3, "distance_km": 65.2, "duration_min": 190.5, "cost_inr": 1473.6},
  "baseline": {"trips": 3, "distance_km": 138.8, "duration_min": 367.7, "cost_inr": 3398.44, "served_only_by_bundling": 0,
               "method": "one dedicated round trip per served transfer: base -> pickup -> delivery -> base, cheapest compatible vehicle, same cost model"},
  "savings": {"km": 73.6, "km_pct": 53.0, "minutes": 177.2, "inr": 1924.84, "inr_pct": 56.6, "trips": 2},
  "solver": {"status": "SUCCESS", "method": "cheapest-insertion + relocate heuristic", "ms": 1.7, "total_ms": 15.7,
             "heuristic_ms": 1.7, "nodes": 8, "vehicles": 4, "time_limit_s": 5.0, "metaheuristic": "GREEDY_DESCENT",
             "ortools_ms": 5.5, "ortools_cost_inr": 1473.6, "ortools_dropped": 0, "heuristic_cost_inr": 1473.6,
             "heuristic_dropped": 0, "exact_cost_inr": 1473.6, "exact_served": 3, "exact_ms": 8.5, "proved_optimal": true,
             "plan_cost_inr": 1473.6},
  "cost_model": {"fixed_inr": 300.05, "per_km_inr": 17.9992, "r2": 1.0, "fitted_on_routes": 156, "method": "least squares: ..."},
  "params": {"service_min": 15.0, "shift_min": 480.0, "max_cold_chain_min": 240.0, "time_limit_s": 5.0, "metaheuristic": "GREEDY_DESCENT"}
}
```

The van leaves DH-01 (A) with Y, collects Z at PHC-01 (C), unloads Y and Z and then loads X at CHC-01 (B),
and brings X back to DH-01. That is 1 trip instead of 3, and it is **proven optimal**. All three solvers reach
the same cost (₹1,473.60). The heuristic's plan is chosen because, at equal cost, it leaves both cold-chain
vans free (the normal van VAN-02 is at the same base). `unassigned` rows look like this: `{transfer_id,
reason_key, reason, status, qty, medicine, from_facility, to_facility}`. The plan is computed on request and
is not stored.

Two presentation rules are applied to every final route. Neither changes cost or feasibility:
* **Unload before load** (`unload_first()`): within consecutive actions at one facility, deliveries come
  before pickups. This is always feasible, because a transfer's two ends are at different facilities and
  arrival times do not change. It can only lower the peak load, and it can make a capacity-infeasible order
  feasible (tested).
* **Cold-chain vans stay free on a tie:** the candidate plans are compared by (dropped transfers, cost in INR,
  cold-chain vans used). The heuristic tries normal vans first and enumeration breaks exact ties the same way.
  The tie-break is *not* put into the OR-Tools objective: on the seed's 35-transfer instance a ₹1 cold-van
  premium steered greedy descent to a 1.2% dearer local optimum (₹11,673.94 instead of ₹11,537.14), so it was
  measured and then rejected.

## 5. Measured results on the seed

How these were measured: `python -m app.db.seed_demo --out <scratch>/seed.db` on this branch (sim date 9 Dec
2026, seed 42), then a script reading `engine_runs.steps` and `proposal_alternatives`, and
`routing.plan_for_db()` on a copy of the DB (the Scenario-0 approvals use `services.transfers.approve`). Wall
times were measured while other agents were running test suites on the same machine, so they are pessimistic.

**Optimiser transparency (14 medicines with donors and receivers):**

> **Seed note (10 Dec).** The table and bullets below were measured on the pre-merge seed of the `depth/optim`
> branch. On the merged seed (`main`, all six depth packages) the same comparison covers **16 medicines**:
> objective **121,521 vs 137,297 (CP-SAT 11.49 % lower)**, unmet units **392 vs 391 (CP-SAT one unit worse)**,
> waste units 7 vs 5, trips 31 vs 48, trip cost ₹25,896 vs ₹40,407. The Studio's solver strip and the
> How it works page show the current run's values live, so read the figures below as one measured example.

| | CP-SAT | Greedy (same instances) |
|---|---|---|
| Objective (sum) | **116,432** | 135,186 (CP-SAT is 13.87% lower) |
| Unmet units | **365** | 382 |
| Expiring units | 10 | **5** |
| Trips | **31** | 45 |
| Trip cost | **₹25,677** | ₹39,711 |

* All 14 solves are OPTIMAL with a 0% gap. Model size is 4 to 66 variables per medicine (median 31), 460
  variables and 794 constraints in total. Median solve time is 10 ms.
* CP-SAT improves 11 medicines, ties 3 and is never worse. Improvement per medicine runs from 0% to 79.8%.
* The objective trade-off is visible in the numbers: CP-SAT accepts **5 more expiring units** (weight 10 each) to
  save **14 trips** and **₹14,034** of trip cost, while still covering 17 more units of need (pre-merge seed; on
  the merged seed CP-SAT saves 17 trips and ₹14,511 but leaves one more unit unmet, 392 vs 391).

**Alternatives (35 proposals):** 175 rows, and every proposal has 5. By reason: NO_SURPLUS 99,
HIGHER_COST 58, OWN_RISK 17, SAFETY_STOCK 1. Route and shelf-life reasons do not occur on a normal seed day
(no closures, every pair is within 60 km). The unit tests cover them. HIGHER_COST prices took 46 forced
re-solves (0 estimates), with Δobjective min 25, median 609, max 1,217. No ties.

**Cost of the explanations:** the optimise step on the seed's run inputs took about 0.35 s without
alternatives and 0.87 to 0.98 s with them (two repeats each, after warm-up). So the 46 forced re-solves add
about 0.6 s per pipeline run. The pipeline step time in the seed (3.1 s) also includes the one-off OR-Tools
import.

**Route bundling:**

| Instance | Plan | Baseline (dedicated trips) | Savings | Solver |
|---|---|---|---|---|
| 3 approved Scenario-0 transfers | 1 van (VAN-02), 65.2 km, 190.5 min, ₹1,473.60, **proven optimal** (enumeration 7 to 11 ms) | 3 trips, 138.8 km, 367.7 min, ₹3,398.44 | **73.6 km (53.0%), 177 min, ₹1,924.84 (56.6%)** | OR-Tools 3 to 7 ms (heuristic gives the same cost) |
| Planning mode: all 35 proposals | 4 vans, **all 35 served** within 8 h shifts, 574.3 km, 1,493.9 van-min, ₹11,537.14 | 35 trips, 2,826.8 km, 6,703.7 min, ₹61,381.86 | **2,252.5 km (79.7%), 5,210 min, ₹49,844.72 (81.2%)** | OR-Tools 195 to 762 ms (loaded machine); the heuristic serves only 28 (7 FLEET_FULL) for ₹13,914.83 |

* Same answer on repeated calls (deterministic): tested on the seed and on built instances.
* **How close to optimal (exact enumeration as ground truth).** Random instances: 6 facilities in a 40 × 40 km
  square, 1 to 2 vans with a random base, cold flag and 30 to 120 units of capacity, transfers of 1 to 60
  units (30% cold chain), shifts of 120, 240 or 480 min, cold box of 60, 120 or 240 min, and part of the
  directed roads closed at random (fixed RNG seeds 20261209, 7 and 11). The figures were re-measured after the
  final tie-break change. "Optimal" means the same number of
  transfers served and the same cost to within ₹0.05:

  | Instances | OR-Tools alone | Heuristic alone | `auto` (as shipped) |
  |---|---|---|---|
  | 120, ≤ 3 transfers, 10% of roads closed | 115/120 optimal (2 served fewer, 3 dearer: mean gap 10.5%, max 22.0%) | 113/120 (3 fewer, 4 dearer: max 22.2%) | **120/120** |
  | 120, ≤ 3 transfers, no closures | 119/120 (1 dearer by 0.16%) | 112/120 (1 fewer, 7 dearer: max 48.7%) | **120/120** |
  | 40, ≤ 4 transfers, 5% closed | 39/40 (1 served fewer) | 35/40 (1 fewer, 4 dearer: max 56.4%) | **40/40** |
  | 9 seed sub-instances (3, 4 and 5 consecutive proposals, seed fleet) | 9/9 | (not measured) | 9/9 |

  `auto` is optimal on these instances partly *by construction*: up to 4 transfers it also enumerates. The
  honest solver-quality figures are the OR-Tools and heuristic columns. In two cases out of 120 with closed
  roads, greedy-descent OR-Tools dropped a transfer the optimum serves. That is why the comparator and the
  exactness check exist.
* **A bug found by this validation.** The heuristic's relocate step removed a stop and scored the shortened
  route without re-checking it. When the remaining direct road was closed, an infeasible route was scored as
  ₹0 and accepted. Exact enumeration flagged a plan "cheaper than the optimum". The fix: an infeasible route
  now costs +∞ in `_total()`, and every candidate plan is re-simulated before selection. The hypothesis
  property test now uses random closed roads and checks all three methods against the enumeration.
* Guided local search for the full 5 s on the 35-transfer instance found no cheaper plan than greedy descent.
* The end-to-end request (`plan_for_db`, including DB reads) takes about 0.1 s for the approved-only plan once
  warm (about 0.6 s on the first call, which includes the OR-Tools import). Planning mode takes 1.1 to 2.8 s,
  mostly the heuristic comparator (0.84 to 2.0 s); the higher figures are the review's re-measurement on a
  loaded machine, which reproduced every cost, km and savings figure above exactly.
* The 35-transfer baseline assumes 35 separate trips (about 14 van-shifts of driving). The real fleet of 4 vans
  could not do that in one day, so in planning mode bundling also makes a one-day plan possible at all.

**Seed build time.** The machine was loaded (other agents were running test suites), so absolute times are
high. The fair comparison is alternating runs of the base commit `b01b6c5` and this branch, back to back:
base 17.1 s and 20.9 s, optim 16.3 s and 19.7 s. The optimise step took 2.1 to 2.7 s in both (mostly the
one-off OR-Tools import). **There is no measurable difference** at this noise level. The controlled
step-level measurement above puts the added cost at about 0.6 s. Both runs give 35 proposals, so the
Scenario-0 outcomes are unchanged (the scenario tests also pass). The "under 15 s" target could not be checked
on this loaded machine, even for the base commit. The earlier 5 to 8 s figure was measured on an idle machine.

## 6. Tests (`app/tests/optimisation_routing`, 41 tests)

* `test_alternatives.py` (9 tests). Every reason key, with its numbers and precedence, on built inputs. The
  hypothesis consistency property (binding reason is None exactly when `_pairs` is feasible, 150 cases). A
  forced trip never lowers the objective. A built pipeline world with 8 extra facilities, one per reason (C:
  NO_SURPLUS, D1: SAFETY_STOCK, D2: OWN_RISK, D3: ROUTE_CLOSED, D4: DISTANCE, D5: SHELF_LIFE, D6:
  USABLE_BEFORE_EXPIRY, D8: HIGHER_COST with Δ > 0, D7 chosen). The default keeps the 5 nearest. API,
  pharmacist redaction, 404 and 401.
* `test_solver_stats.py` (3 tests). Per-medicine stats: the terms add up to the total, CP-SAT ≤ greedy, the
  improvement % formula. A greedy-only run is reported honestly. The endpoint, its roles, and routing next to
  `/{proposal_id}`.
* `test_routing.py` (15 tests). Feasibility, checked independently of `simulate()`: pickup before delivery on
  the same van, capacity, cold chain, cold box, shift, closed roads never driven. A closed direct road is
  bypassed inside a bundle. Savings against the dedicated-trip baseline. Determinism. Fallback when OR-Tools
  fails. A fake solver bug (delivery before pickup) is rejected. Every unassigned reason. Small plans are
  proven optimal. The visit-order count `(2k)!/2^k`. The cost-model fit. A hypothesis property on 25 random
  instances with random closed roads, for all three methods: always feasible, never better than the exact
  optimum, and `auto` exactly optimal for ≤ 3 transfers. The savings property from section 3 (15 instances).
  Unload before load within a stop (it turns a capacity-infeasible order into a feasible one). A normal van is
  preferred over a cold-chain van at equal cost.
* `test_optimiser_edge_cases.py` (11 tests, independent adversarial review). On the real seed: re-run the optimise step
  and check every stored reason against `_pairs` and a forced re-solve, plus identical rows across
  processes. The wider `binding_reason` property (200 cases). A receiver without a need. The HIGHER_COST
  wording when forcing finds a better plan. Five kinds of buggy solver output (delivery before pickup, cold
  chain on an ordinary van, over capacity, pickup and delivery on different vans, a closed road) are all
  rejected by re-simulation. The cold box inside a bundle for every method. The comparator cap and the
  fallback above it.
* `test_seeded.py` (3 tests). Full seed: an empty plan before approval; approve the three Scenario-0 proposals,
  then 1 plan serves all 3 with savings ≥ 0 and consistent totals; planning mode; determinism; RBAC (admin,
  officer and warehouse get 200, the 2 pharmacists and the auditor get 403, no token gets 401); solver stats
  and alternatives exist on the seed.

## 7. Limitations (honest)

* **One shift, one route per van.** A van does one base-to-base tour per day. Transfers that do not fit are
  `FLEET_FULL` and should go into the next shift. Multi-trip days, driver breaks and time windows at
  facilities are not modelled.
* **Savings guarantee.** It is proven (and property-tested) only for one depot with metric roads, no binding
  limits and at most 40 transfers (the heuristic comparator must run). With several depots, tight shifts or
  more transfers the savings are measured, not guaranteed.
* **Optimality** is proven only for up to 4 transfers (enumeration). Above that, OR-Tools greedy descent gives
  a local optimum with no bound. On random small instances it was optimal 115 to 119 times in 120 (section 5).
* **Cold-chain vans are kept free only on ties.** When a cold-chain van gives a strictly cheaper plan, it carries
  non-cold-chain medicines. There is no reservation of cold-chain capacity for future cold-chain needs.
* **The plan is advisory and not stored.** `GET /routing/plan` computes a plan on request. Dispatching is still
  done per transfer by the existing workflow (each transfer is still dispatched on its own).
* **Alternatives.** They cover facilities that hold the medicine. Receivers that have no need of their own
  (pure cold-chain evacuation targets) get none. The warehouse is never listed (DECISIONS D5). When the
  re-solve budget runs out, prices are estimated (marked as estimates in `details.method`). That did not
  happen on the seed (46 of 60).
* **Scale.** Above about 100 transfers the 5 s OR-Tools cap binds, so the plan is a local optimum that can
  depend on machine speed, and above 40 transfers there is no heuristic comparator. The worst case of the
  alternatives pricing is 60 forced re-solves × 2 s per run (seed: 46 re-solves, about 0.6 s).
* **Timing numbers** were taken on a loaded machine and are indicative. The determinism tests do not depend on
  them.

## 8. Changelog entry (for the integrator; CHANGELOG.md is not owned by this package)

> **9 Dec 2026, about 21:15 IST, depth/optim.** Optimiser explainability: `proposal_alternatives` rows with
> the binding reason for up to 5 other donors per proposal; feasible ones are priced by a forced CP-SAT
> re-solve. Per-medicine solver stats (model size, time, status, gap, objective terms, greedy on the same
> instance) are added to the optimise step summary. New endpoints: `GET /proposals/solver-stats`,
> `GET /proposals/{id}/alternatives` (plus `alternatives` on `GET /proposals/{id}`), and `GET /routing/plan`
> (OR-Tools pickup-and-delivery VRP with capacities, cold chain, cold box, 8 h shift and closed roads; a
> heuristic fallback; exact enumeration proves plans of up to 4 transfers optimal; savings against dedicated
> trips). Review fixes (same day, about 21:45): `binding_reason` mirrors `_pairs` for receivers without a
> need, honest HIGHER_COST text when forcing finds a better plan, routing comparator heuristic capped at 40
> transfers (70 transfers: about 14 s to 4 s); 11 adversarial tests. Files: `backend/app/engines/redistribute.py`,
> `backend/app/engines/routing.py` (new), `backend/app/api/v1/proposals.py`, `backend/app/api/v1/routing.py`
> (new), `backend/app/tests/optimisation_routing/` (new), `docs/engines/optim.md` (new).
