"""Multi-stop route bundling: several transfers in one vehicle trip.

Approved transfers (optionally also PROPOSED ones, for planning) become a pickup-and-delivery vehicle
routing problem (VRP-PD) solved with OR-Tools routing:

  nodes        one PICKUP node at the donor and one DELIVERY node at the receiver per transfer, plus each
               vehicle base facility (a vehicle starts and ends its shift there)
  vehicles     the vehicles table: capacity_units, cold_chain, base facility
  arc cost     per_km_inr x road km of the DIRECTED route (closed routes are forbidden arcs)
  fixed cost   fixed_inr per vehicle used; (fixed_inr, per_km_inr) are fitted by least squares on the
               routes table (cost_per_trip_inr ~ a + b x distance_km), so the objective is the trip cost in INR
  time         travel minutes of the directed route + service_min per stop (charged when the vehicle leaves
               a facility; consecutive actions at one facility are one stop)
  constraints  pickup and delivery on the same vehicle, pickup before delivery; load <= capacity at every
               stop; shift (start at base -> back at base) <= shift_min; cold-chain transfers only on
               cold-chain vehicles and at most max_cold_min between pickup and delivery (cold box)
  dropping     every transfer may be dropped at a large penalty; dropped ones are reported as unassigned
               with a reason: structural ones before solving (NO_COLD_CHAIN_VAN, OVER_CAPACITY), the rest
               after (drop_reason(): ROUTE_CLOSED / COLD_BOX_TIME / SHIFT_TOO_SHORT / UNREACHABLE when even a
               dedicated trip is impossible, else FLEET_FULL = no room left in today's shifts). A closed direct
               road is not a pre-screen reason: inside a bundle the van can bypass it through another stop.
  search       PARALLEL_CHEAPEST_INSERTION first solution, then GREEDY_DESCENT local search to a local
               optimum (deterministic: it stops by itself; time_limit_s <= 5 s is only a safety cap). Measured
               on the seed (35 transfers, 72 nodes): guided local search for the full 5 s found no cheaper plan
               than greedy descent's local optimum (0.6 s), so the deterministic option is the default.
  fallback     pure-Python cheapest-insertion construction + relocate local search. Up to
               HEURISTIC_COMPARATOR_MAX_JOBS transfers it also runs as a comparator (the better plan: more
               transfers served, then lower cost, is returned); above that only when OR-Tools fails (~n^4 cost).
  certificate  up to EXACT_MAX_JOBS transfers the exact optimum is also enumerated (exhaustive_plan()), so
               small plans (the usual approved-today case) are PROVEN optimal (solver.proved_optimal).
  baseline     one dedicated round trip per served transfer: base -> pickup -> delivery -> base with the
               cheapest compatible vehicle and the same cost model, so savings measure bundling alone.

Every route returned is re-simulated in plain Python (simulate()) and must satisfy all constraints, so a
solver bug can never produce an infeasible plan. Pure (no DB) except plan_for_db().
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.engines.geo import haversine_km

log = logging.getLogger("medrelay.routing")

SERVICE_MIN = 15.0  # loading / unloading / paperwork per stop
SHIFT_MIN = 480.0  # 8 h shift, base to base
TIME_LIMIT_S = 5.0  # wall-clock cap of the OR-Tools search
SOLUTION_LIMIT = 100_000  # bound on solutions (only matters for metaheuristics that do not stop by themselves)
DROP_PENALTY = 10**10  # paise: dropping a transfer costs more than any route could
EXACT_MAX_JOBS = 4  # up to this many transfers plan_routes also enumerates the exact optimum (<= ~0.3 s, 4 vans)
# Above this many transfers the pure-Python heuristic runs only as the fallback (OR-Tools failed), not as a
# comparator: its cost grows ~n^4 (measured on the seed fleet: 35 transfers 1.8-2.0 s, 70 transfers 9.5 s).
HEURISTIC_COMPARATOR_MAX_JOBS = 40
REASONS = {
    "NO_COLD_CHAIN_VAN": "Cold-chain medicine but no cold-chain vehicle in the fleet.",
    "OVER_CAPACITY": "The quantity exceeds the capacity of every compatible vehicle.",
    "ROUTE_CLOSED": "The road from the donor to the receiver is closed.",
    "UNREACHABLE": "No compatible vehicle can reach the donor and return to base on open roads.",
    "SHIFT_TOO_SHORT": "Even a dedicated round trip does not fit in one shift.",
    "COLD_BOX_TIME": "The direct trip is longer than the cold-box time limit.",
    "FLEET_FULL": "No vehicle time or capacity left in today's shifts; plan it for the next shift.",
}


# ---------------------------------------------------------------- pure data types


@dataclass(frozen=True)
class Job:
    """One transfer to move: qty units from `pickup` facility to `delivery` facility."""

    transfer_id: int
    pickup: int
    delivery: int
    qty: int
    cold_chain: bool = False
    medicine_id: int = 0
    status: str = "APPROVED"


@dataclass(frozen=True)
class Van:
    """A vehicle: id, code, base facility, cold-chain capability and capacity (units)."""

    id: int
    code: str
    base: int
    cold_chain: bool
    capacity: int


@dataclass(frozen=True)
class Leg:
    """Travel between two nodes: distance (km), duration (min) and whether the road is open."""

    km: float
    minutes: float
    available: bool = True


@dataclass(frozen=True)
class CostModel:
    """Trip cost: fixed INR per trip plus INR per km, fitted on the routes table (with its R^2)."""

    fixed_inr: float
    per_km_inr: float
    r2: float | None = None
    n_routes: int = 0

    def trip_cost(self, km: float) -> float:
        return self.fixed_inr + self.per_km_inr * km


@dataclass(frozen=True)
class RoutingParams:
    """Routing settings: service and shift minutes, cold-box limit (min), solver time and solution limits."""

    service_min: float = SERVICE_MIN
    shift_min: float = SHIFT_MIN
    max_cold_min: float = 240.0
    time_limit_s: float = TIME_LIMIT_S
    solution_limit: int = SOLUTION_LIMIT
    metaheuristic: str = "GREEDY_DESCENT"  # or GUIDED_LOCAL_SEARCH (runs until time_limit_s: not deterministic)


Visit = tuple[int, str]  # (job index, "P" | "D")


@dataclass
class RouteEval:
    """Feasibility and cost of one vehicle route: distance (km), duration (min), cost (INR), arrivals, loads."""

    ok: bool
    reason: str = ""
    distance_km: float = 0.0
    duration_min: float = 0.0
    cost_inr: float = 0.0
    arrivals: list[float] = field(default_factory=list)  # minute of arrival at each visit
    loads: list[int] = field(default_factory=list)  # load after each visit
    max_load: int = 0


@dataclass
class VanRoute:
    """The ordered pickup / delivery visits of one vehicle, with their evaluation."""

    van: Van
    visits: list[Visit]
    ev: RouteEval


@dataclass
class Plan:
    """A routing plan: routes, unassigned transfers with reasons, the dedicated-trip baseline, savings, solver."""

    routes: list[VanRoute]
    unassigned: list[tuple[int, str]]  # (transfer_id, reason key)
    baseline: dict[str, Any]
    savings: dict[str, Any]
    solver: dict[str, Any]


# ---------------------------------------------------------------- helpers


def leg_between(legs: Mapping[tuple[int, int], Leg], a: int, b: int) -> Leg | None:
    """The leg from node a to node b: a zero leg when a == b, None when the network has no such leg."""
    if a == b:
        return Leg(0.0, 0.0, True)
    return legs.get((a, b))


def compatible(van: Van, job: Job) -> bool:
    """True when the vehicle can carry the transfer: cold chain when needed and enough capacity."""
    return (van.cold_chain or not job.cold_chain) and job.qty <= van.capacity


def simulate(
    van: Van,
    visits: Sequence[Visit],
    jobs: Sequence[Job],
    legs: Mapping[tuple[int, int], Leg],
    cost: CostModel,
    rp: RoutingParams,
) -> RouteEval:
    """Drive the route in plain Python and check every constraint (the single source of route metrics)."""
    t = 0.0
    km = 0.0
    load = 0
    cur = van.base
    at_depot = True  # still at the base without having served a stop there
    picked: dict[int, float] = {}
    delivered: set[int] = set()
    ev = RouteEval(ok=True)
    for ji, kind in visits:
        job = jobs[ji]
        if not compatible(van, job):
            return RouteEval(False, "VEHICLE")
        fac = job.pickup if kind == "P" else job.delivery
        if fac != cur:
            if not at_depot:
                t += rp.service_min
            leg = leg_between(legs, cur, fac)
            if leg is None or not leg.available:
                return RouteEval(False, "ROUTE_CLOSED")
            t += leg.minutes
            km += leg.km
            cur = fac
        at_depot = False
        ev.arrivals.append(round(t, 1))
        if kind == "P":
            if ji in picked:
                return RouteEval(False, "ORDER")
            picked[ji] = t
            load += job.qty
        else:
            if ji not in picked or ji in delivered:
                return RouteEval(False, "ORDER")
            delivered.add(ji)
            load -= job.qty
            if job.cold_chain and t - picked[ji] > rp.max_cold_min + 1e-6:
                return RouteEval(False, "COLD_BOX_TIME")
        if load > van.capacity:
            return RouteEval(False, "CAPACITY")
        ev.loads.append(load)
        ev.max_load = max(ev.max_load, load)
    if set(picked) != delivered:
        return RouteEval(False, "ORDER")
    if visits:
        t += rp.service_min
        leg = leg_between(legs, cur, van.base)
        if leg is None or not leg.available:
            return RouteEval(False, "ROUTE_CLOSED")
        t += leg.minutes
        km += leg.km
    if t > rp.shift_min + 1e-6:
        return RouteEval(False, "SHIFT")
    ev.distance_km = round(km, 2)
    ev.duration_min = round(t, 1)
    ev.cost_inr = round(cost.trip_cost(km), 2) if visits else 0.0
    return ev


def unload_first(visits: Sequence[Visit], jobs: Sequence[Job]) -> list[Visit]:
    """Within each run of consecutive actions at one facility, deliveries before pickups (unload, then load).
    Always feasible and never worse: a transfer's pickup and delivery are at different facilities, arrival times
    are unchanged and the peak load can only fall."""
    out: list[Visit] = []
    block: list[Visit] = []

    def fac_of(v: Visit) -> int:
        return jobs[v[0]].pickup if v[1] == "P" else jobs[v[0]].delivery

    for v in visits:
        if block and fac_of(block[-1]) != fac_of(v):
            out.extend(sorted(block, key=lambda x: 0 if x[1] == "D" else 1))  # stable: keeps order otherwise
            block = []
        block.append(v)
    out.extend(sorted(block, key=lambda x: 0 if x[1] == "D" else 1))
    return out


def dedicated_trip(
    job: Job,
    ji: int,
    vans: Sequence[Van],
    jobs: Sequence[Job],
    legs: Mapping[tuple[int, int], Leg],
    cost: CostModel,
    rp: RoutingParams,
) -> tuple[Van, RouteEval] | None:
    """Cheapest feasible base -> pickup -> delivery -> base trip over the compatible vehicles."""
    best: tuple[Van, RouteEval] | None = None
    for v in sorted(vans, key=lambda x: x.id):
        ev = simulate(v, [(ji, "P"), (ji, "D")], jobs, legs, cost, rp)
        if ev.ok and (best is None or ev.cost_inr < best[1].cost_inr - 1e-9):
            best = (v, ev)
    return best


def prescreen(job: Job, vans: Sequence[Van]) -> str | None:
    """Structural reasons no vehicle can ever carry the transfer (None otherwise). Road, shift and cold-box
    problems are NOT decided here: inside a bundle a closed direct road can be bypassed through another
    stop, so the solver decides and drop_reason() explains what it could not place."""
    typed = [v for v in vans if v.cold_chain or not job.cold_chain]
    if not typed:
        return "NO_COLD_CHAIN_VAN"
    if not any(job.qty <= v.capacity for v in typed):
        return "OVER_CAPACITY"
    return None


def drop_reason(
    job: Job,
    ji: int,
    vans: Sequence[Van],
    jobs: Sequence[Job],
    legs: Mapping[tuple[int, int], Leg],
    cost: CostModel,
    rp: RoutingParams,
) -> str:
    """Why the solver left a (structurally possible) transfer unassigned."""
    if dedicated_trip(job, ji, vans, jobs, legs, cost, rp) is not None:
        return "FLEET_FULL"  # it fits alone: today's shifts are full
    direct = leg_between(legs, job.pickup, job.delivery)
    if direct is None or not direct.available:
        return "ROUTE_CLOSED"
    if job.cold_chain and direct.minutes + rp.service_min > rp.max_cold_min + 1e-6:
        return "COLD_BOX_TIME"
    reasons = {simulate(v, [(ji, "P"), (ji, "D")], jobs, legs, cost, rp).reason for v in vans if compatible(v, job)}
    return "SHIFT_TOO_SHORT" if "SHIFT" in reasons else "UNREACHABLE"


def fit_cost_model(rows: Sequence[tuple[float, float]]) -> CostModel:
    """Least-squares fit of cost_per_trip_inr = fixed + per_km x distance_km over the routes table."""
    pts = [(float(km), float(c)) for km, c in rows if km is not None and c is not None and km > 0]
    if not pts:
        return CostModel(0.0, 0.0, None, 0)
    n = len(pts)
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    if sxx <= 1e-9:  # one distance only: no intercept can be identified
        return CostModel(0.0, round(my / mx, 4) if mx > 0 else 0.0, None, n)
    b = sum((p[0] - mx) * (p[1] - my) for p in pts) / sxx
    a = my - b * mx
    if a < 0 or b < 0:  # keep the model physical
        return CostModel(0.0, round(my / mx, 4) if mx > 0 else 0.0, None, n)
    sst = sum((p[1] - my) ** 2 for p in pts)
    sse = sum((p[1] - (a + b * p[0])) ** 2 for p in pts)
    r2 = 1.0 - sse / sst if sst > 1e-9 else 1.0
    return CostModel(round(a, 2), round(b, 4), round(r2, 5), n)


# ---------------------------------------------------------------- fallback heuristic


def _total(
    routes: Mapping[int, list[Visit]],
    vans_by: Mapping[int, Van],
    jobs: Sequence[Job],
    legs: Mapping[tuple[int, int], Leg],
    cost: CostModel,
    rp: RoutingParams,
) -> float:
    """Plan cost; +inf when any route is infeasible (e.g. removing a stop leaves a closed direct road)."""
    total = 0.0
    for v, seq in routes.items():
        if seq:
            ev = simulate(vans_by[v], seq, jobs, legs, cost, rp)
            if not ev.ok:
                return math.inf
            total += ev.cost_inr
    return total


def _best_insertion(
    ji: int,
    routes: Mapping[int, list[Visit]],
    vans: Sequence[Van],
    jobs: Sequence[Job],
    legs: Mapping[tuple[int, int], Leg],
    cost: CostModel,
    rp: RoutingParams,
) -> tuple[float, int, list[Visit]] | None:
    best: tuple[float, int, list[Visit]] | None = None
    for v in sorted(vans, key=lambda x: (x.cold_chain, x.id)):  # on a tie, a normal van before a cold-chain one
        if not compatible(v, jobs[ji]):
            continue
        seq = routes[v.id]
        base = simulate(v, seq, jobs, legs, cost, rp).cost_inr if seq else 0.0
        n = len(seq)
        for i in range(n + 1):
            for k in range(i, n + 1):
                new = seq[:i] + [(ji, "P")] + seq[i:k] + [(ji, "D")] + seq[k:]
                ev = simulate(v, new, jobs, legs, cost, rp)
                if not ev.ok:
                    continue
                delta = ev.cost_inr - base
                if best is None or delta < best[0] - 1e-9:
                    best = (delta, v.id, new)
    return best


def solve_heuristic(
    jobs: Sequence[Job],
    idx: Sequence[int],
    vans: Sequence[Van],
    legs: Mapping[tuple[int, int], Leg],
    cost: CostModel,
    rp: RoutingParams,
) -> tuple[dict[int, list[Visit]], list[int]]:
    """Cheapest insertion (hardest = most expensive dedicated trip first), then relocate moves until no
    improvement. Deterministic. Returns (routes by vehicle id, dropped job indices)."""
    vans = sorted(vans, key=lambda v: v.id)
    vans_by = {v.id: v for v in vans}
    routes: dict[int, list[Visit]] = {v.id: [] for v in vans}
    solo = {ji: dedicated_trip(jobs[ji], ji, vans, jobs, legs, cost, rp) for ji in idx}

    def solo_cost(ji: int) -> float:
        trip = solo[ji]
        return trip[1].cost_inr if trip else 0.0

    order = sorted(idx, key=lambda ji: (-solo_cost(ji), jobs[ji].transfer_id))
    dropped: list[int] = []
    for ji in order:
        best = _best_insertion(ji, routes, vans, jobs, legs, cost, rp)
        if best is None:
            dropped.append(ji)
            continue
        routes[best[1]] = best[2]
    for _ in range(3 * max(1, len(idx))):  # relocate local search: remove a job and re-insert it best
        improved = False
        for ji in sorted({j for seq in routes.values() for j, _k in seq}, key=lambda j: jobs[j].transfer_id):
            cur = _total(routes, vans_by, jobs, legs, cost, rp)
            trial = {v: [x for x in seq if x[0] != ji] for v, seq in routes.items()}
            best = _best_insertion(ji, trial, vans, jobs, legs, cost, rp)
            if best is None:
                continue
            trial[best[1]] = best[2]
            if _total(trial, vans_by, jobs, legs, cost, rp) < cur - 1e-6:
                routes = trial
                improved = True
        if not improved:
            break
    return routes, dropped


# ---------------------------------------------------------------- OR-Tools VRP-PD

_STATUS = {
    0: "NOT_SOLVED",
    1: "SUCCESS",
    2: "PARTIAL_SUCCESS_LOCAL_OPTIMUM_NOT_REACHED",
    3: "FAIL",
    4: "FAIL_TIMEOUT",
    5: "INVALID",
    6: "INFEASIBLE",
    7: "OPTIMAL",
}


def _arc_matrices(
    node_fac: Sequence[int],
    node_kind: Sequence[str],
    legs: Mapping[tuple[int, int], Leg],
    cost: CostModel,
    rp: RoutingParams,
    big: int,
) -> tuple[list[list[bool]], list[list[int]], list[list[int]]]:
    """Node-indexed (allowed, cost in paise, time in seconds incl. service) matrices for OR-Tools.
    A missing or closed leg is not allowed and costs `big`."""
    n = len(node_fac)
    service_s = int(math.ceil(rp.service_min * 60))
    ok_m = [[True] * n for _ in range(n)]
    cost_m = [[0] * n for _ in range(n)]
    time_m = [[0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            lg = leg_between(legs, node_fac[i], node_fac[j])
            if lg is None or not lg.available:
                ok_m[i][j] = False
                cost_m[i][j] = big
                time_m[i][j] = big
                continue
            cost_m[i][j] = int(round(cost.per_km_inr * lg.km * 100))  # paise
            svc = 0
            if node_kind[i] != "DEPOT" and (node_fac[i] != node_fac[j] or node_kind[j] == "DEPOT"):
                svc = service_s
            time_m[i][j] = int(math.ceil(lg.minutes * 60 - 1e-9)) + svc  # ceil: OR-Tools-feasible => feasible
    return ok_m, cost_m, time_m


def _node_load(jobs: Sequence[Job], node_job: Sequence[int | None], node_kind: Sequence[str], k: int) -> int:
    """Load change at routing node k: +qty at a pickup, -qty at a delivery, 0 at a depot."""
    jk = node_job[k]
    if jk is None:
        return 0
    return jobs[jk].qty if node_kind[k] == "P" else -jobs[jk].qty


def solve_ortools(
    jobs: Sequence[Job],
    idx: Sequence[int],
    vans: Sequence[Van],
    legs: Mapping[tuple[int, int], Leg],
    cost: CostModel,
    rp: RoutingParams,
) -> tuple[dict[int, list[Visit]], list[int], dict[str, Any]] | None:
    """Pickup-and-delivery VRP with OR-Tools routing. None when no solution is found."""
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    vans = sorted(vans, key=lambda v: v.id)
    depots = sorted({v.base for v in vans})
    node_fac: list[int] = list(depots)
    node_job: list[int | None] = [None] * len(depots)
    node_kind: list[str] = ["DEPOT"] * len(depots)
    p_node: dict[int, int] = {}
    d_node: dict[int, int] = {}
    for ji in idx:
        p_node[ji] = len(node_fac)
        node_fac.append(jobs[ji].pickup)
        node_job.append(ji)
        node_kind.append("P")
        d_node[ji] = len(node_fac)
        node_fac.append(jobs[ji].delivery)
        node_job.append(ji)
        node_kind.append("D")
    n = len(node_fac)
    big = 10**9
    ok_m, cost_m, time_m = _arc_matrices(node_fac, node_kind, legs, cost, rp, big)
    starts = [depots.index(v.base) for v in vans]
    manager = pywrapcp.RoutingIndexManager(n, len(vans), starts, starts)
    routing = pywrapcp.RoutingModel(manager)
    solver = routing.solver()

    loads = [_node_load(jobs, node_job, node_kind, k) for k in range(n)]
    # node-indexed matrices evaluated in C++ (no Python callback per arc evaluation)
    ccb = routing.RegisterTransitMatrix(cost_m)
    routing.SetArcCostEvaluatorOfAllVehicles(ccb)
    # Uniform fixed cost per van used. The cold-van tie-break is applied when candidate plans are compared and in
    # the heuristic / enumeration, not here: measured on the seed's 35-transfer instance, a Rs 1 premium in the
    # OR-Tools objective steered greedy descent to a 1.2% dearer local optimum (Rs 11,673.94 vs 11,537.14).
    routing.SetFixedCostOfAllVehicles(int(round(cost.fixed_inr * 100)))
    tcb = routing.RegisterTransitMatrix(time_m)
    shift_s = int(math.floor(rp.shift_min * 60))
    routing.AddDimension(tcb, 0, shift_s, True, "Time")
    tdim = routing.GetDimensionOrDie("Time")
    lcb = routing.RegisterUnaryTransitVector(loads)
    routing.AddDimensionWithVehicleCapacity(lcb, 0, [int(v.capacity) for v in vans], True, "Load")
    max_cold_s = int(math.floor(rp.max_cold_min * 60))
    for ji in idx:
        pi, di = manager.NodeToIndex(p_node[ji]), manager.NodeToIndex(d_node[ji])
        routing.AddPickupAndDelivery(pi, di)
        solver.Add(routing.VehicleVar(pi) == routing.VehicleVar(di))
        solver.Add(tdim.CumulVar(pi) <= tdim.CumulVar(di))
        allowed = [k for k, v in enumerate(vans) if compatible(v, jobs[ji])]
        routing.VehicleVar(pi).SetValues([-1, *allowed])  # -1 = dropped; cold chain / capacity compatible
        routing.VehicleVar(di).SetValues([-1, *allowed])
        if jobs[ji].cold_chain:
            solver.Add(tdim.CumulVar(di) - tdim.CumulVar(pi) <= max_cold_s)
        routing.AddDisjunction([pi], DROP_PENALTY)
        routing.AddDisjunction([di], DROP_PENALTY)
    total_idx = manager.GetNumberOfIndices()
    for i in range(routing.Size()):  # closed directed roads are forbidden arcs
        ni = manager.IndexToNode(i)
        for j in range(total_idx):
            if i != j and not ok_m[ni][manager.IndexToNode(j)]:
                routing.NextVar(i).RemoveValue(j)

    sp = pywrapcp.DefaultRoutingSearchParameters()
    sp.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    sp.local_search_metaheuristic = getattr(routing_enums_pb2.LocalSearchMetaheuristic, rp.metaheuristic)
    sp.time_limit.FromMilliseconds(int(max(0.1, min(rp.time_limit_s, TIME_LIMIT_S)) * 1000))
    sp.solution_limit = int(rp.solution_limit)
    t0 = time.perf_counter()
    sol = routing.SolveWithParameters(sp)
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    status = _STATUS.get(int(routing.status()), str(routing.status()))
    if sol is None:
        return None
    routes: dict[int, list[Visit]] = {}
    served: set[int] = set()
    for k, v in enumerate(vans):
        seq: list[Visit] = []
        i = routing.Start(k)
        while not routing.IsEnd(i):
            i = sol.Value(routing.NextVar(i))
            node = manager.IndexToNode(i)
            ji = node_job[node]
            if ji is not None and not routing.IsEnd(i):
                seq.append((ji, node_kind[node]))
                served.add(ji)
        routes[v.id] = seq
    dropped = [ji for ji in idx if ji not in served]
    info = {
        "status": status,
        "ms": ms,
        "objective_paise": int(sol.ObjectiveValue()),
        "nodes": n,
        "vehicles": len(vans),
        "time_limit_s": round(min(rp.time_limit_s, TIME_LIMIT_S), 2),
        "metaheuristic": rp.metaheuristic,
    }
    return routes, dropped, info


# ---------------------------------------------------------------- exact search (validation only)


def _pd_sequences(js: Sequence[int]) -> list[list[Visit]]:
    """All visit orders of the jobs `js` with each pickup before its delivery ((2k)! / 2^k orders)."""
    out: list[list[Visit]] = []

    def rec(seq: list[Visit], open_: set[int], todo: set[int]) -> None:
        if not open_ and not todo:
            out.append(list(seq))
            return
        for ji in sorted(todo):
            seq.append((ji, "P"))
            rec(seq, open_ | {ji}, todo - {ji})
            seq.pop()
        for ji in sorted(open_):
            seq.append((ji, "D"))
            rec(seq, open_ - {ji}, todo)
            seq.pop()

    rec([], set(), set(js))
    return out


def exhaustive_plan(
    jobs: Sequence[Job],
    vans: Sequence[Van],
    legs: Mapping[tuple[int, int], Leg],
    cost: CostModel,
    rp: RoutingParams | None = None,
    idx: Sequence[int] | None = None,
) -> tuple[int, float, dict[int, list[Visit]]]:
    """Exact optimum of the routing model by enumeration, for TINY instances (<= EXACT_MAX_JOBS transfers):
    every assignment of transfers to vehicles (or dropped) x every pickup-before-delivery visit order per
    vehicle, each scored by simulate(). Returns (max transfers served, min cost INR among plans serving that
    many, routes by vehicle id). Used by plan_routes() as a certificate and by the validation tests."""
    import itertools

    rp = rp or RoutingParams()
    vans = sorted(vans, key=lambda v: v.id)
    ids = list(range(len(jobs))) if idx is None else list(idx)
    memo: dict[tuple[int, tuple[int, ...]], tuple[float, list[Visit]] | None] = {}

    def van_best(vi: int, js: tuple[int, ...]) -> tuple[float, list[Visit]] | None:
        key = (vi, js)
        if key not in memo:
            best: tuple[float, list[Visit]] | None = None
            for seq in _pd_sequences(js):
                ev = simulate(vans[vi], seq, jobs, legs, cost, rp)
                if ev.ok and (best is None or ev.cost_inr < best[0] - 1e-9):
                    best = (ev.cost_inr, seq)
            memo[key] = best
        return memo[key]

    best_served, best_cost, best_cold = 0, 0.0, 0
    best_routes: dict[int, list[Visit]] = {v.id: [] for v in vans}
    for assign in itertools.product(range(-1, len(vans)), repeat=len(ids)):
        total = 0.0
        routes: dict[int, list[Visit]] = {v.id: [] for v in vans}
        feasible = True
        for vi in range(len(vans)):
            js = tuple(j for j, a in zip(ids, assign, strict=True) if a == vi)
            if not js:
                continue
            got = van_best(vi, js)
            if got is None:
                feasible = False
                break
            total += got[0]
            routes[vans[vi].id] = list(got[1])
        if not feasible:
            continue
        served = sum(1 for a in assign if a >= 0)
        cold = sum(1 for v in vans if v.cold_chain and routes[v.id])
        if served > best_served or (
            served == best_served
            and (total < best_cost - 1e-6 or (abs(total - best_cost) <= 1e-6 and cold < best_cold))
        ):
            best_served, best_cost, best_routes, best_cold = served, total, routes, cold
    return best_served, round(best_cost, 2), best_routes


# ---------------------------------------------------------------- the planner (pure)


@dataclass(frozen=True)
class _Instance:
    """One routing problem: transfers, vehicles (sorted by id), legs, trip cost model and settings."""

    jobs: Sequence[Job]
    vans: Sequence[Van]
    legs: Mapping[tuple[int, int], Leg]
    cost: CostModel
    rp: RoutingParams


def _prescreen_all(pi: _Instance) -> tuple[list[int], list[tuple[int, str]]]:
    """Indices of the transfers some vehicle could serve, and (transfer id, reason key) for the others."""
    unassigned: list[tuple[int, str]] = []
    idx: list[int] = []
    for ji, job in enumerate(pi.jobs):
        why = prescreen(job, pi.vans)
        if why is None:
            idx.append(ji)
        else:
            unassigned.append((job.transfer_id, why))
    return idx, unassigned


def _ortools_checked(
    pi: _Instance, idx: list[int], vans_by: dict[int, Van]
) -> tuple[tuple[dict[int, list[Visit]], list[int], dict[str, Any]] | None, str | None]:
    """OR-Tools routes for the transfers in idx, or None and the reason when the solver fails or one of its
    routes fails re-simulation (the caller then falls back to the heuristic)."""
    ort: tuple[dict[int, list[Visit]], list[int], dict[str, Any]] | None = None
    ort_error = None
    try:
        ort = solve_ortools(pi.jobs, idx, pi.vans, pi.legs, pi.cost, pi.rp)
    except Exception as exc:  # fall back to the heuristic (logged)
        log.exception("OR-Tools routing failed")
        ort_error = f"{type(exc).__name__}: {exc}"
    if ort is not None and not all(
        simulate(vans_by[v], seq, pi.jobs, pi.legs, pi.cost, pi.rp).ok for v, seq in ort[0].items() if seq
    ):
        log.error("OR-Tools returned a route that fails re-simulation; using the heuristic")
        ort_error = "route failed re-simulation"
        ort = None
    return ort, ort_error


def _candidates(
    ort: tuple[dict[int, list[Visit]], list[int], dict[str, Any]] | None,
    heur: tuple[dict[int, list[Visit]], list[int]] | None,
    exact: tuple[int, float, dict[int, list[Visit]]] | None,
    idx: list[int],
) -> list[tuple[str, dict[int, list[Visit]], list[int]]]:
    """(method, routes, dropped job indices) of every solver that ran, in tie-break order."""
    cands = []
    if ort is not None:
        cands.append(("OR-Tools routing (pickup-and-delivery VRP, cheapest insertion + local search)", ort[0], ort[1]))
    if heur is not None:
        cands.append(("cheapest-insertion + relocate heuristic", heur[0], heur[1]))
    if exact is not None:
        served_ids = {ji for seq in exact[2].values() for ji, _k in seq}
        cands.append(("exact enumeration (proven optimal)", exact[2], [ji for ji in idx if ji not in served_ids]))
    return cands


def _dedicated_baseline(pi: _Instance, served: list[int]) -> tuple[float, float, float, int]:
    """Distance (km), duration (min) and cost (INR) of one dedicated round trip per served transfer, and how
    many transfers were served only by bundling (no feasible dedicated trip)."""
    base_km = base_min = base_inr = 0.0
    only_bundled = 0  # served only thanks to bundling (no feasible dedicated trip): no baseline cost
    for ji in served:
        dt = dedicated_trip(pi.jobs[ji], ji, pi.vans, pi.jobs, pi.legs, pi.cost, pi.rp)
        if dt is None:
            only_bundled += 1
            continue
        base_km += dt[1].distance_km
        base_min += dt[1].duration_min
        base_inr += dt[1].cost_inr
    return base_km, base_min, base_inr, only_bundled


def plan_routes(
    jobs: Sequence[Job],
    vans: Sequence[Van],
    legs: Mapping[tuple[int, int], Leg],
    cost: CostModel,
    rp: RoutingParams | None = None,
    *,
    method: str = "auto",
) -> Plan:
    """Bundle transfers into multi-stop vehicle routes. method: auto (OR-Tools + heuristic comparator, plus
    exact enumeration up to EXACT_MAX_JOBS transfers; the best plan wins), ortools, heuristic."""
    rp = rp or RoutingParams()
    vans = sorted(vans, key=lambda v: v.id)
    vans_by = {v.id: v for v in vans}
    pi = _Instance(jobs, vans, legs, cost, rp)
    idx, unassigned = _prescreen_all(pi)

    comparator = method == "heuristic" or (method == "auto" and len(idx) <= HEURISTIC_COMPARATOR_MAX_JOBS)
    t0 = time.perf_counter()
    heur = solve_heuristic(jobs, idx, vans, legs, cost, rp) if (idx and comparator) else None
    heur_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    ort: tuple[dict[int, list[Visit]], list[int], dict[str, Any]] | None = None
    ort_error = None
    if idx and method in ("auto", "ortools"):
        ort, ort_error = _ortools_checked(pi, idx, vans_by)
        if ort is None and heur is None:  # fallback (also above the comparator cap)
            t0 = time.perf_counter()
            heur = solve_heuristic(jobs, idx, vans, legs, cost, rp)
            heur_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    exact: tuple[int, float, dict[int, list[Visit]]] | None = None
    exact_ms = 0.0
    if idx and method == "auto" and len(idx) <= EXACT_MAX_JOBS:
        t1 = time.perf_counter()
        exact = exhaustive_plan(jobs, vans, legs, cost, rp, idx)
        exact_ms = round((time.perf_counter() - t1) * 1000.0, 1)

    def score(routes: Mapping[int, list[Visit]], dropped: list[int]) -> tuple[int, float, int]:
        """(dropped, cost INR, cold-chain vans used): fewer dropped, then cheaper, then cold vans kept free."""
        total = _total(routes, vans_by, jobs, legs, cost, rp)
        cold = sum(1 for v, seq in routes.items() if seq and vans_by[v].cold_chain)
        return (len(dropped), round(total, 2) if math.isfinite(total) else total, cold)

    chosen_routes: dict[int, list[Visit]] = {v.id: [] for v in vans}
    dropped: list[int] = []
    solver: dict[str, Any] = {"status": "NO_TRANSFERS", "ms": 0.0, "method": "none", "heuristic_ms": heur_ms}
    if idx:
        cands = _candidates(ort, heur, exact, idx)
        cands = [c for c in cands if math.isfinite(score(c[1], c[2])[1])]  # every route re-simulated feasible
        if not cands:  # pragma: no cover - construction only ever inserts feasibly
            raise RuntimeError("no feasible routing plan")
        best = min(cands, key=lambda c: score(c[1], c[2]))  # first listed wins ties: OR-Tools, heuristic, exact
        chosen_routes, dropped = best[1], best[2]
        method_ms = {"OR-Tools": ort[2]["ms"] if ort is not None else 0.0, "cheapest": heur_ms, "exact": exact_ms}
        solver = {
            "status": ort[2]["status"] if ort is not None else "HEURISTIC",
            "method": best[0],
            "ms": round(next((v for k, v in method_ms.items() if best[0].startswith(k)), 0.0), 1),
            "total_ms": round(sum(method_ms.values()), 1),
            "heuristic_ms": heur_ms,
        }
        if ort is not None:
            solver.update({k: ort[2][k] for k in ("nodes", "vehicles", "time_limit_s", "metaheuristic")})
            solver["ortools_ms"] = ort[2]["ms"]
            solver["ortools_cost_inr"] = round(score(ort[0], ort[1])[1], 2)
            solver["ortools_dropped"] = len(ort[1])
        if heur is not None:
            solver["heuristic_cost_inr"] = round(score(heur[0], heur[1])[1], 2)
            solver["heuristic_dropped"] = len(heur[1])
        elif method == "auto":
            solver["heuristic_skipped"] = True  # more than HEURISTIC_COMPARATOR_MAX_JOBS transfers: fallback only
        if exact is not None:
            chosen = score(chosen_routes, dropped)
            solver.update(
                exact_cost_inr=exact[1],
                exact_served=exact[0],
                exact_ms=exact_ms,
                proved_optimal=bool(len(idx) - chosen[0] == exact[0] and chosen[1] <= exact[1] + 0.05),
            )
        else:
            solver["proved_optimal"] = None  # too large to enumerate
    if ort_error:
        solver["ortools_error"] = ort_error
    for ji in dropped:
        unassigned.append((jobs[ji].transfer_id, drop_reason(jobs[ji], ji, vans, jobs, legs, cost, rp)))

    chosen_routes = {v: unload_first(seq, jobs) for v, seq in chosen_routes.items()}
    routes = [
        VanRoute(vans_by[v], seq, simulate(vans_by[v], seq, jobs, legs, cost, rp))
        for v, seq in sorted(chosen_routes.items())
        if seq
    ]
    served = [ji for r in routes for ji, kind in r.visits if kind == "P"]
    base_km, base_min, base_inr, only_bundled = _dedicated_baseline(pi, served)
    plan_km = sum(r.ev.distance_km for r in routes)
    plan_min = sum(r.ev.duration_min for r in routes)
    plan_inr = sum(r.ev.cost_inr for r in routes)
    baseline = {
        "trips": len(served) - only_bundled,
        "distance_km": round(base_km, 1),
        "duration_min": round(base_min, 1),
        "cost_inr": round(base_inr, 2),
        "served_only_by_bundling": only_bundled,
    }
    savings = {
        "km": round(base_km - plan_km, 1),
        "km_pct": round(100.0 * (base_km - plan_km) / base_km, 1) if base_km else 0.0,
        "minutes": round(base_min - plan_min, 1),
        "inr": round(base_inr - plan_inr, 2),
        "inr_pct": round(100.0 * (base_inr - plan_inr) / base_inr, 1) if base_inr else 0.0,
        "trips": len(served) - only_bundled - len(routes),
    }
    solver["plan_cost_inr"] = round(plan_inr, 2)
    return Plan(routes, unassigned, baseline, savings, solver)


# ---------------------------------------------------------------- DB adapter + serialiser


def plan_for_db(session: Any, *, include_proposed: bool = False, method: str = "auto") -> dict[str, Any]:
    """Build today's bundled vehicle plan from the DB (APPROVED transfers, optionally PROPOSED too)."""
    from sqlalchemy import select

    from app.db.models import Route, TransferProposal, Vehicle
    from app.engines.common import get_sim_date
    from app.engines.params import load_params
    from app.engines.refs import facility_ref_geo, load_refs, medicine_ref

    params = load_params(session)
    facs, meds = load_refs(session)
    statuses = ["APPROVED", "PROPOSED"] if include_proposed else ["APPROVED"]
    transfers = list(
        session.scalars(
            select(TransferProposal).where(TransferProposal.status.in_(statuses)).order_by(TransferProposal.id)
        )
    )
    jobs = [
        Job(
            t.id,
            t.from_facility_id,
            t.to_facility_id,
            int(t.qty),
            bool(meds[t.medicine_id].cold_chain) if t.medicine_id in meds else False,
            t.medicine_id,
            t.status,
        )
        for t in transfers
    ]
    vans = [
        Van(v.id, v.code, v.base_facility_id, bool(v.cold_chain), int(v.capacity_units))
        for v in session.scalars(select(Vehicle).order_by(Vehicle.id))
    ]
    route_rows = list(session.scalars(select(Route)))
    cost = fit_cost_model([(r.distance_km, r.cost_per_trip_inr) for r in route_rows])
    legs: dict[tuple[int, int], Leg] = {
        (r.from_facility_id, r.to_facility_id): Leg(float(r.distance_km), float(r.travel_minutes), bool(r.available))
        for r in route_rows
    }
    fids = {j.pickup for j in jobs} | {j.delivery for j in jobs} | {v.base for v in vans}
    for a in fids:
        for b in fids:
            if a != b and (a, b) not in legs and a in facs and b in facs:
                rev = legs.get((b, a))
                if rev is not None:
                    legs[(a, b)] = rev
                else:  # no routes row: straight line x road factor at the average speed (estimated)
                    km = haversine_km(facs[a].lat, facs[a].lon, facs[b].lat, facs[b].lon) * params.road_factor
                    legs[(a, b)] = Leg(round(km, 1), round(km / max(params.avg_speed_kmh, 1e-6) * 60.0, 1), True)
    rp = RoutingParams(
        max_cold_min=float(params.max_cold_chain_hours) * 60.0,
        time_limit_s=min(TIME_LIMIT_S, float(params.opt_time_limit_s)),
    )
    plan = plan_routes(jobs, vans, legs, cost, rp, method=method)
    by_tid = {t.id: t for t in transfers}

    def med_item(ji: int) -> dict[str, Any]:
        j = jobs[ji]
        m = medicine_ref(meds.get(j.medicine_id))
        return {
            "transfer_id": j.transfer_id,
            "medicine": m,
            "qty": j.qty,
            "cold_chain": j.cold_chain,
            "status": j.status,
        }

    vehicles_out: list[dict[str, Any]] = []
    for r in plan.routes:
        stops: list[dict[str, Any]] = []
        for k, (ji, kind) in enumerate(r.visits):
            j = jobs[ji]
            fac = j.pickup if kind == "P" else j.delivery
            action = "PICKUP" if kind == "P" else "DELIVERY"
            if stops and stops[-1]["_fac"] == fac and stops[-1]["action"] == action:
                st = stops[-1]
                st["transfer_ids"].append(j.transfer_id)
                st["medicines"].append(med_item(ji))
                st["load_after"] = r.ev.loads[k]
                continue
            stops.append(
                {
                    "_fac": fac,
                    "seq": len(stops) + 1,
                    "facility": facility_ref_geo(facs.get(fac)),
                    "action": action,
                    "transfer_ids": [j.transfer_id],
                    "medicines": [med_item(ji)],
                    "arrive_minute": r.ev.arrivals[k],
                    "load_after": r.ev.loads[k],
                }
            )
        for st in stops:
            st.pop("_fac")
        vehicles_out.append(
            {
                "vehicle": {
                    "id": r.van.id,
                    "code": r.van.code,
                    "cold_chain": r.van.cold_chain,
                    "capacity_units": r.van.capacity,
                    "base": facility_ref_geo(facs.get(r.van.base)),
                },
                "stops": stops,
                "transfers": len([1 for _ji, kind in r.visits if kind == "P"]),
                "distance_km": round(r.ev.distance_km, 1),
                "duration_min": r.ev.duration_min,
                "cost_inr": round(r.ev.cost_inr, 2),
                "max_load": r.ev.max_load,
                "utilisation_pct": round(100.0 * r.ev.max_load / r.van.capacity, 1) if r.van.capacity else 0.0,
                "shift_used_pct": round(100.0 * r.ev.duration_min / rp.shift_min, 1),
            }
        )
    used = {r.van.id for r in plan.routes}
    idle = [
        {
            "id": v.id,
            "code": v.code,
            "cold_chain": v.cold_chain,
            "capacity_units": v.capacity,
            "base": facility_ref_geo(facs.get(v.base)),
        }
        for v in vans
        if v.id not in used
    ]
    unassigned = []
    for tid, key in plan.unassigned:
        t = by_tid.get(tid)
        unassigned.append(
            {
                "transfer_id": tid,
                "reason_key": key,
                "reason": REASONS.get(key, key),
                "status": t.status if t else None,
                "qty": t.qty if t else None,
                "medicine": medicine_ref(meds.get(t.medicine_id)) if t else None,
                "from_facility": facility_ref_geo(facs.get(t.from_facility_id)) if t else None,
                "to_facility": facility_ref_geo(facs.get(t.to_facility_id)) if t else None,
            }
        )
    plan_totals = {
        "vehicles_used": len(plan.routes),
        "transfers": sum(v["transfers"] for v in vehicles_out),
        "distance_km": round(sum(v["distance_km"] for v in vehicles_out), 1),
        "duration_min": round(sum(v["duration_min"] for v in vehicles_out), 1),
        "cost_inr": round(sum(v["cost_inr"] for v in vehicles_out), 2),
    }
    return {
        "sim_date": get_sim_date(session).isoformat(),
        "include_proposed": include_proposed,
        "transfers_considered": len(jobs),
        "vehicles": vehicles_out,
        "idle_vehicles": idle,
        "unassigned": unassigned,
        "totals": plan_totals,
        "baseline": {
            **plan.baseline,
            "method": "one dedicated round trip per served transfer: base -> pickup -> "
            "delivery -> base, cheapest compatible vehicle, same cost model",
        },
        "savings": plan.savings,
        "solver": plan.solver,
        "cost_model": {
            "fixed_inr": cost.fixed_inr,
            "per_km_inr": cost.per_km_inr,
            "r2": cost.r2,
            "fitted_on_routes": cost.n_routes,
            "method": "least squares: routes.cost_per_trip_inr = fixed + per_km x distance_km",
        },
        "params": {
            "service_min": rp.service_min,
            "shift_min": rp.shift_min,
            "max_cold_chain_min": rp.max_cold_min,
            "time_limit_s": rp.time_limit_s,
            "metaheuristic": rp.metaheuristic,
        },
    }
