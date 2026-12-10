"""Redistribution optimiser -- pipeline step "optimise".

Per medicine, an OR-Tools CP-SAT model chooses integer units x[b,j] of donor batch b for
receiver j and boolean trips y[i,j] (donor facility i -> receiver j):

    need_j = max(0, P90 demand over H + safety_j - on_hand_j - incoming_j within H)
    sum_j x[b,j] <= shareable_b                       (donor keeps its own needs)
    sum_b x[b,j] <= need_j + small_buffer_j           (no flooding of the receiver)
    x[b,j] <= dailyP50_j * (days_to_expiry_b - transit_days(i,j) - min_shelf)    (usable in time)
    cold chain => route.cold_chain_ok, travel hours <= max, receiver fridge present and online
    distance(i,j) <= max_km, route available; x >= min_qty * used; x <= M * y
    sum of x out of donor i <= on_hand_i - committed_out_i - safety_stock_i   (hard rule: safety stock)
    minimise alpha*VED*sum unmet + beta*sum expected_waste + gamma*sum trip_cost*y + delta*sum y

Cold-chain failure: a facility whose fridge is offline cannot keep cold-chain stock. Its
cold-chain batches (surplus reason COLD_CHAIN) are evacuated: it keeps no safety stock of them, it is
a donor even when at risk, it is never a receiver of cold-chain stock, every unit left behind costs
10 x an unmet unit (alpha x VED x 10, plus beta) so moving it is top priority, and any
cold-chain-capable receiver with a working fridge may take it up to its need + small buffer (even with
no need of its own). All other constraints (shelf life, usable before expiry, cold route, distance,
receiver not flooded) still apply.

A greedy heuristic (needs by urgency x VED; donors near-expiry first, then distance) is the fallback
when CP-SAT is unavailable or finds no solution. solve_medicine() is pure (no DB): it is used by the
pipeline step, the property tests and the impact simulator. build_checks() is the single source of
the per-proposal constraint checklist (also used by app.services.transfers for live re-checks).

Explainability:
* Solver transparency: every per-medicine solve records its model size (variables, constraints), wall
  time, status, CP-SAT best bound / gap, branches and conflicts, the objective split into its four terms
  (shortfall, waste, trip cost, trips) and the greedy heuristic's objective on the SAME instance; the step
  summary carries them as ``solver_stats`` (GET /proposals/solver-stats).
* Alternatives considered: for every proposal, up to MAX_ALTERNATIVES other facilities holding the
  medicine (nearest to the receiver first) are stored in ``proposal_alternatives`` with the BINDING reason
  they were not chosen (binding_reason(): first failing rule in a fixed precedence). A candidate that
  passes every rule is priced by a forced re-solve: the same CP-SAT model plus the constraint
  "trip candidate -> receiver is used" (y[i,j] = 1); the objective increase is its marginal cost
  (HIGHER_COST), i.e. what choosing it instead would have cost the plan.
"""

from __future__ import annotations

import contextlib
import logging
import math
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    Batch,
    ExpiryRisk,
    Facility,
    Forecast,
    ForecastMetric,
    IncomingShipment,
    Medicine,
    ProposalAlternative,
    Route,
    StockoutRisk,
    Surplus,
    TransferProposal,
)
from app.engines.geo import haversine_km
from app.engines.params import LEVEL_SEVERITY, VED_WEIGHT, EngineParams

if TYPE_CHECKING:
    from app.engines.pipeline import PipelineContext

log = logging.getLogger("medrelay.redistribute")

NON_DONOR_LEVELS = frozenset({"CRITICAL", "HIGH"})
OBJ_SCALE = 10  # objective coefficients are multiplied by this and rounded to integers for CP-SAT
Z90 = 1.2816  # standard-normal 90th percentile (fallback when no daily forecast rows exist)
BUFFER_DAYS = 2.0  # "small buffer" above the need = two days of the receiver's P50 demand
CHECK_KEYS = (
    "donor_safety_stock",
    "shelf_life_on_arrival",
    "usable_before_expiry",
    "cold_chain",
    "distance",
    "min_quantity",
    "receiver_not_flooded",
)
# Checks that block a dispatch when they fail at dispatch time (hard safety rules:
# donor safety stock, never send stock that would expire before use, cold chain, route/distance).
HARD_CHECKS = frozenset(
    {"donor_safety_stock", "shelf_life_on_arrival", "usable_before_expiry", "cold_chain", "distance"}
)
EVACUATION_REASON = "COLD_CHAIN"  # surplus.reason / DonorBatch.reason of stock leaving a failed fridge
_REASON_RANK = {EVACUATION_REASON: 2, "NEAR_EXPIRY": 1}  # a batch keeps its most urgent surplus reason
EVACUATION_FACTOR = 10.0  # evacuating a unit outranks covering a unit of need (see evacuation_weight)
MAX_ALTERNATIVES = 5  # other donors stored per proposal (nearest to the receiver first)
MAX_ALT_RESOLVES = 60  # forced CP-SAT re-solves per run to price feasible alternatives (then: estimate)
ALT_RESOLVE_TIME_S = 2.0  # time limit of one forced re-solve
# Binding-reason precedence: facility rules, then route rules, then batch rules, then cost.
ALT_REASON_KEYS = (
    "OWN_RISK",
    "SAFETY_STOCK",
    "NO_SURPLUS",
    "ROUTE_CLOSED",
    "DISTANCE",
    "COLD_CHAIN",
    "SHELF_LIFE",
    "USABLE_BEFORE_EXPIRY",
    "HIGHER_COST",
)


# ---------------------------------------------------------------- pure data types


@dataclass(frozen=True)
class MedInfo:
    """Medicine attributes the optimiser needs: VED class, cold chain, pack size, shelf-life rule, unit cost (INR)."""

    id: int
    ved_class: str = "E"
    cold_chain: bool = False
    pack_size: int = 10
    min_remaining_shelf_days: int = 15
    unit_cost_inr: float = 1.0
    name: str = ""


@dataclass(frozen=True)
class RouteInfo:
    """A directed donor -> receiver route: distance (km), travel time (min), cold-chain fit and trip cost (INR)."""

    distance_km: float
    travel_minutes: float
    cold_chain_ok: bool = False
    cost_per_trip_inr: float = 0.0
    available: bool = True
    estimated: bool = False  # True when no routes row exists (straight line x road factor)

    @property
    def transit_days(self) -> int:
        return transit_days(self.travel_minutes)

    @property
    def travel_hours(self) -> float:
        return float(self.travel_minutes) / 60.0


@dataclass(frozen=True)
class DonorBatch:
    """Units of one batch a donor can share, with its days to expiry and units expected to expire unused."""

    batch_id: int
    facility_id: int
    shareable: int
    days_to_expiry: int
    units_at_risk: int = 0  # expected to expire unused at the donor (FEFO projection)
    reason: str = "EXCESS"

    @property
    def evacuate(self) -> bool:
        """Cold-chain stock at a facility whose fridge is offline: it must leave."""
        return self.reason == EVACUATION_REASON


@dataclass(frozen=True)
class DonorInfo:
    """A donor's position for one medicine, in units: on hand, safety stock and committed transfers out."""

    facility_id: int
    on_hand: int
    safety_stock: float
    committed_out: int = 0  # APPROVED transfers out that have not left yet

    @property
    def capacity(self) -> int:
        """Units the donor can give without dropping below its own safety stock."""
        return max(0, math.floor(self.on_hand - self.committed_out - self.safety_stock + 1e-9))


@dataclass(frozen=True)
class ReceiverInfo:
    """A receiver for one medicine: need over the horizon (units), daily P50 demand, cold storage, risk level."""

    facility_id: int
    need: int
    daily_p50: float
    has_cold_chain: bool = False
    fridge_online: bool = True
    level: str | None = None

    @property
    def buffer(self) -> int:
        return small_buffer(self.daily_p50)


@dataclass(frozen=True)
class Allocation:
    """Units of one donor batch assigned to one receiver."""

    batch_id: int
    donor_id: int
    receiver_id: int
    qty: int


@dataclass
class SolveResult:
    """One medicine's solve: allocations, solver, status, objective, unmet units per receiver and stats."""

    allocations: list[Allocation]
    solver: str  # CP-SAT / GREEDY / NONE
    status: str
    objective: float | None = None
    unmet: dict[int, int] = field(default_factory=dict)
    stats: dict[str, Any] = field(default_factory=dict)  # model size, wall time, bound (CP-SAT only)


# ---------------------------------------------------------------- small pure helpers


def transit_days(travel_minutes: float) -> int:
    """Whole simulated days a trip takes (at least one day)."""
    return max(1, math.ceil(float(travel_minutes) / 1440.0 - 1e-9))


def small_buffer(daily_p50: float) -> int:
    """Units a receiver may get above its need: BUFFER_DAYS of its daily P50 demand, at least 1."""
    return max(1, math.ceil(BUFFER_DAYS * max(0.0, float(daily_p50)) - 1e-9))


def safety_stock(params: EngineParams, sd_daily: float, lead_days: float) -> float:
    """Safety stock in units: z x sd of daily demand x sqrt(lead time in days)."""
    return float(params.z) * max(0.0, float(sd_daily)) * math.sqrt(max(0.0, float(lead_days)))


def receiver_need(p90_h: float, ss: float, on_hand: float, incoming: float) -> int:
    """Units needed over the horizon: P90 demand + safety stock - on hand - incoming, rounded up, >= 0."""
    return max(0, math.ceil(p90_h + ss - on_hand - incoming - 1e-9))


def usable_days(days_to_expiry: int, transit: int, min_shelf: int) -> int:
    """Days a moved batch stays usable at the receiver: days to expiry - transit - minimum shelf life."""
    return int(days_to_expiry) - int(transit) - int(min_shelf)


def usable_units(daily_p50: float, days_to_expiry: int, transit: int, min_shelf: int) -> int:
    """Units the receiver can use before the batch expires, at its daily P50 demand (0 if no usable day)."""
    days = usable_days(days_to_expiry, transit, min_shelf)
    if days <= 0 or daily_p50 <= 0:
        return 0
    return math.floor(daily_p50 * days + 1e-9)


def min_quantity(med: MedInfo, params: EngineParams, need: int, available: int) -> int:
    """One pack minimum (params.min_transfer_packs), smaller only when the whole need or the
    shareable amount is smaller than that."""
    pack_min = max(1, int(params.min_transfer_packs) * max(1, int(med.pack_size)))
    return max(1, min(pack_min, int(need), int(available)))


def ved_weight(ved_class: str) -> float:
    """Objective weight of a VED class (1.0 for an unknown class)."""
    return float(VED_WEIGHT.get(ved_class, 1.0))


def evacuation_weight(med: MedInfo, params: EngineParams) -> float:
    """Per-unit weight of cold-chain stock left behind at a failed fridge (top priority: EVACUATION_FACTOR
    times an unmet need of the same medicine, plus waste), so even a few vials justify a cold-chain trip."""
    return params.opt_alpha * ved_weight(med.ved_class) * EVACUATION_FACTOR + params.opt_beta


def proposal_score(
    med: MedInfo,
    covered: float,
    waste_units: float,
    trip_cost: float,
    params: EngineParams,
    trip_share: float = 1.0,
    evacuated_units: float = 0.0,
) -> float:
    """Objective improvement of one proposal (same units as the optimiser objective).

    evacuated_units: cold-chain units moved out of a facility whose fridge is offline; they are scored
    with evacuation_weight() instead of the plain waste weight.
    """
    waste_units = max(0.0, float(waste_units) - float(evacuated_units))
    benefit = (
        params.opt_alpha * ved_weight(med.ved_class) * covered
        + params.opt_beta * waste_units
        + evacuation_weight(med, params) * float(evacuated_units)
        - (params.opt_gamma * trip_cost + params.opt_delta) * trip_share
    )
    return round(benefit, 1)


def route_feasible(med: MedInfo, receiver: ReceiverInfo, route: RouteInfo | None, params: EngineParams) -> bool:
    """Open route within the distance limit; for a cold-chain medicine also a cold-chain vehicle within
    the cold-box time and a receiver with working cold storage.
    """
    if route is None or not route.available or route.distance_km > params.max_transfer_km + 1e-9:
        return False
    if med.cold_chain:
        return bool(
            route.cold_chain_ok
            and route.travel_hours <= params.max_cold_chain_hours + 1e-9
            and receiver.has_cold_chain
            and receiver.fridge_online
        )
    return True


# ---------------------------------------------------------------- constraint checklist


def _check(key: str, label: str, passed: bool, detail: str, values: dict[str, Any]) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "passed": bool(passed),
        "detail": detail,
        "values": {k: v for k, v in values.items() if v is not None},
    }


def build_checks(
    *,
    med: MedInfo,
    qty: int,
    donor: DonorInfo,
    batch_qty: int | None,
    days_to_expiry: int | None,
    receiver: ReceiverInfo,
    route: RouteInfo | None,
    params: EngineParams,
    available: int,
) -> list[dict[str, Any]]:
    """The 7-item constraint checklist for moving `qty` units. Pure function.

    donor.committed_out must exclude the proposal being checked; receiver.need must not count it.
    """
    qty = int(qty)
    min_shelf = int(med.min_remaining_shelf_days)
    transit = route.transit_days if route is not None else None
    checks: list[dict[str, Any]] = []

    before = int(donor.on_hand - donor.committed_out)
    after = before - qty
    ss = float(donor.safety_stock)
    batch_short = batch_qty is not None and qty > batch_qty
    detail = f"Donor stock {before} -> {after} units after this transfer; its safety stock is {ss:.1f} units."
    if donor.committed_out:
        detail += f" ({donor.committed_out} units already committed to approved transfers.)"
    if batch_short:
        detail += f" The batch has only {batch_qty} units available."
    checks.append(
        _check(
            "donor_safety_stock",
            "Donor keeps its safety stock",
            after + 1e-9 >= ss and not batch_short,
            detail,
            {
                "on_hand_before": int(donor.on_hand),
                "committed_out": int(donor.committed_out),
                "on_hand_after": after,
                "safety_stock": round(ss, 1),
                "batch_qty": batch_qty,
            },
        )
    )

    if days_to_expiry is None or transit is None:
        checks.append(
            _check(
                "shelf_life_on_arrival",
                "Enough shelf life on arrival",
                False,
                "No usable batch or route to evaluate shelf life.",
                {"min_remaining_shelf_days": min_shelf},
            )
        )
        checks.append(
            _check(
                "usable_before_expiry",
                "Receiver can use it before expiry",
                False,
                "No usable batch or route to evaluate expiry.",
                {"qty": qty},
            )
        )
    else:
        remaining = int(days_to_expiry) - transit
        checks.append(
            _check(
                "shelf_life_on_arrival",
                "Enough shelf life on arrival",
                remaining >= min_shelf,
                f"{remaining} days of shelf life left on arrival ({days_to_expiry} days now, {transit} day(s) in "
                f"transit); minimum is {min_shelf} days.",
                {
                    "days_to_expiry": int(days_to_expiry),
                    "transit_days": transit,
                    "remaining_on_arrival": remaining,
                    "min_remaining_shelf_days": min_shelf,
                },
            )
        )
        udays = usable_days(days_to_expiry, transit, min_shelf)
        max_units = usable_units(receiver.daily_p50, days_to_expiry, transit, min_shelf)
        checks.append(
            _check(
                "usable_before_expiry",
                "Receiver can use it before expiry",
                0 < qty <= max_units,
                f"Receiver uses about {receiver.daily_p50:.2f} units/day (P50) and has {max(udays, 0)} usable days, "
                f"so it can use up to {max_units} units before expiry; this transfer is {qty}.",
                {
                    "receiver_daily_p50": round(receiver.daily_p50, 2),
                    "usable_days": max(udays, 0),
                    "max_usable_units": max_units,
                    "qty": qty,
                },
            )
        )

    if not med.cold_chain:
        checks.append(
            _check(
                "cold_chain", "Cold chain respected", True, "Not a cold-chain medicine.", {"cold_chain_medicine": False}
            )
        )
    else:
        hours = route.travel_hours if route is not None else None
        ok_route = bool(route is not None and route.cold_chain_ok)
        ok_time = hours is not None and hours <= params.max_cold_chain_hours + 1e-9
        ok = ok_route and ok_time and receiver.has_cold_chain and receiver.fridge_online
        parts = [
            "cold-chain route" if ok_route else "route has no cold-chain vehicle",
            f"{hours:.1f} h in transit (max {params.max_cold_chain_hours:g} h)" if hours is not None else "no route",
            "receiver has a fridge" if receiver.has_cold_chain else "receiver has no cold-chain storage",
            "fridge online" if receiver.fridge_online else "receiver fridge offline",
        ]
        checks.append(
            _check(
                "cold_chain",
                "Cold chain respected",
                ok,
                "; ".join(parts).capitalize() + ".",
                {
                    "cold_chain_medicine": True,
                    "route_cold_chain_ok": ok_route,
                    "travel_hours": round(hours, 2) if hours is not None else None,
                    "max_cold_chain_hours": params.max_cold_chain_hours,
                    "receiver_has_cold_chain": receiver.has_cold_chain,
                    "receiver_fridge_online": receiver.fridge_online,
                },
            )
        )

    if route is None:
        checks.append(
            _check(
                "distance",
                "Distance and route",
                False,
                "No route between the facilities.",
                {"max_transfer_km": params.max_transfer_km},
            )
        )
    else:
        ok = route.available and route.distance_km <= params.max_transfer_km + 1e-9
        status = "open" if route.available else "closed (flood / road closure)"
        checks.append(
            _check(
                "distance",
                "Distance and route",
                ok,
                f"{route.distance_km:.1f} km by road (max {params.max_transfer_km:g} km), about "
                f"{route.travel_minutes:.0f} min; route {status}" + (" (estimated)." if route.estimated else "."),
                {
                    "distance_km": round(route.distance_km, 1),
                    "max_transfer_km": params.max_transfer_km,
                    "travel_minutes": round(route.travel_minutes, 1),
                    "route_available": route.available,
                },
            )
        )

    mq = min_quantity(med, params, receiver.need, available)
    checks.append(
        _check(
            "min_quantity",
            "Minimum transfer quantity",
            qty >= mq,
            f"{qty} units vs a minimum of {mq} (1 pack = {med.pack_size} units; smaller is allowed only when the "
            f"whole need or the shareable stock is below one pack).",
            {
                "qty": qty,
                "min_qty": mq,
                "pack_size": int(med.pack_size),
                "need": int(receiver.need),
                "available": int(available),
            },
        )
    )

    limit = int(receiver.need) + receiver.buffer
    checks.append(
        _check(
            "receiver_not_flooded",
            "Receiver not flooded",
            qty <= limit,
            f"Receiver needs {receiver.need} units over the next {params.redistribution_horizon_days} days "
            f"(+{receiver.buffer} buffer, about {BUFFER_DAYS:g} days of use); this transfer is {qty}.",
            {
                "need": int(receiver.need),
                "buffer": receiver.buffer,
                "qty": qty,
                "horizon_days": int(params.redistribution_horizon_days),
            },
        )
    )
    return checks


def all_passed(checks: Iterable[Mapping[str, Any]]) -> bool:
    """True when every item of a constraint checklist passed."""
    return all(bool(c.get("passed")) for c in checks)


# ---------------------------------------------------------------- the optimiser (pure)


def _pairs(
    med: MedInfo,
    batches: list[DonorBatch],
    donors: Mapping[int, DonorInfo],
    receivers: list[ReceiverInfo],
    routes: Mapping[tuple[int, int], RouteInfo],
    params: EngineParams,
) -> dict[tuple[int, int], tuple[int, int]]:
    """Feasible (batch index, receiver index) -> (max units, min units) after all per-pair constraints."""
    out: dict[tuple[int, int], tuple[int, int]] = {}
    for bi, b in enumerate(batches):
        donor = donors.get(b.facility_id)
        avail = min(b.shareable, donor.capacity if donor is not None else b.shareable)
        if avail <= 0:
            continue
        for j, r in enumerate(receivers):
            if r.facility_id == b.facility_id or (r.need <= 0 and not b.evacuate):
                continue  # only evacuated cold-chain stock may go to a receiver without a need
            route = routes.get((b.facility_id, r.facility_id))
            if not route_feasible(med, r, route, params):
                continue
            if route is None:  # route_feasible() is False for a missing route
                continue
            usable = usable_units(r.daily_p50, b.days_to_expiry, route.transit_days, med.min_remaining_shelf_days)
            cap = min(avail, usable, r.need + r.buffer)
            mq = min_quantity(med, params, r.need, avail)
            if cap >= mq:
                out[(bi, j)] = (cap, mq)
    return out


def _donor_capacity(batches: list[DonorBatch], donors: Mapping[int, DonorInfo]) -> dict[int, int]:
    cap: dict[int, int] = {}
    for b in batches:
        d = donors.get(b.facility_id)
        if b.facility_id not in cap:
            cap[b.facility_id] = d.capacity if d is not None else 0
        if d is None:
            cap[b.facility_id] += b.shareable
    return cap


def _pair_vars(
    m: Any, pairs: dict[tuple[int, int], tuple[int, int]], batches: list[DonorBatch]
) -> tuple[dict[tuple[int, int], Any], dict[tuple[int, int], Any]]:
    """Unit variables x[b,j] and trip variables y[i,j] for every feasible pair, with their links: a used pair
    moves between its minimum quantity and its cap, a used pair implies its trip, and no trip is empty."""
    x: dict[tuple[int, int], Any] = {}
    used: dict[tuple[int, int], Any] = {}
    trips: dict[tuple[int, int], Any] = {}
    trip_members: dict[tuple[int, int], list[Any]] = defaultdict(list)
    for (bi, j), (cap, mq) in pairs.items():
        xv = m.new_int_var(0, cap, f"x_{bi}_{j}")
        u = m.new_bool_var(f"u_{bi}_{j}")
        m.add(xv <= cap * u)
        m.add(xv >= mq * u)
        key = (batches[bi].facility_id, j)
        if key not in trips:
            trips[key] = m.new_bool_var(f"y_{key[0]}_{j}")
        m.add_implication(u, trips[key])
        trip_members[key].append(u)
        x[(bi, j)] = xv
        used[(bi, j)] = u
    for key, y in trips.items():
        m.add(sum(trip_members[key]) >= y)  # no empty trips
    return x, trips


def _capacity_constraints(
    m: Any, x: dict[tuple[int, int], Any], batches: list[DonorBatch], donor_cap: dict[int, int]
) -> tuple[dict[int, list[Any]], dict[int, list[Any]]]:
    """Cap each batch at its shareable units and each donor at its capacity above safety stock. Returns the
    unit variables grouped per batch and per receiver."""
    by_batch: dict[int, list[Any]] = defaultdict(list)
    by_recv: dict[int, list[Any]] = defaultdict(list)
    by_donor: dict[int, list[Any]] = defaultdict(list)
    for (bi, j), xv in x.items():
        by_batch[bi].append(xv)
        by_recv[j].append(xv)
        by_donor[batches[bi].facility_id].append(xv)
    for bi, xs in by_batch.items():
        m.add(sum(xs) <= batches[bi].shareable)
    for fid, xs in by_donor.items():
        m.add(sum(xs) <= donor_cap.get(fid, 0))
    return by_batch, by_recv


def _solve_cpsat(
    med: MedInfo,
    batches: list[DonorBatch],
    receivers: list[ReceiverInfo],
    routes: Mapping[tuple[int, int], RouteInfo],
    params: EngineParams,
    pairs: dict[tuple[int, int], tuple[int, int]],
    donor_cap: dict[int, int],
    seed: int,
    force_trip: tuple[int, int] | None = None,
    time_limit_s: float | None = None,
) -> SolveResult | None:
    """CP-SAT model of the module docstring. force_trip=(donor facility id, receiver index) adds the
    constraint y[donor, receiver] = 1 (used to price an alternative donor); None when it has no trip."""
    from ortools.sat.python import cp_model

    m = cp_model.CpModel()
    x, trips = _pair_vars(m, pairs, batches)
    if force_trip is not None:
        if force_trip not in trips:
            return None
        m.add(trips[force_trip] == 1)

    by_batch, by_recv = _capacity_constraints(m, x, batches, donor_cap)

    w_unmet = round(OBJ_SCALE * params.opt_alpha * ved_weight(med.ved_class))
    terms: list[Any] = []
    unmet_vars: dict[int, Any] = {}
    for j, xs in by_recv.items():
        r = receivers[j]
        m.add(sum(xs) <= r.need + r.buffer)
        un = m.new_int_var(0, r.need, f"unmet_{j}")
        m.add(un >= r.need - sum(xs))
        unmet_vars[j] = un
        terms.append((w_unmet + LEVEL_SEVERITY.get(r.level or "", 0)) * un)  # level = tie-breaker only
    w_waste = round(OBJ_SCALE * params.opt_beta)
    w_evac = round(OBJ_SCALE * evacuation_weight(med, params))
    for bi, xs in by_batch.items():
        risk = batches[bi].units_at_risk
        w = w_evac if batches[bi].evacuate else w_waste
        if risk > 0 and w > 0:
            wv = m.new_int_var(0, risk, f"waste_{bi}")
            m.add(wv >= risk - sum(xs))
            terms.append(w * wv)
    for (fid, j), y in trips.items():
        route = routes[(fid, receivers[j].facility_id)]
        coef = round(OBJ_SCALE * (params.opt_gamma * route.cost_per_trip_inr + params.opt_delta))
        if coef:
            terms.append(coef * y)
    if terms:
        m.minimize(sum(terms))

    solver = cp_model.CpSolver()
    limit = float(params.opt_time_limit_s) if time_limit_s is None else float(time_limit_s)
    solver.parameters.max_time_in_seconds = max(0.1, limit)
    solver.parameters.num_workers = 1  # deterministic per simulated date
    solver.parameters.random_seed = int(seed) % (2**31 - 1)
    status = solver.solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        if force_trip is None:
            log.warning("CP-SAT status %s for medicine %s", solver.status_name(status), med.id)
        return None
    obj = float(solver.objective_value) / OBJ_SCALE
    bound = float(solver.best_objective_bound) / OBJ_SCALE
    stats = {
        "variables": len(m.proto.variables),
        "constraints": len(m.proto.constraints),
        "status": solver.status_name(status),
        "wall_ms": round(solver.wall_time * 1000.0, 1),
        "branches": int(solver.num_branches),
        "conflicts": int(solver.num_conflicts),
        "solver_objective": round(obj, 1),
        "best_bound": round(bound, 1),
        "gap_pct": round(100.0 * (obj - bound) / obj, 3) if obj > 1e-9 else 0.0,
        "time_limit_s": round(max(0.1, limit), 2),
    }
    allocs: list[Allocation] = []
    for (bi, j), xv in sorted(x.items()):
        q = int(solver.value(xv))
        if q > 0:
            b = batches[bi]
            allocs.append(Allocation(b.batch_id, b.facility_id, receivers[j].facility_id, q))
    unmet = {receivers[j].facility_id: int(solver.value(v)) for j, v in unmet_vars.items()}
    return SolveResult(allocs, "CP-SAT", solver.status_name(status), obj, unmet, stats)


def _solve_greedy(
    med: MedInfo,
    batches: list[DonorBatch],
    receivers: list[ReceiverInfo],
    routes: Mapping[tuple[int, int], RouteInfo],
    pairs: dict[tuple[int, int], tuple[int, int]],
    donor_cap: dict[int, int],
) -> SolveResult:
    """Needs by urgency x VED (then size); donors near-expiry first, then distance."""
    w = ved_weight(med.ved_class)
    order = sorted(
        range(len(receivers)),
        key=lambda j: (
            -(LEVEL_SEVERITY.get(receivers[j].level or "", 0) + 1) * w,
            -receivers[j].need,
            receivers[j].facility_id,
        ),
    )
    left_b = {bi: b.shareable for bi, b in enumerate(batches)}
    left_d = dict(donor_cap)
    alloc_q: dict[tuple[int, int], int] = {}  # (batch index, receiver index) -> units, in allocation order
    got: dict[int, int] = defaultdict(int)
    unmet: dict[int, int] = {}

    def cands_for(j: int, evac_only: bool) -> list[int]:
        r = receivers[j]
        out = [bi for (bi, jj) in pairs if jj == j and (batches[bi].evacuate or not evac_only)]
        out.sort(
            key=lambda bi: (
                0 if batches[bi].evacuate else 1,
                0 if batches[bi].units_at_risk > 0 else 1,
                routes[(batches[bi].facility_id, r.facility_id)].distance_km,
                batches[bi].days_to_expiry,
                batches[bi].batch_id,
            )
        )
        return out

    def take(bi: int, j: int, want: int) -> int:
        b = batches[bi]
        cap, mq = pairs[(bi, j)]
        already = alloc_q.get((bi, j), 0)
        q = min(want, cap - already, left_b[bi], left_d.get(b.facility_id, 0))
        if q <= 0 or (already == 0 and q < mq):
            return 0
        alloc_q[(bi, j)] = already + q
        left_b[bi] -= q
        left_d[b.facility_id] = left_d.get(b.facility_id, 0) - q
        got[j] += q
        return q

    for j in order:
        r = receivers[j]
        remaining = r.need
        for bi in cands_for(j, evac_only=False):
            if remaining <= 0:
                break
            remaining -= take(bi, j, remaining)
        unmet[r.facility_id] = max(0, remaining)
    # cold-chain evacuation: stock that cannot stay also fills the receivers' small buffer (or a no-need
    # receiver's buffer); _pairs already limits every pair to need + buffer and to cold-chain-safe routes
    for j in order:
        r = receivers[j]
        for bi in cands_for(j, evac_only=True):
            room = r.need + r.buffer - got[j]
            if room <= 0:
                break
            take(bi, j, room)
    allocs = [
        Allocation(batches[bi].batch_id, batches[bi].facility_id, receivers[j].facility_id, q)
        for (bi, j), q in alloc_q.items()
        if q > 0
    ]
    return SolveResult(allocs, "GREEDY", "HEURISTIC", None, unmet)


def solve_medicine(
    med: MedInfo,
    batches: list[DonorBatch],
    donors: Iterable[DonorInfo],
    receivers: list[ReceiverInfo],
    routes: Mapping[tuple[int, int], RouteInfo],
    params: EngineParams,
    *,
    method: str = "auto",
    seed: int = 0,
    force_trip: tuple[int, int] | None = None,
    time_limit_s: float | None = None,
) -> SolveResult:
    """Allocate donor batches to receivers for ONE medicine. Pure (no DB).

    method: "auto" (CP-SAT, greedy fallback), "cpsat" (no fallback; NONE result on failure) or "greedy".
    routes: (from_facility_id, to_facility_id) -> RouteInfo.
    force_trip: (donor facility id, receiver facility id) that MUST be used (CP-SAT only; pricing an
    alternative donor); the result is NONE / FORCE_INFEASIBLE when that trip has no feasible pair.
    """
    donors_by = {d.facility_id: d for d in donors}
    batches = [b for b in batches if b.shareable > 0 and b.days_to_expiry > 0]
    evac = any(b.evacuate for b in batches)  # evacuated cold-chain stock may also go to no-need receivers
    receivers = [r for r in receivers if r.need > 0 or (evac and r.has_cold_chain and r.fridge_online)]
    needs = {r.facility_id: r.need for r in receivers if r.need > 0}
    pairs = _pairs(med, batches, donors_by, receivers, routes, params)
    base_stats = {
        "donors": len({b.facility_id for b in batches}),
        "receivers": len(receivers),
        "batches": len(batches),
        "feasible_pairs": len(pairs),
    }
    if not pairs:
        return SolveResult([], "NONE", "NO_FEASIBLE_PAIRS", None, needs, base_stats)
    cap = _donor_capacity(batches, donors_by)
    if force_trip is not None:
        j_of = {r.facility_id: j for j, r in enumerate(receivers)}
        if force_trip[1] not in j_of:
            return SolveResult([], "NONE", "FORCE_INFEASIBLE", None, needs, base_stats)
        try:
            res = _solve_cpsat(
                med,
                batches,
                receivers,
                routes,
                params,
                pairs,
                cap,
                seed,
                force_trip=(force_trip[0], j_of[force_trip[1]]),
                time_limit_s=time_limit_s,
            )
        except Exception:  # pricing a forced trip is best-effort (logged)
            log.exception("forced CP-SAT failed for medicine %s", med.id)
            res = None
        if res is None:
            return SolveResult([], "NONE", "FORCE_INFEASIBLE", None, needs, base_stats)
        res.stats.update(base_stats)
        return res
    if method in ("auto", "cpsat"):
        try:
            res = _solve_cpsat(med, batches, receivers, routes, params, pairs, cap, seed, time_limit_s=time_limit_s)
        except Exception:  # fall back to the greedy heuristic (logged)
            log.exception("CP-SAT failed for medicine %s", med.id)
            res = None
        if res is not None:
            res.stats.update(base_stats)
            return res
        if method == "cpsat":
            return SolveResult([], "NONE", "CPSAT_FAILED", None, needs, base_stats)
    res = _solve_greedy(med, batches, receivers, routes, pairs, cap)
    res.stats.update(base_stats)
    return res


def evaluate(
    med: MedInfo,
    res: SolveResult,
    batches: list[DonorBatch],
    receivers: list[ReceiverInfo],
    routes: Mapping[tuple[int, int], RouteInfo],
    params: EngineParams,
) -> dict[str, float]:
    """Score any allocation with the optimiser's objective (used for the greedy-baseline comparison)."""
    got: dict[int, int] = defaultdict(int)
    used_b: dict[int, int] = defaultdict(int)
    trips = {(a.donor_id, a.receiver_id) for a in res.allocations}
    for a in res.allocations:
        got[a.receiver_id] += a.qty
        used_b[a.batch_id] += a.qty
    unmet = sum(max(0, r.need - got.get(r.facility_id, 0)) for r in receivers)
    waste = sum(max(0, b.units_at_risk - used_b.get(b.batch_id, 0)) for b in batches if not b.evacuate)
    left_behind = sum(max(0, b.units_at_risk - used_b.get(b.batch_id, 0)) for b in batches if b.evacuate)
    cost = sum(routes[t].cost_per_trip_inr for t in trips if t in routes)
    t_short = params.opt_alpha * ved_weight(med.ved_class) * unmet
    t_waste = params.opt_beta * waste + evacuation_weight(med, params) * left_behind
    t_cost = params.opt_gamma * cost
    t_trips = params.opt_delta * len(trips)
    obj = t_short + t_waste + t_cost + t_trips
    return {
        "unmet_units": float(unmet),
        "waste_units": float(waste + left_behind),
        "trips": float(len(trips)),
        "objective": round(float(obj), 1),
        "trip_cost_inr": round(float(cost), 1),
        "term_shortfall": round(float(t_short), 1),
        "term_waste": round(float(t_waste), 1),
        "term_trip_cost": round(float(t_cost), 1),
        "term_trips": round(float(t_trips), 1),
    }


# ---------------------------------------------------------------- alternatives considered (pure)


def _cold_chain_reason(
    route: RouteInfo, receiver: ReceiverInfo, params: EngineParams
) -> tuple[str, str, dict[str, Any]]:
    """The COLD_CHAIN binding reason: which cold-chain condition fails on this route (sentence and numbers)."""
    parts = []
    if not route.cold_chain_ok:
        parts.append("no cold-chain vehicle on this route")
    if route.travel_hours > params.max_cold_chain_hours + 1e-9:
        parts.append(f"{route.travel_hours:.1f} h in transit (max {params.max_cold_chain_hours:g} h)")
    if not receiver.has_cold_chain:
        parts.append("receiver has no cold-chain storage")
    elif not receiver.fridge_online:
        parts.append("receiver fridge offline")
    return (
        "COLD_CHAIN",
        "Cold-chain medicine: " + ("; ".join(parts) or "cold chain not guaranteed") + ".",
        {
            "route_cold_chain_ok": bool(route.cold_chain_ok),
            "travel_hours": round(route.travel_hours, 2),
            "max_cold_chain_hours": params.max_cold_chain_hours,
            "receiver_has_cold_chain": receiver.has_cold_chain,
            "receiver_fridge_online": receiver.fridge_online,
        },
    )


def binding_reason(
    med: MedInfo,
    receiver: ReceiverInfo,
    route: RouteInfo | None,
    params: EngineParams,
    *,
    level: str | None,
    evacuating: bool,
    on_hand: int,
    committed_out: int,
    safety_stock_units: float,
    batches: list[DonorBatch],
) -> tuple[str, str, dict[str, Any]] | None:
    """Why a candidate donor cannot supply `receiver` (key, sentence, numbers), or None when the pair is
    feasible for the optimiser (it then lost on the objective: HIGHER_COST, priced by the caller).

    Precedence (the first failing rule is the binding one, mirroring run_step and _pairs exactly):
    OWN_RISK -> SAFETY_STOCK -> NO_SURPLUS -> ROUTE_CLOSED -> DISTANCE -> COLD_CHAIN -> SHELF_LIFE ->
    USABLE_BEFORE_EXPIRY.
    """
    if level in NON_DONOR_LEVELS and not evacuating:
        return (
            "OWN_RISK",
            f"It is itself at {level} stockout risk for this medicine, so it never gives it away.",
            {"level": level, "on_hand": int(on_hand)},
        )
    capacity = max(0, math.floor(on_hand - committed_out - safety_stock_units + 1e-9))
    if capacity <= 0:
        return (
            "SAFETY_STOCK",
            f"Giving any would take it below its safety stock ({int(on_hand - committed_out)} units free vs "
            f"{safety_stock_units:.1f} units safety stock).",
            {
                "on_hand": int(on_hand),
                "committed_out": int(committed_out),
                "safety_stock": round(float(safety_stock_units), 1),
                "capacity": 0,
            },
        )
    batches = [b for b in batches if b.shareable > 0 and b.days_to_expiry > 0]
    shareable = sum(b.shareable for b in batches)
    if shareable <= 0:
        return (
            "NO_SURPLUS",
            f"No surplus: its {int(on_hand)} units are needed for its own projected demand and safety stock.",
            {
                "on_hand": int(on_hand),
                "safety_stock": round(float(safety_stock_units), 1),
                "shareable_units": 0,
                "capacity_above_safety_stock": capacity,
            },
        )
    if route is None or not route.available:
        return (
            "ROUTE_CLOSED",
            "The road to the receiver is closed (flood / road closure).",
            {"route_available": False, "distance_km": round(route.distance_km, 1) if route else None},
        )
    if route.distance_km > params.max_transfer_km + 1e-9:
        return (
            "DISTANCE",
            f"{route.distance_km:.1f} km by road; the limit is {params.max_transfer_km:g} km.",
            {"distance_km": round(route.distance_km, 1), "max_transfer_km": params.max_transfer_km},
        )
    if med.cold_chain and not route_feasible(med, receiver, route, params):
        return _cold_chain_reason(route, receiver, params)
    transit = route.transit_days
    min_shelf = int(med.min_remaining_shelf_days)
    if receiver.need <= 0:  # as in _pairs: only evacuated cold-chain stock may go to a receiver without a need
        batches = [b for b in batches if b.evacuate]
        if not batches:
            return (
                "NO_SURPLUS",
                "The receiver has no need of its own; only cold-chain stock evacuated from a failed fridge "
                "may be sent there, and this facility has none.",
                {"receiver_need": int(receiver.need), "evacuated_units": 0, "capacity_above_safety_stock": capacity},
            )
    best_usable: tuple[int, int, DonorBatch] | None = None
    shelf_ok = False
    for b in sorted(batches, key=lambda x: (-x.days_to_expiry, x.batch_id)):
        avail = min(b.shareable, capacity)
        usable = usable_units(receiver.daily_p50, b.days_to_expiry, transit, min_shelf)
        mq = min_quantity(med, params, receiver.need, avail)
        if b.days_to_expiry - transit >= min_shelf:
            shelf_ok = True
        if min(avail, usable, receiver.need + receiver.buffer) >= mq:
            return None  # feasible pair
        if best_usable is None or usable > best_usable[0]:
            best_usable = (usable, mq, b)
    longest = max(batches, key=lambda x: (x.days_to_expiry, -x.batch_id))
    if not shelf_ok:
        left = longest.days_to_expiry - transit
        return (
            "SHELF_LIFE",
            f"Its stock would arrive with {left} days of shelf life left; the minimum is {min_shelf} days.",
            {
                "batch_id": longest.batch_id,
                "days_to_expiry": longest.days_to_expiry,
                "transit_days": transit,
                "remaining_on_arrival": left,
                "min_remaining_shelf_days": min_shelf,
            },
        )
    if best_usable is None:  # every branch above that leaves it unset has returned a reason already
        raise ValueError("binding_reason: no usable donor batch")
    usable, mq, b = best_usable
    return (
        "USABLE_BEFORE_EXPIRY",
        f"The receiver (about {receiver.daily_p50:.2f} units/day) could use only {usable} units before its "
        f"batch expires; the minimum transfer is {mq} units.",
        {
            "batch_id": b.batch_id,
            "days_to_expiry": b.days_to_expiry,
            "transit_days": transit,
            "usable_days": max(0, usable_days(b.days_to_expiry, transit, min_shelf)),
            "receiver_daily_p50": round(receiver.daily_p50, 2),
            "max_usable_units": usable,
            "min_qty": mq,
        },
    )


# ---------------------------------------------------------------- DB loaders (shared with services)


@dataclass
class SeriesStats:
    """Forecast and risk figures of one facility x medicine over the redistribution horizon (units)."""

    p90_h: float = 0.0  # sum of daily P90 demand over the horizon
    p50_daily: float = 0.0  # mean daily P50 over the horizon
    mean_daily: float = 0.0
    sd_daily: float = 0.0
    level: str | None = None
    has_forecast: bool = False


def med_info(m: Medicine, params: EngineParams) -> MedInfo:
    """MedInfo of a medicine row; the minimum shelf life is the stricter of the medicine's and the params'."""
    shelf = max(int(m.min_remaining_shelf_days or 0), int(params.min_remaining_shelf_days))
    return MedInfo(
        id=m.id,
        ved_class=m.ved_class or "E",
        cold_chain=bool(m.cold_chain),
        pack_size=max(1, int(m.pack_size or 1)),
        min_remaining_shelf_days=shelf,
        unit_cost_inr=float(m.unit_cost_inr or 0.0),
        name=f"{m.generic_name} {m.strength}",
    )


def route_info(r: Route) -> RouteInfo:
    """RouteInfo of a routes row."""
    return RouteInfo(
        distance_km=float(r.distance_km),
        travel_minutes=float(r.travel_minutes),
        cold_chain_ok=bool(r.cold_chain_ok),
        cost_per_trip_inr=float(r.cost_per_trip_inr or 0.0),
        available=bool(r.available),
    )


def load_routes(session: Session) -> dict[tuple[int, int], RouteInfo]:
    """Every route as RouteInfo keyed (from, to); a missing reverse direction reuses the forward route."""
    out = {(r.from_facility_id, r.to_facility_id): route_info(r) for r in session.scalars(select(Route))}
    for (a, b), ri in list(out.items()):
        out.setdefault((b, a), ri)
    return out


def estimated_route(fi: Facility, fj: Facility, params: EngineParams) -> RouteInfo:
    """Estimate when no routes row exists: straight-line km x road factor at the average speed, no cold chain."""
    km = haversine_km(fi.lat, fi.lon, fj.lat, fj.lon) * float(params.road_factor)
    minutes = km / max(float(params.avg_speed_kmh), 1e-6) * 60.0
    return RouteInfo(
        distance_km=round(km, 1),
        travel_minutes=round(minutes, 1),
        cold_chain_ok=False,
        cost_per_trip_inr=0.0,
        available=True,
        estimated=True,
    )


def get_route(session: Session, from_id: int, to_id: int, params: EngineParams) -> RouteInfo | None:
    """The route between two facilities (stored in either direction), else an estimate; None for the same facility."""
    r = session.get(Route, {"from_facility_id": from_id, "to_facility_id": to_id})
    if r is None:
        r = session.get(Route, {"from_facility_id": to_id, "to_facility_id": from_id})
    if r is not None:
        return route_info(r)
    fi, fj = session.get(Facility, from_id), session.get(Facility, to_id)
    if fi is None or fj is None or fi.id == fj.id:
        return None
    return estimated_route(fi, fj, params)


def load_series_stats(
    session: Session,
    run_id: str | None,
    sim_date: date,
    horizon: int,
    *,
    facility_ids: Iterable[int] | None = None,
    medicine_id: int | None = None,
) -> dict[tuple[int, int], SeriesStats]:
    """Demand statistics per (facility, medicine) from a run's forecasts / metrics / risk rows."""
    stats: dict[tuple[int, int], SeriesStats] = {}
    if run_id is None:
        return stats
    fids = list(facility_ids) if facility_ids is not None else None
    horizon = max(1, int(horizon))

    q = select(Forecast.facility_id, Forecast.medicine_id, Forecast.date, Forecast.p50, Forecast.p90).where(
        Forecast.run_id == run_id, Forecast.date >= sim_date, Forecast.date <= sim_date + timedelta(days=horizon)
    )
    if medicine_id is not None:
        q = q.where(Forecast.medicine_id == medicine_id)
    if fids is not None:
        q = q.where(Forecast.facility_id.in_(fids))
    rows: dict[tuple[int, int], list[tuple[date, float, float]]] = defaultdict(list)
    for fid, mid, d, p50, p90 in session.execute(q):
        rows[(fid, mid)].append((d, float(p50), float(p90)))
    for key, lst in rows.items():
        lst.sort()
        lst = lst[:horizon]
        st = stats.setdefault(key, SeriesStats())
        st.p90_h = sum(max(0.0, r[2]) for r in lst) * horizon / len(lst)
        st.p50_daily = sum(max(0.0, r[1]) for r in lst) / len(lst)
        st.has_forecast = True

    mq = select(ForecastMetric).where(ForecastMetric.run_id == run_id)
    rq = select(StockoutRisk).where(StockoutRisk.run_id == run_id)
    if medicine_id is not None:
        mq = mq.where(ForecastMetric.medicine_id == medicine_id)
        rq = rq.where(StockoutRisk.medicine_id == medicine_id)
    if fids is not None:
        mq = mq.where(ForecastMetric.facility_id.in_(fids))
        rq = rq.where(StockoutRisk.facility_id.in_(fids))
    metrics = {(fm.facility_id, fm.medicine_id): fm for fm in session.scalars(mq)}
    risks = {(r.facility_id, r.medicine_id): r for r in session.scalars(rq)}

    for key in set(metrics) | set(risks) | set(stats):
        st = stats.setdefault(key, SeriesStats())
        fm, rk = metrics.get(key), risks.get(key)
        if rk is not None:
            st.level = rk.level
        if fm is not None:
            st.mean_daily, st.sd_daily = max(0.0, float(fm.mean_daily)), max(0.0, float(fm.sd_daily))
        elif st.has_forecast:
            st.mean_daily = st.p50_daily
            st.sd_daily = max(0.0, (st.p90_h / horizon - st.p50_daily) / Z90)
        elif rk is not None:
            st.mean_daily = max(0.0, float(rk.daily_p50))
            st.sd_daily = math.sqrt(st.mean_daily)  # Poisson-like fallback
        if not st.has_forecast:
            st.p50_daily = st.mean_daily
            st.p90_h = st.mean_daily * horizon + Z90 * st.sd_daily * math.sqrt(horizon)
    return stats


def load_batches(
    session: Session, sim_date: date, *, medicine_id: int | None = None, facility_id: int | None = None
) -> list[Batch]:
    """Usable batches (qty > 0, not expired) in FEFO order."""
    q = select(Batch).where(Batch.qty_on_hand > 0, Batch.expiry_date > sim_date)
    if medicine_id is not None:
        q = q.where(Batch.medicine_id == medicine_id)
    if facility_id is not None:
        q = q.where(Batch.facility_id == facility_id)
    return list(session.scalars(q.order_by(Batch.expiry_date, Batch.id)))


def load_incoming(
    session: Session,
    until: date,
    *,
    medicine_id: int | None = None,
    facility_id: int | None = None,
    exclude_transfer_id: int | None = None,
) -> dict[tuple[int, int], int]:
    """PENDING incoming units per (facility, medicine) expected by `until`, optionally filtered; the shipment
    of `exclude_transfer_id` is left out.
    """
    q = select(IncomingShipment).where(IncomingShipment.status == "PENDING", IncomingShipment.expected_date <= until)
    if medicine_id is not None:
        q = q.where(IncomingShipment.medicine_id == medicine_id)
    if facility_id is not None:
        q = q.where(IncomingShipment.facility_id == facility_id)
    out: dict[tuple[int, int], int] = defaultdict(int)
    for s in session.scalars(q):
        if exclude_transfer_id is not None and s.source == "TRANSFER" and s.ref_id == exclude_transfer_id:
            continue
        out[(s.facility_id, s.medicine_id)] += int(s.qty)
    return out


def load_committed_out(
    session: Session, *, medicine_id: int | None = None, exclude_id: int | None = None
) -> tuple[dict[tuple[int, int], int], dict[int, int]]:
    """APPROVED (not yet dispatched) transfers out: by (donor facility, medicine) and by batch."""
    q = select(TransferProposal).where(TransferProposal.status == "APPROVED")
    if medicine_id is not None:
        q = q.where(TransferProposal.medicine_id == medicine_id)
    by_fm: dict[tuple[int, int], int] = defaultdict(int)
    by_b: dict[int, int] = defaultdict(int)
    for p in session.scalars(q):
        if exclude_id is not None and p.id == exclude_id:
            continue
        by_fm[(p.from_facility_id, p.medicine_id)] += int(p.qty)
        if p.batch_id is not None:
            by_b[p.batch_id] += int(p.qty)
    return by_fm, by_b


def cold_store_down(facility: Facility) -> bool:
    """A network facility whose fridge is offline (cold-chain failure scenario) cannot keep cold-chain stock."""
    return facility.type != "WAREHOUSE" and not bool(facility.fridge_online)


def facility_lead_days(facility: Facility, medicine_id: int, params: EngineParams, session: Session) -> float:
    """Replenishment cover (days) the facility's safety stock is sized for (safety_stock()).

    0 for a cold-chain medicine at a facility whose fridge is offline: it cannot keep that stock, so it
    keeps no safety stock of it and all of it may be evacuated. Shared with
    app.services.transfers so live re-checks agree with the optimiser.
    """
    from app.engines.common import lead_time_days

    if cold_store_down(facility):
        med = session.get(Medicine, medicine_id)
        if med is not None and med.cold_chain:
            return 0.0
    return float(lead_time_days(session, facility, medicine_id, params)[0])


def derive_donor_batches(
    surplus_rows: Iterable[Surplus],
    batches_fefo: list[Batch],
    sim_date: date,
    committed_by_batch: Mapping[int, int],
    at_risk: Mapping[int, int],
) -> list[DonorBatch]:
    """Per-batch shareable units for ONE donor facility x medicine.

    Batch-specific surplus rows map directly (capped at batch qty minus committed units); rows
    without a batch are spread over the facility's batches in FEFO order.
    """
    by_id = {b.id: b for b in batches_fefo}
    room = {b.id: max(0, int(b.qty_on_hand) - int(committed_by_batch.get(b.id, 0))) for b in batches_fefo}
    share: dict[int, int] = defaultdict(int)
    reason: dict[int, str] = {}
    loose = 0
    for s in surplus_rows:
        units = max(0, int(s.shareable_units))
        if s.batch_id is None:
            loose += units
            continue
        if s.batch_id not in by_id:
            continue
        take = min(units, room[s.batch_id] - share[s.batch_id])
        if take > 0:
            share[s.batch_id] += take
            if _REASON_RANK.get(s.reason, 0) >= _REASON_RANK.get(reason.get(s.batch_id, ""), 0):
                reason[s.batch_id] = s.reason
    for b in batches_fefo:
        if loose <= 0:
            break
        take = min(loose, room[b.id] - share[b.id])
        if take > 0:
            share[b.id] += take
            reason.setdefault(b.id, "EXCESS")
            loose -= take
    out = []
    for b in batches_fefo:
        if share.get(b.id, 0) > 0:
            why = reason.get(b.id, "EXCESS")
            risk = int(at_risk.get(b.id, 0))
            if why == EVACUATION_REASON:
                risk = max(risk, share[b.id])  # every unit left behind at a failed fridge is lost
            out.append(
                DonorBatch(
                    batch_id=b.id,
                    facility_id=b.facility_id,
                    shareable=share[b.id],
                    days_to_expiry=(b.expiry_date - sim_date).days,
                    units_at_risk=risk,
                    reason=why,
                )
            )
    return out


def supersede_engine_proposals(session: Session, run_id: str) -> list[int]:
    """Mark the engine's PROPOSED transfers of earlier runs SUPERSEDED (one audit row); returns their ids."""
    from app.services.audit import write_audit

    olds = list(
        session.scalars(
            select(TransferProposal).where(
                TransferProposal.status == "PROPOSED",
                TransferProposal.source == "ENGINE",
                (TransferProposal.run_id.is_(None)) | (TransferProposal.run_id != run_id),
            )
        )
    )
    ids = [p.id for p in olds]
    for p in olds:
        p.status = "SUPERSEDED"
    if ids:
        write_audit(
            session,
            user_id=None,
            action="proposal.supersede",
            entity="transfer_proposal",
            entity_id=None,
            before={"status": "PROPOSED", "ids": ids},
            after={"status": "SUPERSEDED", "run_id": run_id},
            reason="Replaced by a newer engine run",
        )
    return ids


# ---------------------------------------------------------------- pipeline step


def _collect_donors(
    mi: MedInfo,
    surplus_rows: Mapping[int, list[Surplus]],
    *,
    facs: Mapping[int, Facility],
    network: set[int],
    stats: Mapping[tuple[int, int], SeriesStats],
    batches_by_fm: Mapping[tuple[int, int], list[Batch]],
    sim_date: date,
    committed_b: Mapping[int, int],
    committed_fm: Mapping[tuple[int, int], int],
    at_risk: Mapping[int, int],
    ss_for: Callable[[int, int], float],
) -> tuple[list[DonorBatch], dict[int, DonorInfo], dict[int, list[DonorBatch]]]:
    """Donor facilities of one medicine and their shareable batches, in facility-id order.

    Returns (all donor batches, donors by facility id, derived batches by facility id incl. facilities that
    ended up with no capacity: the alternatives report explains those)."""
    mid = mi.id
    donor_batches: list[DonorBatch] = []
    donors: dict[int, DonorInfo] = {}
    dbs_by_fac: dict[int, list[DonorBatch]] = {}
    for fid, rows in sorted(surplus_rows.items()):
        if fid not in network:
            continue  # the warehouse is never a donor (DECISIONS D5)
        evacuating = mi.cold_chain and cold_store_down(facs[fid])
        level = (stats.get((fid, mid)) or SeriesStats()).level
        if level in NON_DONOR_LEVELS and not evacuating:
            continue  # a facility at CRITICAL / HIGH risk for this medicine never gives it away
            # (unless its fridge failed: cold-chain stock cannot stay there)
        dbs = derive_donor_batches(rows, batches_by_fm.get((fid, mid), []), sim_date, committed_b, at_risk)
        dbs_by_fac[fid] = dbs
        donor = DonorInfo(
            fid,
            sum(b.qty_on_hand for b in batches_by_fm.get((fid, mid), [])),
            ss_for(fid, mid),
            committed_fm.get((fid, mid), 0),
        )
        if not dbs or donor.capacity <= 0:
            continue
        donors[fid] = donor
        donor_batches.extend(dbs)
    return donor_batches, donors, dbs_by_fac


def _collect_receivers(
    mi: MedInfo,
    candidates: set[int],
    evac: bool,
    *,
    facs: Mapping[int, Facility],
    stats: Mapping[tuple[int, int], SeriesStats],
    batches_by_fm: Mapping[tuple[int, int], list[Batch]],
    incoming: Mapping[tuple[int, int], int],
    ss_for: Callable[[int, int], float],
) -> list[ReceiverInfo]:
    """Facilities (non-donors, in id order) with a positive need for the medicine, or with a working fridge
    when cold-chain stock is being evacuated."""
    mid = mi.id
    receivers: list[ReceiverInfo] = []
    for fid in sorted(candidates):
        f = facs[fid]
        if mi.cold_chain and cold_store_down(f):
            continue  # never send cold-chain stock to a facility whose fridge is offline
        st = stats.get((fid, mid))
        if st is None:
            continue
        oh = sum(b.qty_on_hand for b in batches_by_fm.get((fid, mid), []))
        need = receiver_need(st.p90_h, ss_for(fid, mid), oh, incoming.get((fid, mid), 0))
        if need <= 0 and not (evac and f.has_cold_chain and f.fridge_online):
            continue
        receivers.append(ReceiverInfo(fid, need, st.p50_daily, bool(f.has_cold_chain), bool(f.fridge_online), st.level))
    return receivers


def run_step(ctx: PipelineContext) -> dict[str, Any]:
    """Pipeline step "optimise": transfer proposals that cover shortfalls from other facilities' surplus.

    Supersedes the engine's earlier PROPOSED transfers, then solves one CP-SAT model per medicine (greedy
    fallback) from this run's surplus, forecasts and risks. Hard rules: a donor never drops below its safety
    stock, no stock is sent that would expire before use, cold-chain stock travels only on cold-chain routes
    to working cold storage, and the distance limit holds. Writes transfer_proposals (status PROPOSED, for
    human approval) with their constraint checklist, and proposal_alternatives. Returns the proposal totals,
    the solver statistics and the greedy-baseline comparison.
    """
    from app.engines.common import rng_for

    with contextlib.suppress(ImportError):  # load OR-Tools before timing the first solve (import is not solve time)
        from ortools.sat.python import cp_model  # noqa: F401  (greedy fallback handles a missing OR-Tools)

    session: Session = ctx.session
    params: EngineParams = ctx.params
    sim_date: date = ctx.sim_date
    run_id: str = ctx.run_id
    horizon = int(params.redistribution_horizon_days)

    superseded = supersede_engine_proposals(session, run_id)

    facs = {f.id: f for f in session.scalars(select(Facility))}
    meds = {m.id: m for m in session.scalars(select(Medicine))}
    network = {fid for fid, f in facs.items() if f.type != "WAREHOUSE"}
    routes = load_routes(session)
    stats = load_series_stats(session, run_id, sim_date, horizon)
    batches_by_fm: dict[tuple[int, int], list[Batch]] = defaultdict(list)
    for b in load_batches(session, sim_date):
        batches_by_fm[(b.facility_id, b.medicine_id)].append(b)
    incoming = load_incoming(session, sim_date + timedelta(days=horizon))
    committed_fm, committed_b = load_committed_out(session)
    at_risk = {
        int(r.batch_id): int(r.units_at_risk)
        for r in session.scalars(select(ExpiryRisk).where(ExpiryRisk.run_id == run_id))
    }
    surplus_by_med: dict[int, dict[int, list[Surplus]]] = defaultdict(lambda: defaultdict(list))
    for s in session.scalars(select(Surplus).where(Surplus.run_id == run_id, Surplus.shareable_units > 0)):
        surplus_by_med[s.medicine_id][s.facility_id].append(s)

    lead_cache: dict[tuple[int, int], float] = {}

    def ss_for(fid: int, mid: int) -> float:
        if (fid, mid) not in lead_cache:
            lead_cache[(fid, mid)] = facility_lead_days(facs[fid], mid, params, session)
        st = stats.get((fid, mid)) or SeriesStats()
        return safety_stock(params, st.sd_daily, lead_cache[(fid, mid)])

    created: list[TransferProposal] = []
    evacuated: set[int] = set()  # batch ids leaving a facility whose fridge is offline
    solvers: dict[str, int] = defaultdict(int)
    baseline: dict[str, float] = defaultdict(float)
    med_stats: list[dict[str, Any]] = []
    alt_counter = {"rows": 0, "resolves": 0, "estimates": 0}
    for mid in sorted(surplus_by_med):
        med = meds.get(mid)
        if med is None:
            continue
        mi = med_info(med, params)
        donor_batches, donors, dbs_by_fac = _collect_donors(
            mi,
            surplus_by_med[mid],
            facs=facs,
            network=network,
            stats=stats,
            batches_by_fm=batches_by_fm,
            sim_date=sim_date,
            committed_b=committed_b,
            committed_fm=committed_fm,
            at_risk=at_risk,
            ss_for=ss_for,
        )
        if not donor_batches:
            continue
        evacuated.update(b.batch_id for b in donor_batches if b.evacuate)
        receivers = _collect_receivers(
            mi,
            network - set(donors),
            any(b.evacuate for b in donor_batches),
            facs=facs,
            stats=stats,
            batches_by_fm=batches_by_fm,
            incoming=incoming,
            ss_for=ss_for,
        )
        if not receivers:
            continue
        med_routes: dict[tuple[int, int], RouteInfo] = {}
        for d in donors:
            for r in receivers:
                ri = routes.get((d, r.facility_id))
                if ri is None:
                    ri = estimated_route(facs[d], facs[r.facility_id], params)
                med_routes[(d, r.facility_id)] = ri
        seed = int(rng_for(sim_date, "optimise", mid).integers(0, 2**31 - 2))
        t0 = time.perf_counter()
        res = solve_medicine(mi, donor_batches, donors.values(), receivers, med_routes, params, seed=seed)
        solve_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        solvers[res.solver] += 1
        ev_c = evaluate(mi, res, donor_batches, receivers, med_routes, params)
        ev_g: dict[str, float] | None = None
        if res.solver == "CP-SAT":  # greedy-baseline comparison on the same instance
            greedy = solve_medicine(mi, donor_batches, donors.values(), receivers, med_routes, params, method="greedy")
            ev_g = evaluate(mi, greedy, donor_batches, receivers, med_routes, params)
            for k in ("unmet_units", "waste_units", "trips", "objective"):
                baseline[f"cpsat_{k}"] += ev_c[k]
                baseline[f"greedy_{k}"] += ev_g[k]
            baseline["medicines"] += 1
        med_stats.append(_medicine_stats(mi, res, solve_ms, ev_c, ev_g))
        if res.allocations:
            props = _write_proposals(
                session,
                run_id,
                sim_date,
                mi,
                res,
                donor_batches,
                donors,
                receivers,
                med_routes,
                params,
                batches_by_fm,
                committed_b,
            )
            created.extend(props)
            alt_counter["rows"] += _write_alternatives(
                session,
                run_id,
                props,
                mi=mi,
                res=res,
                ev_opt=ev_c,
                seed=seed,
                params=params,
                facs=facs,
                network=network,
                routes=routes,
                stats=stats,
                batches_by_fm=batches_by_fm,
                committed_fm=committed_fm,
                ss_for=ss_for,
                donors=donors,
                donor_batches=donor_batches,
                dbs_by_fac=dbs_by_fac,
                receivers=receivers,
                med_routes=med_routes,
                counter=alt_counter,
            )
    session.flush()
    return {
        "proposals": len(created),
        "superseded": len(superseded),
        "medicines_solved": sum(v for k, v in solvers.items() if k != "NONE"),
        "solvers": dict(solvers),
        "units": sum(p.qty for p in created),
        "value_inr": round(sum(p.value_inr for p in created), 2),
        "waste_avoided_inr": round(sum(p.waste_avoided_inr for p in created), 2),
        "shortfall_covered_units": sum(p.shortfall_covered_units for p in created),
        "cold_chain_evacuation_units": sum(p.qty for p in created if p.batch_id in evacuated),
        "greedy_baseline": {k: round(v, 1) for k, v in sorted(baseline.items())},
        "solver_stats": {"medicines": med_stats, "totals": solver_totals(med_stats)},
        "alternatives": {
            "rows": alt_counter["rows"],
            "resolves": alt_counter["resolves"],
            "estimates": alt_counter["estimates"],
        },
    }


def _medicine_stats(
    mi: MedInfo, res: SolveResult, solve_ms: float, ev_c: Mapping[str, float], ev_g: Mapping[str, float] | None
) -> dict[str, Any]:
    """One per-medicine solver-transparency record (step summary -> GET /proposals/solver-stats)."""
    st = res.stats

    def terms(ev: Mapping[str, float]) -> dict[str, float]:
        return {
            "total": ev["objective"],
            "shortfall": ev["term_shortfall"],
            "waste": ev["term_waste"],
            "trip_cost": ev["term_trip_cost"],
            "trips": ev["term_trips"],
            "unmet_units": ev["unmet_units"],
            "waste_units": ev["waste_units"],
            "trip_count": ev["trips"],
            "trip_cost_inr": ev["trip_cost_inr"],
        }

    out: dict[str, Any] = {
        "medicine_id": mi.id,
        "medicine": mi.name,
        "ved_class": mi.ved_class,
        "cold_chain": mi.cold_chain,
        "solver": res.solver,
        "status": res.status,
        "solve_ms": solve_ms,
        "variables": st.get("variables"),
        "constraints": st.get("constraints"),
        "branches": st.get("branches"),
        "conflicts": st.get("conflicts"),
        "best_bound": st.get("best_bound"),
        "gap_pct": st.get("gap_pct"),
        "donors": st.get("donors", 0),
        "receivers": st.get("receivers", 0),
        "batches": st.get("batches", 0),
        "feasible_pairs": st.get("feasible_pairs", 0),
        "allocations": len(res.allocations),
        "objective": terms(ev_c),
        "greedy": terms(ev_g) if ev_g is not None else None,
        "improvement_pct": None,
    }
    if ev_g is not None:
        g = float(ev_g["objective"])
        out["improvement_pct"] = round(100.0 * (g - float(ev_c["objective"])) / g, 2) if g > 1e-9 else 0.0
    return out


def solver_totals(med_stats: list[dict[str, Any]]) -> dict[str, Any]:
    """Totals over the per-medicine records: model size, time, and CP-SAT vs greedy on the same instances."""
    cps = [m for m in med_stats if m["solver"] == "CP-SAT" and m["greedy"] is not None]
    obj_c = sum(float(m["objective"]["total"]) for m in cps)
    obj_g = sum(float(m["greedy"]["total"]) for m in cps)

    def tot(rows: list[dict[str, Any]], side: str, key: str) -> float:
        return round(sum(float(m[side][key]) for m in rows), 1)

    return {
        "medicines": len(med_stats),
        "cpsat_medicines": len(cps),
        "greedy_medicines": sum(1 for m in med_stats if m["solver"] == "GREEDY"),
        "no_feasible_pair_medicines": sum(1 for m in med_stats if m["solver"] == "NONE"),
        "optimal": sum(1 for m in med_stats if m["status"] == "OPTIMAL"),
        "variables": sum(int(m["variables"] or 0) for m in med_stats),
        "constraints": sum(int(m["constraints"] or 0) for m in med_stats),
        "solve_ms": round(sum(float(m["solve_ms"] or 0.0) for m in med_stats), 1),
        "max_gap_pct": max((float(m["gap_pct"] or 0.0) for m in cps), default=0.0),
        "objective_cpsat": round(obj_c, 1),
        "objective_greedy": round(obj_g, 1),
        "improvement_pct": round(100.0 * (obj_g - obj_c) / obj_g, 2) if obj_g > 1e-9 else 0.0,
        "medicines_improved": sum(
            1 for m in cps if float(m["greedy"]["total"]) > float(m["objective"]["total"]) + 1e-6
        ),
        "medicines_worse": sum(1 for m in cps if float(m["greedy"]["total"]) + 1e-6 < float(m["objective"]["total"])),
        "unmet_units": {"cpsat": tot(cps, "objective", "unmet_units"), "greedy": tot(cps, "greedy", "unmet_units")},
        "waste_units": {"cpsat": tot(cps, "objective", "waste_units"), "greedy": tot(cps, "greedy", "waste_units")},
        "trips": {"cpsat": tot(cps, "objective", "trip_count"), "greedy": tot(cps, "greedy", "trip_count")},
        "trip_cost_inr": {
            "cpsat": tot(cps, "objective", "trip_cost_inr"),
            "greedy": tot(cps, "greedy", "trip_cost_inr"),
        },
    }


def _write_alternatives(
    session: Session,
    run_id: str,
    props: list[TransferProposal],
    *,
    mi: MedInfo,
    res: SolveResult,
    ev_opt: Mapping[str, float],
    seed: int,
    params: EngineParams,
    facs: Mapping[int, Facility],
    network: set[int],
    routes: Mapping[tuple[int, int], RouteInfo],
    stats: Mapping[tuple[int, int], SeriesStats],
    batches_by_fm: Mapping[tuple[int, int], list[Batch]],
    committed_fm: Mapping[tuple[int, int], int],
    ss_for: Callable[[int, int], float],
    donors: Mapping[int, DonorInfo],
    donor_batches: list[DonorBatch],
    dbs_by_fac: Mapping[int, list[DonorBatch]],
    receivers: list[ReceiverInfo],
    med_routes: Mapping[tuple[int, int], RouteInfo],
    counter: dict[str, int],
) -> int:
    """Store, per proposal, up to MAX_ALTERNATIVES other donors (nearest to the receiver first) with the
    binding reason they were not chosen. Feasible ones are priced by a forced CP-SAT re-solve."""
    mid = mi.id
    recv = {r.facility_id: r for r in receivers}
    chosen: dict[int, set[int]] = defaultdict(set)
    for p in props:
        chosen[p.to_facility_id].add(p.from_facility_id)
    priced: dict[tuple[int, int], tuple[str, str, dict[str, Any]]] = {}
    per_receiver: dict[int, list[tuple[int, int, int | None, float, tuple[str, str, dict[str, Any]]]]] = {}
    for j, chosen_set in sorted(chosen.items()):
        r = recv.get(j)
        if r is None or r.need <= 0:
            continue  # pure evacuation target: no need of its own to compare donors against
        cands = []
        for fid in sorted(network):
            if fid == j or fid in chosen_set:
                continue
            on_hand = sum(b.qty_on_hand for b in batches_by_fm.get((fid, mid), []))
            if on_hand <= 0:
                continue
            route = routes.get((fid, j)) or estimated_route(facs[fid], facs[j], params)
            cands.append((route.distance_km, fid, route, on_hand))
        cands.sort(key=lambda c: (c[0], c[1]))
        rows = []
        for _km, fid, route, on_hand in cands[:MAX_ALTERNATIVES]:
            evacuating = mi.cold_chain and cold_store_down(facs[fid])
            level = (stats.get((fid, mid)) or SeriesStats()).level
            dbs = dbs_by_fac.get(fid, [])
            why = binding_reason(
                mi,
                r,
                route,
                params,
                level=level,
                evacuating=evacuating,
                on_hand=on_hand,
                committed_out=int(committed_fm.get((fid, mid), 0)),
                safety_stock_units=ss_for(fid, mid),
                batches=dbs,
            )
            if why is None:
                if (fid, j) not in priced:
                    priced[(fid, j)] = _price_alternative(
                        mi,
                        res,
                        ev_opt,
                        seed,
                        params,
                        fid,
                        j,
                        chosen_set,
                        donors,
                        donor_batches,
                        receivers,
                        med_routes,
                        counter,
                    )
                why = priced[(fid, j)]
            donor = donors.get(fid)
            avail = min(sum(b.shareable for b in dbs), donor.capacity) if donor is not None and dbs else 0
            best_batch = max(dbs, key=lambda b: (b.days_to_expiry, -b.batch_id)).batch_id if dbs else None
            rows.append((fid, avail, why[2].get("batch_id", best_batch), route.distance_km, why))
        per_receiver[j] = rows
    n = 0
    for p in props:
        for fid, avail, bid, km, (key, text, details) in per_receiver.get(p.to_facility_id, []):
            session.add(
                ProposalAlternative(
                    proposal_id=p.id,
                    run_id=run_id,
                    facility_id=fid,
                    batch_id=bid,
                    available_units=int(avail),
                    distance_km=round(float(km), 1),
                    reason_key=key,
                    reason=text,
                    details=details,
                )
            )
            n += 1
    return n


def _price_alternative(
    mi: MedInfo,
    res: SolveResult,
    ev_opt: Mapping[str, float],
    seed: int,
    params: EngineParams,
    fid: int,
    j: int,
    chosen_set: set[int],
    donors: Mapping[int, DonorInfo],
    donor_batches: list[DonorBatch],
    receivers: list[ReceiverInfo],
    med_routes: Mapping[tuple[int, int], RouteInfo],
    counter: dict[str, int],
) -> tuple[str, str, dict[str, Any]]:
    """HIGHER_COST: the objective increase if the plan were forced to use the trip fid -> j."""
    route = med_routes.get((fid, j))
    chosen_cost = min((med_routes[(c, j)].cost_per_trip_inr for c in chosen_set if (c, j) in med_routes), default=0.0)
    chosen_km = min((med_routes[(c, j)].distance_km for c in chosen_set if (c, j) in med_routes), default=0.0)
    alt_cost = route.cost_per_trip_inr if route is not None else 0.0
    given = sum(a.qty for a in res.allocations if a.donor_id == fid)
    details: dict[str, Any] = {
        "objective_chosen": ev_opt["objective"],
        "alt_trip_cost_inr": round(alt_cost, 1),
        "chosen_trip_cost_inr": round(chosen_cost, 1),
        "delta_trip_cost_inr": round(alt_cost - chosen_cost, 1),
        "alt_distance_km": round(route.distance_km, 1) if route is not None else None,
        "chosen_distance_km": round(chosen_km, 1),
        "units_given_to_other_receivers": int(given),
    }
    forced: SolveResult | None = None
    if res.solver == "CP-SAT" and counter["resolves"] < MAX_ALT_RESOLVES:
        counter["resolves"] += 1
        forced = solve_medicine(
            mi,
            donor_batches,
            donors.values(),
            receivers,
            med_routes,
            params,
            seed=seed,
            force_trip=(fid, j),
            time_limit_s=min(ALT_RESOLVE_TIME_S, params.opt_time_limit_s),
        )
    if forced is not None and forced.solver == "CP-SAT":
        ev_f = evaluate(mi, forced, donor_batches, receivers, med_routes, params)
        delta = round(float(ev_f["objective"]) - float(ev_opt["objective"]), 1)
        details.update(
            method="forced re-solve (CP-SAT, y[candidate, receiver] = 1)",
            objective_if_forced=ev_f["objective"],
            delta_objective=delta,
            delta_unmet_units=round(ev_f["unmet_units"] - ev_opt["unmet_units"], 1),
            delta_waste_units=round(ev_f["waste_units"] - ev_opt["waste_units"], 1),
            delta_trips=round(ev_f["trips"] - ev_opt["trips"], 1),
            forced_status=forced.status,
        )
        if delta > 0:
            why: list[str] = []
            d_unmet = ev_f["unmet_units"] - ev_opt["unmet_units"]
            d_waste = ev_f["waste_units"] - ev_opt["waste_units"]
            if d_unmet > 0:
                why.append(f"{d_unmet:g} more units of need left unmet")
            if d_waste > 0:
                why.append(f"{d_waste:g} more units expiring unused")
            why.append(f"trip cost {alt_cost - chosen_cost:+.0f} INR vs the chosen donor")
            text = f"Feasible, but choosing it would worsen the plan by {delta:g} objective points: " + "; ".join(why)
            if given > 0:
                text += f" (its stock already covers {given} units for other receivers)"
            text += "."
        elif delta < 0 and res.status != "OPTIMAL":
            # the main solve stopped at its time limit (FEASIBLE): forcing this trip found a better plan
            text = (
                f"Feasible, and forcing it found a plan {-delta:g} objective points better: the solve stopped at "
                f"its time limit (status {res.status}), so the chosen donor is not proven best."
            )
        else:  # equal, or lower only through the stockout-level tie-break that evaluate() does not score
            text = (
                "Feasible and equally good on the objective; the solver's tie-break chose the other donor "
                f"(trip cost {alt_cost - chosen_cost:+.0f} INR)."
            )
    else:
        counter["estimates"] += 1
        delta = round(params.opt_gamma * (alt_cost - chosen_cost), 1)
        details.update(
            method="estimate (trip-cost difference only; re-solve budget used or greedy run)", delta_objective=delta
        )
        text = (
            f"Feasible, but its trip costs {alt_cost - chosen_cost:+.0f} INR more than the chosen donor's."
            if alt_cost > chosen_cost
            else "Feasible, but the optimiser preferred the chosen donor overall."
        )
    return ("HIGHER_COST", text, details)


def _write_proposals(
    session: Session,
    run_id: str,
    sim_date: date,
    mi: MedInfo,
    res: SolveResult,
    donor_batches: list[DonorBatch],
    donors: Mapping[int, DonorInfo],
    receivers: list[ReceiverInfo],
    routes: Mapping[tuple[int, int], RouteInfo],
    params: EngineParams,
    batches_by_fm: Mapping[tuple[int, int], list[Batch]],
    committed_b: Mapping[int, int],
) -> list[TransferProposal]:
    dbs = {b.batch_id: b for b in donor_batches}
    recv = {r.facility_id: r for r in receivers}
    batch_rows = {b.id: b for lst in batches_by_fm.values() for b in lst}
    tot_b: dict[int, int] = defaultdict(int)
    trips: dict[tuple[int, int], int] = defaultdict(int)
    for a in res.allocations:
        tot_b[a.batch_id] += a.qty
        trips[(a.donor_id, a.receiver_id)] += 1
    covered_left = {fid: r.need for fid, r in recv.items()}
    order = sorted(
        res.allocations,
        key=lambda a: (
            -LEVEL_SEVERITY.get(recv[a.receiver_id].level or "", 0),
            a.receiver_id,
            dbs[a.batch_id].days_to_expiry,
            a.batch_id,
        ),
    )
    out: list[TransferProposal] = []
    for a in order:
        db, donor, r = dbs[a.batch_id], donors[a.donor_id], recv[a.receiver_id]
        route = routes[(a.donor_id, a.receiver_id)]
        covered = min(a.qty, covered_left[a.receiver_id])
        covered_left[a.receiver_id] -= covered
        waste_units = a.qty * min(1.0, db.units_at_risk / tot_b[a.batch_id]) if tot_b[a.batch_id] else 0.0
        available = min(db.shareable, donor.capacity)
        brow = batch_rows.get(a.batch_id)
        batch_qty = (int(brow.qty_on_hand) - int(committed_b.get(a.batch_id, 0))) if brow is not None else None
        checks = build_checks(
            med=mi,
            qty=a.qty,
            donor=donor,
            batch_qty=batch_qty,
            days_to_expiry=db.days_to_expiry,
            receiver=r,
            route=route,
            params=params,
            available=available,
        )
        p = TransferProposal(
            run_id=run_id,
            medicine_id=mi.id,
            batch_id=a.batch_id,
            from_facility_id=a.donor_id,
            to_facility_id=a.receiver_id,
            qty=a.qty,
            status="PROPOSED",
            score=proposal_score(
                mi,
                covered,
                waste_units,
                route.cost_per_trip_inr,
                params,
                1.0 / trips[(a.donor_id, a.receiver_id)],
                evacuated_units=waste_units if db.evacuate else 0.0,
            ),
            value_inr=round(a.qty * mi.unit_cost_inr, 2),
            waste_avoided_inr=round(waste_units * mi.unit_cost_inr, 2),
            shortfall_covered_units=int(covered),
            distance_km=round(route.distance_km, 1),
            travel_minutes=round(route.travel_minutes, 1),
            constraint_checks=checks,
            solver=res.solver,
            source="ENGINE",
            created_sim_date=sim_date,
        )
        session.add(p)
        out.append(p)
    session.flush()
    return out
