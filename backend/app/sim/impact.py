"""Impact simulator: replay N simulated days under three policies.

Counterfactual replay that starts from the CURRENT database state (facilities, medicines, usable
batches, routes, pending shipments) and runs entirely IN MEMORY (nothing is written to the DB).
All three policies face the SAME demand paths: demand is generated once per day with the simulator's
demand model (app.sim.demand, no outbreaks, scenarios ignored) and a deterministic RNG
(rng_for("impact", seed, date)), so the only difference between the runs is the policy.

Day loop (same for every policy): receive due shipments -> write off expired lots (counted as waste at
unit cost, facilities and warehouse) -> issue demand FEFO (unmet units = shortage; a facility x
medicine day with unmet demand = one stockout day) -> the policy's ordering / transfers -> the
district warehouse's weekly supplier review (one common rule for all policies).

Policies (facility level; the warehouse supplies every facility after the facility lead time):
- REACTIVE: a facility orders from the warehouse only when it has run out (order-up-to 45 days of the
  historical mean), no transfers, no forecasting.
- STATIC_MAXMIN: weekly max-min review with safety stock from the historical mean / sd (no
  forecasting), no transfers (app.engines.procurement.policy).
- MEDRELAY: weekly cycle: forecast (recent 28-day mean x seasonal factor), redistribution with the
  real optimiser (app.engines.redistribute.solve_medicine, hard rules: donor safety stock, shelf life,
  cold chain, distance), then max-min procurement for the remaining need.

Uncertainty (docs/engines/impact.md): the replay is repeated over R independent
demand replications (replication 0 = the original single run, so its KPIs are unchanged; replication r >= 1
uses rng_for("impact", seed, date, "rep", r)). The three policies share the same demand inside a
replication (common random numbers), so policy differences are PAIRED per replication. Reported: per policy
and KPI {mean, std, p05, p50, p95, min, max}; paired differences MedRelay minus each baseline {diff_mean,
95% t-interval, p05, p95, win/tie/loss share, exact sign-test p}; cost-effectiveness (transport INR per
stockout day avoided as a ratio of means, percentile-bootstrap CI over replications); and on request a
one-at-a-time sensitivity (tornado) over lead time, demand level, service level and transfer distance.
Replications run in a thread pool (CP-SAT releases the GIL; every job is independent and seeded, so the
result does not depend on the thread count).

Every number is SIMULATED: the response is labelled "Simulated outcome on simulated data".
"""

from __future__ import annotations

import copy
import math
import os
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any

import numpy as np
from scipy import stats
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Batch, ConsumptionDaily, Facility, IncomingShipment, LeadTime, Medicine
from app.engines import redistribute as rd
from app.engines.common import get_sim_state, rng_for
from app.engines.params import EngineParams, load_params, params_dict
from app.engines.procurement import policy as maxmin_policy
from app.engines.surplus import shareable_split
from app.sim import demand, history
from app.sim.clock import history_anchor

LABEL = "Simulated outcome on simulated data"
POLICIES: tuple[tuple[str, str], ...] = (
    ("REACTIVE", "Reactive (order when empty, no transfers)"),
    ("STATIC_MAXMIN", "Static max-min (no forecasting, no transfers)"),
    ("MEDRELAY", "MedRelay (forecast, transfers, then procurement)"),
)
MIN_DAYS, MAX_DAYS, DEFAULT_DAYS = 7, 180, 90
REACTIVE_COVER_DAYS = history.TARGET_COVER_DAYS  # same cover target as the current monthly practice
RECENT_DAYS = history.RECENT_WINDOW  # 28-day window for the MedRelay forecast
CYCLE_DAYS = 7  # weekly review (max-min and MedRelay)
SUPPLIER_EXPIRY_DAYS = 540  # shelf life of a supplier delivery without a stated expiry
SOLVER_METHOD = "auto"  # CP-SAT (fast on these small per-medicine models), greedy fallback
SOLVER_TIME_LIMIT_S = 2.0
TRANSFER_HORIZON_DAYS = 7  # default = facility lead time: transfers bridge the gap until a warehouse order arrives
DEFAULT_REPLICATIONS = 20  # API default (the library default stays 1 = the original single replay)
MIN_REPLICATIONS, MAX_REPLICATIONS = 1, 50
SENSITIVITY_REPLICATIONS = 5  # replications per tornado variant (common random numbers with the main run)
MAX_WORKERS = 4  # thread pool size cap for replications
BOOTSTRAP_RESAMPLES = 2000
KPI_KEYS: tuple[str, ...] = (
    "stockout_days",
    "unmet_units",
    "units_expired",
    "value_wasted_inr",
    "transfers",
    "transport_cost_inr",
    "service_level",
)
# +1 = higher is better, -1 = lower is better, 0 = neither (transfers are a means, not an outcome)
KPI_BETTER: dict[str, int] = {
    "stockout_days": -1,
    "unmet_units": -1,
    "units_expired": -1,
    "value_wasted_inr": -1,
    "transfers": 0,
    "transport_cost_inr": -1,
    "service_level": 1,
}
NOTES = (
    "Counterfactual replay from the current simulated state; nothing is written to the database.",
    "All three policies face the same simulated demand (same seed); scenarios and outbreaks are ignored.",
    "Stockout days count facility x medicine days with unmet demand; service level = 1 - unmet / demand.",
    "Expired units are written off at unit cost (facilities and the district warehouse).",
    "Transfers count donor -> receiver movements per medicine; transport cost is charged once per trip per day.",
)


# ---------------------------------------------------------------- in-memory world


@dataclass
class _Lot:
    bid: int
    exp: int  # expiry as a day index relative to the start date (usable on day t while exp > t)
    qty: int


@dataclass
class _Arrival:
    fid: int
    mid: int
    qty: int
    exp: int | None = None  # None -> issue FEFO from the warehouse on arrival (replenishment)


@dataclass
class _World:
    lots: dict[tuple[int, int], list[_Lot]]
    arrivals: dict[int, list[_Arrival]]
    pending: dict[tuple[int, int], list[tuple[int, int]]]  # (fid, mid) -> [(arrival day, qty)]
    next_bid: int
    kpi: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    series: list[dict[str, Any]] = field(default_factory=list)

    def new_bid(self) -> int:
        self.next_bid += 1
        return self.next_bid

    def schedule(self, t: int, a: _Arrival) -> None:
        self.arrivals[t].append(a)
        self.pending[(a.fid, a.mid)].append((t, a.qty))

    def add_lot(self, fid: int, mid: int, qty: int, exp: int) -> None:
        if qty <= 0:
            return
        lst = self.lots.setdefault((fid, mid), [])
        lst.append(_Lot(self.new_bid(), exp, int(qty)))
        lst.sort(key=lambda x: (x.exp, x.bid))

    def on_hand(self, key: tuple[int, int], t: int) -> int:
        return sum(lot.qty for lot in self.lots.get(key, ()) if lot.exp > t)

    def incoming(self, key: tuple[int, int], until: int) -> int:
        return sum(q for (ta, q) in self.pending.get(key, ()) if ta <= until)

    def pending_total(self, key: tuple[int, int]) -> int:
        return sum(q for (_ta, q) in self.pending.get(key, ()))

    def issue(self, key: tuple[int, int], qty: int, t: int, min_shelf: int = 0) -> list[tuple[int, int]]:
        """FEFO issue of up to qty units from lots with exp > t + min_shelf. Returns [(exp, units)]."""
        out: list[tuple[int, int]] = []
        lst = self.lots.get(key)
        if not lst or qty <= 0:
            return out
        left = int(qty)
        for lot in lst:
            if left <= 0:
                break
            if lot.exp <= t + min_shelf or lot.qty <= 0:
                continue
            n = min(left, lot.qty)
            lot.qty -= n
            left -= n
            out.append((lot.exp, n))
        self.lots[key] = [lot for lot in lst if lot.qty > 0]
        return out


@dataclass(frozen=True)
class _Base:
    """Everything loaded from the DB once (shared, read-only, by the three policy runs)."""

    start: date
    days: int
    seed: int
    params: EngineParams
    wh_id: int | None
    network: tuple[int, ...]  # non-warehouse facility ids
    facs: dict[int, Facility]
    meds: dict[int, Medicine]
    med_infos: dict[int, rd.MedInfo]
    keys: tuple[tuple[int, int], ...]  # demand series (profiles), index-aligned with the arrays below
    seasons: tuple[str | None, ...]  # season key per series (None = flat / Scenario 0 rate)
    demand: np.ndarray  # [S, days] simulated demand (same for every policy)
    recent: np.ndarray  # [S, RECENT_DAYS + days] last 28 days of history then the simulated demand
    hist_mean: np.ndarray  # [S] historical mean daily demand (365 days)
    hist_sd: np.ndarray  # [S]
    lots: dict[tuple[int, int], list[tuple[int, int, int]]]  # (fid, mid) -> [(bid, exp, qty)]
    shipments: tuple[tuple[int, int, int, int, int | None], ...]  # (day, fid, mid, qty, exp or None)
    wh_lead: dict[int, int]  # supplier lead time (days) per medicine
    routes: dict[tuple[int, int], rd.RouteInfo]
    anchor_offset: int  # day index of the start date in the replenishment calendar
    max_bid: int
    # shared precomputation for the replications (computed once per state, reused by every replication)
    hist_recent: np.ndarray | None = None  # [S, RECENT_DAYS] last 28 days of history
    mus: np.ndarray | None = None  # [S, days] expected daily demand (demand model, before noise)
    ks: np.ndarray | None = None  # [S] NB dispersion per series
    s0: tuple[tuple[int, float], ...] = ()  # (series index, rate) of the Scenario 0 low-noise series


def _demand_paths(base: _Base, rep: int) -> np.ndarray:
    """[S, days] integer demand of replication `rep` (rep 0 = the original single-run demand, bit for bit).

    Mirrors app.sim.demand.sample_day (same RNG consumption order: one NB draw per series, then the Scenario 0
    low-noise draws) but reuses the precomputed expected means, so a replication costs ~days RNG calls.
    """
    n_s = len(base.keys)
    dem = np.zeros((n_s, base.days), dtype=np.int64)
    if not n_s or base.mus is None or base.ks is None:
        return dem
    for t in range(base.days):
        iso = (base.start + timedelta(days=t)).isoformat()
        rng = rng_for("impact", base.seed, iso) if rep == 0 else rng_for("impact", base.seed, iso, "rep", rep)
        col = demand.sample_nb(rng, base.mus[:, t], base.ks)
        for i, rate in base.s0:
            col[i] = int(demand.sample_low_noise(rng, rate, 1)[0])
        dem[:, t] = col
    return dem


def _with_demand(base: _Base, dem: np.ndarray) -> _Base:
    """The same state facing another demand path (history window + the new simulated demand)."""
    hist = base.hist_recent if base.hist_recent is not None else base.recent[:, :RECENT_DAYS]
    return replace(base, demand=dem, recent=np.concatenate([hist, dem.astype(float)], axis=1))


def _scaled_demand(base: _Base, dem: np.ndarray, rep: int, mult: float) -> np.ndarray:
    """Demand x mult with unbiased stochastic rounding floor(x * m + U); U is shared by every multiplier of a
    replication (common random numbers), so a larger multiplier never gives less demand in any cell."""
    if mult == 1.0:
        return dem
    u = rng_for("impact-demand-scale", base.seed, rep).random(dem.shape)
    return np.floor(dem.astype(float) * float(mult) + u).astype(np.int64)


def _load_base(session: Session, days: int) -> _Base:
    st = get_sim_state(session)
    start: date = st.current_sim_date
    params = load_params(session)
    facs = {f.id: f for f in session.scalars(select(Facility))}
    meds = {m.id: m for m in session.scalars(select(Medicine))}
    wh = next((f for f in sorted(facs.values(), key=lambda x: x.id) if f.type == "WAREHOUSE"), None)
    network = tuple(sorted(fid for fid, f in facs.items() if f.type != "WAREHOUSE"))
    profiles = demand.build_profiles(list(facs.values()), list(meds.values()))
    keys = tuple(p.key for p in profiles)
    idx = {k: i for i, k in enumerate(keys)}
    n_s = len(keys)

    # expected daily demand per series (no outbreaks): computed once, shared by every replication; the demand
    # paths of replication 0 are drawn from it exactly like demand.sample_day (identical for every policy)
    dates = demand.date_range(start, days)
    mus = np.zeros((n_s, days), dtype=float)
    for i, p in enumerate(profiles):
        mus[i] = demand.expected_means(p, dates)
    ks = np.array([p.dispersion for p in profiles], dtype=float)
    s0 = tuple((i, float(p.s0_rate)) for i, p in enumerate(profiles) if p.s0_rate is not None)

    # history: last 28 days (MedRelay forecast window) and the full-year mean / sd (static max-min)
    recent_hist = np.zeros((n_s, RECENT_DAYS), dtype=float)
    since = start - timedelta(days=RECENT_DAYS)
    for fid, mid, d, q in session.execute(
        select(
            ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id, ConsumptionDaily.date, ConsumptionDaily.demand
        ).where(ConsumptionDaily.date >= since, ConsumptionDaily.date < start)
    ):
        ix = idx.get((int(fid), int(mid)))
        if ix is not None:
            recent_hist[ix, (d - since).days] = float(q or 0)
    hist_mean = np.zeros(n_s, dtype=float)
    hist_sd = np.zeros(n_s, dtype=float)
    year_ago = start - timedelta(days=history.HISTORY_DAYS)
    for fid, mid, n, s1, s2 in session.execute(
        select(
            ConsumptionDaily.facility_id,
            ConsumptionDaily.medicine_id,
            func.count(),
            func.sum(ConsumptionDaily.demand),
            func.sum(ConsumptionDaily.demand * ConsumptionDaily.demand),
        )
        .where(ConsumptionDaily.date >= year_ago, ConsumptionDaily.date < start)
        .group_by(ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id)
    ):
        ix = idx.get((int(fid), int(mid)))
        if ix is None or not n:
            continue
        mean = float(s1 or 0) / int(n)
        var = max(0.0, float(s2 or 0) / int(n) - mean * mean)
        hist_mean[ix], hist_sd[ix] = mean, math.sqrt(var)

    lots: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
    max_bid = 0
    for b in session.scalars(
        select(Batch).where(Batch.qty_on_hand > 0, Batch.expiry_date > start).order_by(Batch.expiry_date, Batch.id)
    ):
        lots[(b.facility_id, b.medicine_id)].append((int(b.id), (b.expiry_date - start).days, int(b.qty_on_hand)))
        max_bid = max(max_bid, int(b.id))

    ships: list[tuple[int, int, int, int, int | None]] = []
    for s in session.scalars(
        select(IncomingShipment).where(IncomingShipment.status == "PENDING").order_by(IncomingShipment.id)
    ):
        t = max(0, (s.expected_date - start).days)
        if s.source == "REPLENISHMENT" and wh is not None and s.facility_id != wh.id:
            exp = None  # taken FEFO from the warehouse on arrival (like the time machine)
        else:
            exp = (s.expiry_date - start).days if s.expiry_date is not None else t + SUPPLIER_EXPIRY_DAYS
        ships.append((t, int(s.facility_id), int(s.medicine_id), int(s.qty), exp))

    wh_lead: dict[int, int] = {}
    for lt in session.scalars(select(LeadTime).order_by(LeadTime.id)):
        wh_lead.setdefault(
            int(lt.medicine_id), max(1, int(round(float(lt.mean_lead_days) + float(lt.delay_days or 0.0))))
        )

    routes = rd.load_routes(session)
    for fa in network:
        for fb in network:
            if fa != fb and (fa, fb) not in routes:
                routes[(fa, fb)] = rd.estimated_route(facs[fa], facs[fb], params)

    seasons = tuple(None if p.s0_rate is not None or p.season == "flat" else p.season for p in profiles)
    base = _Base(
        start=start,
        days=days,
        seed=int(st.seed),
        params=params,
        wh_id=wh.id if wh is not None else None,
        network=network,
        facs=facs,
        meds=meds,
        med_infos={mid: rd.med_info(m, params) for mid, m in meds.items()},
        keys=keys,
        seasons=seasons,
        demand=np.zeros((n_s, days), dtype=np.int64),
        recent=recent_hist,
        hist_mean=hist_mean,
        hist_sd=hist_sd,
        lots=dict(lots),
        shipments=tuple(ships),
        wh_lead=wh_lead,
        routes=routes,
        anchor_offset=(start - history_anchor()).days,
        max_bid=max_bid,
        hist_recent=recent_hist,
        mus=mus,
        ks=ks,
        s0=s0,
    )
    return _with_demand(base, _demand_paths(base, 0))


def _new_world(base: _Base) -> _World:
    w = _World(
        lots={k: [_Lot(bid, exp, q) for bid, exp, q in v] for k, v in base.lots.items()},
        arrivals=defaultdict(list),
        pending=defaultdict(list),
        next_bid=base.max_bid,
    )
    for t, fid, mid, qty, exp in base.shipments:
        w.schedule(t, _Arrival(fid, mid, qty, exp))
    return w


# ---------------------------------------------------------------- shared day mechanics


def _receive(base: _Base, w: _World, t: int) -> None:
    for a in w.arrivals.pop(t, []):
        key = (a.fid, a.mid)
        lst = w.pending.get(key, [])
        for i, (ta, q) in enumerate(lst):
            if ta == t and q == a.qty:
                lst.pop(i)
                break
        if a.exp is not None:
            w.add_lot(a.fid, a.mid, a.qty, a.exp)
        elif base.wh_id is not None:
            for exp, n in w.issue((base.wh_id, a.mid), a.qty, t, history.MIN_SHELF_FOR_SUPPLY):
                w.add_lot(a.fid, a.mid, n, exp)


def _write_off(base: _Base, w: _World, t: int) -> None:
    for (_fid, mid), lst in w.lots.items():
        if not any(lot.exp <= t for lot in lst):
            continue
        cost = float(base.meds[mid].unit_cost_inr or 0.0) if mid in base.meds else 0.0
        keep = []
        for lot in lst:
            if lot.exp <= t:
                w.kpi["units_expired"] += lot.qty
                w.kpi["value_wasted_inr"] += lot.qty * cost
            else:
                keep.append(lot)
        lst[:] = keep


def _issue_demand(base: _Base, w: _World, t: int) -> int:
    stockouts = 0
    col = base.demand[:, t]
    for i, key in enumerate(base.keys):
        q = int(col[i])
        if q <= 0:
            continue
        got = sum(n for _e, n in w.issue(key, q, t))
        w.kpi["demand_units"] += q
        if got < q:
            w.kpi["unmet_units"] += q - got
            w.kpi["stockout_days"] += 1
            stockouts += 1
    return stockouts


def _lead_days(p: EngineParams) -> int:
    """Facility lead time in whole days, rounded half-up (7.0 -> 7, 3.5 -> 4, 10.5 -> 11)."""
    return max(1, int(math.floor(float(p.facility_lead_time_days) + 0.5)))


def _order_from_warehouse(base: _Base, w: _World, t: int, key: tuple[int, int], qty: int) -> None:
    if qty > 0:
        w.schedule(t + _lead_days(base.params), _Arrival(key[0], key[1], int(qty)))


def _warehouse_review(base: _Base, w: _World, t: int) -> None:
    """Common for every policy: the time machine's weekly supplier rule on the network's recent demand."""
    if base.wh_id is None or (base.anchor_offset + t) % history.WAREHOUSE_REVIEW_DAYS != 0:
        return
    window = base.recent[:, t + 1 : t + 1 + RECENT_DAYS]
    net: dict[int, float] = defaultdict(float)
    for i, (_fid, mid) in enumerate(base.keys):
        net[mid] += float(window[i].mean()) if window.shape[1] else 0.0
    for mid in sorted(base.meds):
        m = base.meds[mid]
        key = (base.wh_id, mid)
        lead = base.wh_lead.get(mid, 21)
        pos = w.on_hand(key, t) + w.pending_total(key)
        qty = history.warehouse_order_qty(net.get(mid, 0.0), pos, float(lead), int(m.pack_size or 1))
        if qty > 0:
            w.schedule(t + lead, _Arrival(base.wh_id, mid, qty, t + lead + SUPPLIER_EXPIRY_DAYS))


def _stock_value(base: _Base, w: _World, t: int) -> float:
    total = 0.0
    for (fid, mid), lst in w.lots.items():
        if fid == base.wh_id:
            continue
        cost = float(base.meds[mid].unit_cost_inr or 0.0) if mid in base.meds else 0.0
        total += cost * sum(lot.qty for lot in lst if lot.exp > t)
    return total


# ---------------------------------------------------------------- policies


def _reactive(base: _Base, w: _World, t: int) -> None:
    for i, key in enumerate(base.keys):
        mean = float(base.hist_mean[i])
        if mean <= 0 or w.on_hand(key, t + 1) > 0 or w.pending_total(key) > 0:
            continue
        pack = int(base.meds[key[1]].pack_size or 1)
        _order_from_warehouse(base, w, t, key, history.round_up_packs(REACTIVE_COVER_DAYS * mean, pack))


def _maxmin_order(base: _Base, w: _World, t: int, key: tuple[int, int], mean: float, sd: float) -> None:
    p = base.params
    lead = float(p.facility_lead_time_days)
    pol = maxmin_policy(
        mean_daily=mean,
        sd_daily=sd,
        lead_days=lead,
        review_days=float(p.review_period_days),
        z=float(p.z),
        on_hand=w.on_hand(key, t + 1),
        incoming=w.incoming(key, t + math.ceil(lead)),
        committed_out=0,
        transfer_in=0,
        pack_size=int(base.meds[key[1]].pack_size or 1),
    )
    _order_from_warehouse(base, w, t, key, pol.qty)


def _static_maxmin(base: _Base, w: _World, t: int) -> None:
    if t % CYCLE_DAYS != 0:
        return
    for i, key in enumerate(base.keys):
        if base.hist_mean[i] > 0:
            _maxmin_order(base, w, t, key, float(base.hist_mean[i]), float(base.hist_sd[i]))


def _forecast(base: _Base, t: int) -> tuple[np.ndarray, np.ndarray]:
    """Recent 28-day mean x seasonal ratio (next review cycle + lead time vs the last 28 days)."""
    window = base.recent[:, t + 1 : t + 1 + RECENT_DAYS]
    mean = window.mean(axis=1)
    sd = window.std(axis=1)
    today = base.start + timedelta(days=t + 1)
    ahead = int(base.params.facility_lead_time_days) + CYCLE_DAYS
    past_days = [today - timedelta(days=k) for k in range(1, RECENT_DAYS + 1)]
    next_days = [today + timedelta(days=k) for k in range(ahead)]
    ratios: dict[str, float] = {}
    for key in {s for s in base.seasons if s}:
        past = float(np.mean([demand.seasonal_factor(key, d) for d in past_days]))
        nxt = float(np.mean([demand.seasonal_factor(key, d) for d in next_days]))
        ratios[key] = nxt / past if past > 0 else 1.0
    factor = np.array([ratios.get(s, 1.0) if s else 1.0 for s in base.seasons], dtype=float)
    mean = mean * factor
    sd = np.maximum(sd * factor, np.sqrt(np.maximum(mean, 0.0)) * 0.5)
    return mean, sd


def _risk_level(cover_days: float, lead: float) -> str:
    if cover_days < lead:
        return "CRITICAL"
    if cover_days < lead + CYCLE_DAYS:
        return "HIGH"
    if cover_days < 2 * (lead + CYCLE_DAYS):
        return "MEDIUM"
    return "LOW"


@dataclass(frozen=True)
class _Cycle:
    """One MedRelay redistribution cycle: replay inputs and state, the day index, params, lead time and horizon."""

    base: _Base
    w: _World
    t: int
    p: EngineParams
    lead: float
    horizon: int


def _near_expiry(lots: list[_Lot], mu: float, t: int) -> list[tuple[int, int]]:
    """(batch id, units) expected to expire unused at mean daily demand mu, consuming the lots FEFO."""
    used = 0.0
    near: list[tuple[int, int]] = []
    for lot in lots:  # FEFO projection: units expected to expire unused
        dte = lot.exp - (t + 1)
        consumed = min(max(mu * dte - used, 0.0), float(lot.qty))
        used += consumed
        risk = int(round(lot.qty - consumed))
        if risk > 0:
            near.append((lot.bid, risk))
    return near


def _spread_excess(lots: list[_Lot], share: dict[int, int], excess: int) -> None:
    """Add the excess units to `share`, lot by lot in FEFO order, up to each lot's quantity."""
    for lot in lots:  # spread the excess over lots in FEFO order
        if excess <= 0:
            break
        room = lot.qty - share.get(lot.bid, 0)
        take = min(excess, room)
        if take > 0:
            share[lot.bid] = share.get(lot.bid, 0) + take
            excess -= take


def _receivers_for(
    c: _Cycle, mid: int, stats: dict[int, tuple[float, float, int, str]], donors: dict[int, rd.DonorInfo]
) -> list[rd.ReceiverInfo]:
    """Facilities that are not donors and need the medicine within the horizon, in facility id order."""
    receivers: list[rd.ReceiverInfo] = []
    for fid, (mu, sig, oh, level) in sorted(stats.items()):
        if fid in donors or mu <= 0:
            continue
        p90_h = mu * c.horizon + rd.Z90 * sig * math.sqrt(c.horizon)
        need = rd.receiver_need(p90_h, rd.safety_stock(c.p, sig, c.lead), oh, c.w.incoming((fid, mid), c.t + c.horizon))
        if need > 0:
            f = c.base.facs[fid]
            receivers.append(rd.ReceiverInfo(fid, need, mu, bool(f.has_cold_chain), bool(f.fridge_online), level))
    return receivers


def _move_allocations(
    c: _Cycle,
    mid: int,
    res: rd.SolveResult,
    med_routes: dict[tuple[int, int], rd.RouteInfo],
    trips: set[tuple[int, int]],
) -> dict[tuple[int, int], int]:
    """Take the allocated units out of the donor lots, schedule their arrival and record the trips. Returns the
    units moved per (donor, receiver)."""
    moved: dict[tuple[int, int], int] = defaultdict(int)
    for a in res.allocations:
        src = next((x for x in c.w.lots.get((a.donor_id, mid), []) if x.bid == a.batch_id), None)
        if src is None:
            continue
        q = min(int(a.qty), src.qty)
        if q <= 0:
            continue
        src.qty -= q
        route = med_routes[(a.donor_id, a.receiver_id)]
        c.w.schedule(c.t + route.transit_days, _Arrival(a.receiver_id, mid, q, src.exp))
        moved[(a.donor_id, a.receiver_id)] += q
        trips.add((a.donor_id, a.receiver_id))
    return moved


def _medrelay(base: _Base, w: _World, t: int) -> None:
    if t % CYCLE_DAYS != 0:
        return
    p = base.params
    lead = float(p.facility_lead_time_days)
    # receivers' need: the gap until a warehouse order placed today can arrive (transfers bridge it,
    # procurement covers the rest); near-expiry / excess donor stock is offered first by the optimiser
    # (measured on the seed, 90 days: H = 7 -> 12 stockout days, 84 trips; the live engine's H = 14 ->
    # 28 stockout days, 219 trips, because the larger need pulls stock donors would soon use themselves)
    # the transfer horizon follows the lead-time parameter (= TRANSFER_HORIZON_DAYS at the default 7 days; a
    # fixed 7 made the lead-time sensitivity inconsistent: at 3.5 days 61.2 vs 41.0 stockout days, R = 5)
    horizon = _lead_days(p)
    cyc = _Cycle(base, w, t, p, lead, horizon)
    cover = lead + float(p.review_period_days)
    solve_params = replace(p, opt_time_limit_s=min(float(p.opt_time_limit_s), SOLVER_TIME_LIMIT_S))
    mean, sd = _forecast(base, t)
    by_med: dict[int, list[int]] = defaultdict(list)
    for i, (_fid, mid) in enumerate(base.keys):
        by_med[mid].append(i)
    trips: set[tuple[int, int]] = set()
    for mid in sorted(by_med):
        mi = base.med_infos.get(mid)
        if mi is None:
            continue
        donor_batches: list[rd.DonorBatch] = []
        donors: dict[int, rd.DonorInfo] = {}
        stats: dict[int, tuple[float, float, int, str]] = {}
        for i in by_med[mid]:
            fid = base.keys[i][0]
            mu, sig = float(mean[i]), float(sd[i])
            key = (fid, mid)
            oh = w.on_hand(key, t + 1)
            inc_l = w.incoming(key, t + math.ceil(lead))
            level = _risk_level((oh + inc_l) / mu, lead) if mu > 0 else "LOW"
            ss = rd.safety_stock(p, sig, lead)
            stats[fid] = (mu, sig, oh, level)
            if oh <= 0 or level in rd.NON_DONOR_LEVELS or mu <= 0:
                continue
            lots = [lot for lot in w.lots.get(key, []) if lot.exp > t + 1]
            near = _near_expiry(lots, mu, t)
            p90_cover = mu * cover + rd.Z90 * sig * math.sqrt(cover)
            shares, excess = shareable_split(oh, near, p90_cover, ss, 0)
            share = dict(shares)
            at_risk = dict(near)
            _spread_excess(lots, share, excess)
            dbs = [
                rd.DonorBatch(
                    lot.bid,
                    fid,
                    share[lot.bid],
                    lot.exp - (t + 1),
                    units_at_risk=min(at_risk.get(lot.bid, 0), share[lot.bid]),
                    reason="NEAR_EXPIRY" if at_risk.get(lot.bid) else "EXCESS",
                )
                for lot in lots
                if share.get(lot.bid, 0) > 0
            ]
            donor = rd.DonorInfo(fid, oh, ss, 0)
            if dbs and donor.capacity > 0:
                donors[fid] = donor
                donor_batches.extend(dbs)
        if not donors:
            continue
        receivers = _receivers_for(cyc, mid, stats, donors)
        if not receivers:
            continue
        med_routes = {
            (d, r.facility_id): base.routes[(d, r.facility_id)]
            for d in donors
            for r in receivers
            if (d, r.facility_id) in base.routes
        }
        seed = int(rng_for("impact-optimise", base.seed, t, mid).integers(0, 2**31 - 2))
        res = rd.solve_medicine(
            mi, donor_batches, donors.values(), receivers, med_routes, solve_params, method=SOLVER_METHOD, seed=seed
        )
        w.kpi[f"solver_{res.solver}"] += 1
        moved = _move_allocations(cyc, mid, res, med_routes, trips)
        for key in {(d, mid) for d in donors}:
            w.lots[key] = [x for x in w.lots.get(key, []) if x.qty > 0]
        w.kpi["transfers"] += len(moved)
        w.kpi["units_transferred"] += sum(moved.values())
    for trip in trips:  # one vehicle trip per donor -> receiver pair per cycle (medicines consolidated)
        w.kpi["transport_cost_inr"] += float(base.routes[trip].cost_per_trip_inr)
        w.kpi["trips"] += 1
    # procurement after redistribution: transfers in transit already count as incoming
    for i, key in enumerate(base.keys):
        if mean[i] > 0:
            _maxmin_order(base, w, t, key, float(mean[i]), float(sd[i]))


def _medrelay_no_transfers(base: _Base, w: _World, t: int) -> None:
    """Ablation: MedRelay's weekly forecast + max-min procurement WITHOUT the redistribution step (attribution
    of MedRelay's gain over static max-min to forecasting vs transfers; not shown as a policy)."""
    if t % CYCLE_DAYS != 0:
        return
    mean, sd = _forecast(base, t)
    for i, key in enumerate(base.keys):
        if mean[i] > 0:
            _maxmin_order(base, w, t, key, float(mean[i]), float(sd[i]))


ABLATION_KEY = "MEDRELAY_NO_TRANSFERS"
_POLICY_FN = {
    "REACTIVE": _reactive,
    "STATIC_MAXMIN": _static_maxmin,
    "MEDRELAY": _medrelay,
    ABLATION_KEY: _medrelay_no_transfers,
}
ATTRIBUTION_KPIS = ("stockout_days", "unmet_units", "units_expired", "value_wasted_inr")


def _attribution(values: dict[str, dict[str, list[float]]], abl: dict[str, list[float]]) -> dict[str, Any]:
    """Split MedRelay's paired gain over static max-min into forecasting (static -> MedRelay without transfers)
    and transfers (MedRelay without transfers -> MedRelay), on the same replications."""
    out: dict[str, Any] = {
        "method": "ablation on the same demand replications: STATIC_MAXMIN -> +forecasting (MedRelay's weekly "
        "forecast + max-min, no transfers) -> +transfers (full MedRelay); effects are paired "
        "differences (negative = fewer / less); shares are of the total mean change",
        "ablation_policy": {
            "key": ABLATION_KEY,
            "name": "MedRelay without transfers (forecast + max-min only)",
            "uncertainty": {k: summarize(abl[k]) for k in KPI_KEYS},
        },
    }
    for k in ATTRIBUTION_KPIS:
        st, nt, mr = values["STATIC_MAXMIN"][k], abl[k], values["MEDRELAY"][k]
        total = paired_diff(mr, st, KPI_BETTER[k])
        fc = paired_diff(nt, st, KPI_BETTER[k])
        tr = paired_diff(mr, nt, KPI_BETTER[k])
        tot = float(np.mean(mr) - np.mean(st))
        out[k] = {
            "total": total,
            "forecasting": fc,
            "transfers": tr,
            "share_forecasting": _r4((float(np.mean(nt)) - float(np.mean(st))) / tot) if tot else None,
            "share_transfers": _r4((float(np.mean(mr)) - float(np.mean(nt))) / tot) if tot else None,
        }
    return out


def _run_policy(base: _Base, key: str, *, with_series: bool = True) -> dict[str, Any]:
    w = _new_world(base)
    fn = _POLICY_FN[key]
    for t in range(base.days):
        _receive(base, w, t)
        _write_off(base, w, t)
        stockouts = _issue_demand(base, w, t)
        fn(base, w, t)
        _warehouse_review(base, w, t)
        if with_series:
            w.series.append(
                {
                    "date": (base.start + timedelta(days=t)).isoformat(),
                    "stockout_series_count": int(stockouts),
                    "stock_value_inr": round(_stock_value(base, w, t), 2),
                }
            )
    k = w.kpi
    dem = float(k["demand_units"])
    return {
        "stockout_days": int(k["stockout_days"]),
        "unmet_units": int(k["unmet_units"]),
        "units_expired": int(k["units_expired"]),
        "value_wasted_inr": round(float(k["value_wasted_inr"]), 2),
        "transfers": int(k["transfers"]),
        "transport_cost_inr": round(float(k["transport_cost_inr"]), 2),
        "service_level": round(1.0 - float(k["unmet_units"]) / dem, 4) if dem > 0 else 1.0,
        "_extra": {
            "demand_units": int(dem),
            "units_transferred": int(k["units_transferred"]),
            "trips": int(k["trips"]),
            "solvers": {s[len("solver_") :]: int(v) for s, v in sorted(k.items()) if s.startswith("solver_")},
        },
        "_series": w.series,
    }


# ---------------------------------------------------------------- replications (thread pool)

Job = tuple[_Base, str, bool]  # (state + demand of one replication / variant, policy key, with_series)


def _workers(n_jobs: int) -> int:
    return max(1, min(MAX_WORKERS, os.cpu_count() or 1, n_jobs))


def _run_jobs(jobs: list[Job]) -> list[dict[str, Any]]:
    """Run independent policy replays; results in job order. Heavy MedRelay jobs are submitted first.

    Every job owns its world and its RNG streams (keyed by seed, date, replication) and CP-SAT runs with one
    worker and a fixed seed, so results do not depend on the thread count or the completion order.
    """
    if not jobs:
        return []
    order = sorted(range(len(jobs)), key=lambda i: (jobs[i][1] != "MEDRELAY", i))
    out: list[dict[str, Any] | None] = [None] * len(jobs)
    n = _workers(len(jobs))
    if n == 1:
        for i in order:
            b, key, ser = jobs[i]
            out[i] = _run_policy(b, key, with_series=ser)
    else:
        with ThreadPoolExecutor(max_workers=n, thread_name_prefix="impact") as ex:
            futs = {i: ex.submit(_run_policy, jobs[i][0], jobs[i][1], with_series=jobs[i][2]) for i in order}
            for i, f in futs.items():
                out[i] = f.result()
    return [r for r in out if r is not None]


# ---------------------------------------------------------------- statistics


def _q(a: np.ndarray, pct: float) -> float:
    return float(np.percentile(a, pct)) if a.size else 0.0


def _r4(x: float | None) -> float | None:
    return None if x is None or not math.isfinite(float(x)) else round(float(x), 4)


def summarize(values: list[float] | np.ndarray) -> dict[str, float | None]:
    """Replication distribution of one KPI: mean, sample sd, 5/50/95th percentiles (linear), min, max, and the
    95% Student-t interval of the MEAN (precision of the estimate; p05/p95 describe the spread of outcomes)."""
    a = np.asarray(values, dtype=float)
    n = int(a.size)
    lo = hi = None
    if n > 1:
        half = float(stats.t.ppf(0.975, n - 1)) * float(a.std(ddof=1)) / math.sqrt(n)
        lo, hi = _r4(a.mean() - half), _r4(a.mean() + half)
    return {
        "mean": _r4(a.mean()),
        "std": _r4(a.std(ddof=1)) if n > 1 else 0.0,
        "p05": _r4(_q(a, 5)),
        "p50": _r4(_q(a, 50)),
        "p95": _r4(_q(a, 95)),
        "min": _r4(a.min()),
        "max": _r4(a.max()),
        "mean_ci95_low": lo,
        "mean_ci95_high": hi,
    }


def paired_diff(treat: list[float] | np.ndarray, ref: list[float] | np.ndarray, better: int) -> dict[str, Any]:
    """Paired (same demand) difference treat - ref over replications.

    diff_mean with a 95% Student-t interval, 5/95th percentiles of the per-replication differences,
    win / tie / loss shares (a win = treat is better in that replication, by the KPI's direction) and the
    exact two-sided sign test p-value on the non-tied replications (no distributional assumption).
    crn_variance_reduction = 1 - Var(treat - ref) / (Var(treat) + Var(ref)): the share of the variance of the
    difference removed by pairing on common random numbers (0 = no gain over independent runs).
    """
    a, b = np.asarray(treat, dtype=float), np.asarray(ref, dtype=float)
    d = a - b
    n = int(d.size)
    out: dict[str, Any] = {
        "diff_mean": _r4(d.mean()) if n else None,
        "diff_std": _r4(d.std(ddof=1)) if n > 1 else 0.0,
        "ci95_low": None,
        "ci95_high": None,
        "p05": _r4(_q(d, 5)),
        "p95": _r4(_q(d, 95)),
        "win_share": None,
        "tie_share": None,
        "loss_share": None,
        "sign_test_p": None,
        "crn_variance_reduction": None,
    }
    if n > 1:
        half = float(stats.t.ppf(0.975, n - 1)) * float(d.std(ddof=1)) / math.sqrt(n)
        out["ci95_low"], out["ci95_high"] = _r4(d.mean() - half), _r4(d.mean() + half)
        indep = float(a.var(ddof=1) + b.var(ddof=1))
        if indep > 0:
            out["crn_variance_reduction"] = _r4(1.0 - float(d.var(ddof=1)) / indep)
    if better and n:
        signed = d * better  # > 0 means treat is better
        wins, ties = int((signed > 0).sum()), int((signed == 0).sum())
        losses = n - wins - ties
        out.update(win_share=_r4(wins / n), tie_share=_r4(ties / n), loss_share=_r4(losses / n))
        if wins + losses:
            out["sign_test_p"] = float(f"{stats.binomtest(wins, wins + losses, 0.5).pvalue:.4g}")
    return out


def _ratio_ci(num: np.ndarray, den: np.ndarray, rng: np.random.Generator) -> tuple[float | None, float | None]:
    """95% percentile-bootstrap interval of mean(num) / mean(den), resampling replications (pairs kept)."""
    n = num.size
    if n < 2:
        return None, None
    idx = rng.integers(0, n, size=(BOOTSTRAP_RESAMPLES, n))
    dm = den[idx].mean(axis=1)
    ok = dm > 0
    if ok.sum() < BOOTSTRAP_RESAMPLES * 0.5:  # the denominator is not reliably positive: no interval
        return None, None
    ratio = num[idx].mean(axis=1)[ok] / dm[ok]
    return _r4(float(np.percentile(ratio, 2.5))), _r4(float(np.percentile(ratio, 97.5)))


def cost_effectiveness(
    mr: dict[str, list[float]], ref: dict[str, list[float]], rng: np.random.Generator
) -> dict[str, Any]:
    """MedRelay vs one baseline: incremental transport INR per stockout day / unit avoided (ratio of means,
    i.e. an incremental cost-effectiveness ratio) with bootstrap CIs, and the expiry waste INR avoided."""
    so = np.asarray(ref["stockout_days"], float) - np.asarray(mr["stockout_days"], float)
    un = np.asarray(ref["unmet_units"], float) - np.asarray(mr["unmet_units"], float)
    cost = np.asarray(mr["transport_cost_inr"], float) - np.asarray(ref["transport_cost_inr"], float)
    waste = np.asarray(ref["value_wasted_inr"], float) - np.asarray(mr["value_wasted_inr"], float)
    net = cost - waste

    def ratio(num: np.ndarray, den: np.ndarray) -> dict[str, Any]:
        point = float(num.mean() / den.mean()) if den.size and den.mean() > 0 else None
        lo, hi = _ratio_ci(num, den, rng) if point is not None else (None, None)
        return {"estimate": _r4(point), "ci95_low": lo, "ci95_high": hi}

    return {
        "stockout_days_avoided": summarize(so),
        "unmet_units_avoided": summarize(un),
        "incremental_transport_inr": summarize(cost),
        "waste_inr_avoided": summarize(waste),
        "net_cost_inr": summarize(net),
        "inr_per_stockout_day_avoided": ratio(cost, so),
        "net_inr_per_stockout_day_avoided": ratio(net, so),
        "inr_per_unmet_unit_avoided": ratio(cost, un),
        "method": "ratio of replication means (ICER); 95% percentile bootstrap over replications "
        f"({BOOTSTRAP_RESAMPLES} resamples, pairs kept); net cost = transport - waste avoided",
    }


# ---------------------------------------------------------------- sensitivity (one at a time, tornado)


@dataclass(frozen=True)
class _Variant:
    parameter: str
    label: str
    unit: str
    baseline: float
    values: tuple[tuple[str, float], ...]  # (side, value)
    apply: Callable[[_Base, int, float], _Base]


def _variants(base: _Base) -> list[_Variant]:
    p = base.params
    lt = float(p.facility_lead_time_days)
    sl = float(p.service_level)
    km = float(p.max_transfer_km)

    def lead(b: _Base, _rep: int, v: float) -> _Base:
        return replace(b, params=replace(b.params, facility_lead_time_days=v))

    def dem(b: _Base, rep: int, v: float) -> _Base:
        return _with_demand(b, _scaled_demand(b, b.demand, rep, v))

    def svc(b: _Base, _rep: int, v: float) -> _Base:
        return replace(b, params=replace(b.params, service_level=v, z=float(stats.norm.ppf(v))))

    def dist(b: _Base, _rep: int, v: float) -> _Base:
        return replace(b, params=replace(b.params, max_transfer_km=v))

    return [
        _Variant(
            "facility_lead_time_days",
            "Facility lead time",
            "days",
            lt,
            (("low", round(lt * 0.5, 4)), ("high", round(lt * 1.5, 4))),
            lead,
        ),
        _Variant(
            "demand_multiplier",
            "Demand level (unforeseen shift vs history)",
            "x",
            1.0,
            (("low", 0.8), ("high", 1.2)),
            dem,
        ),
        _Variant(
            "service_level", "Target service level (safety-stock z)", "", sl, (("low", 0.90), ("high", 0.99)), svc
        ),
        _Variant("max_transfer_km", "Max transfer distance", "km", km, (("low", 30.0), ("high", 90.0)), dist),
    ]


SENS_POLICIES = ("REACTIVE", "MEDRELAY")


def _sensitivity(reps: list[_Base], base_vals: dict[str, dict[str, list[float]]], n_rep: int) -> dict[str, Any]:
    """One-at-a-time sensitivity on replications 0..n_rep-1 (common random numbers with the main run).

    Output per parameter and side: mean MedRelay stockout days, mean Reactive stockout days, the gap
    (Reactive - MedRelay = stockout days avoided) and their paired changes vs the baseline parameters.
    Ranked by the swing |high - low| of MedRelay stockout days (tornado order).
    """
    variants = _variants(reps[0])
    jobs: list[Job] = []
    index: list[tuple[int, str, int, str]] = []  # (variant idx, side, rep, policy)
    for vi, v in enumerate(variants):
        for side, value in v.values:
            for r in range(n_rep):
                vb = v.apply(reps[r], r, value)
                for pol in SENS_POLICIES:
                    jobs.append((vb, pol, False))
                    index.append((vi, side, r, pol))
    results = _run_jobs(jobs)
    got: dict[tuple[int, str, str], list[float]] = defaultdict(lambda: [0.0] * n_rep)
    svc: dict[tuple[int, str], list[float]] = defaultdict(lambda: [0.0] * n_rep)
    cost: dict[tuple[int, str], list[float]] = defaultdict(lambda: [0.0] * n_rep)
    for (vi, side, r, pol), res in zip(index, results, strict=True):
        got[(vi, side, pol)][r] = float(res["stockout_days"])
        if pol == "MEDRELAY":
            svc[(vi, side)][r] = float(res["service_level"])
            cost[(vi, side)][r] = float(res["transport_cost_inr"])
    mr0 = np.asarray(base_vals["MEDRELAY"]["stockout_days"][:n_rep], float)
    re0 = np.asarray(base_vals["REACTIVE"]["stockout_days"][:n_rep], float)
    gap0 = re0 - mr0
    rows = []
    for vi, v in enumerate(variants):
        sides: dict[str, Any] = {}
        for side, value in v.values:
            mr = np.asarray(got[(vi, side, "MEDRELAY")], float)
            re_ = np.asarray(got[(vi, side, "REACTIVE")], float)
            gap = re_ - mr
            sides[side] = {
                "value": value,
                "medrelay_stockout_days": _r4(mr.mean()),
                "reactive_stockout_days": _r4(re_.mean()),
                "gap_stockout_days": _r4(gap.mean()),
                "delta_medrelay_stockout_days": _r4((mr - mr0).mean()),
                "delta_gap_stockout_days": _r4((gap - gap0).mean()),
                "medrelay_service_level": _r4(float(np.mean(svc[(vi, side)]))),
                "medrelay_transport_cost_inr": _r4(float(np.mean(cost[(vi, side)]))),
            }
        lo, hi = sides["low"], sides["high"]
        rows.append(
            {
                "parameter": v.parameter,
                "label": v.label,
                "unit": v.unit,
                "baseline_value": v.baseline,
                "low": lo,
                "high": hi,
                "swing_medrelay_stockout_days": _r4(abs(hi["medrelay_stockout_days"] - lo["medrelay_stockout_days"])),
                "swing_gap_stockout_days": _r4(abs(hi["gap_stockout_days"] - lo["gap_stockout_days"])),
            }
        )
    rows.sort(key=lambda x: (-x["swing_medrelay_stockout_days"], x["parameter"]))
    return {
        "replications": n_rep,
        "method": "one parameter at a time; every variant replays replications 0.."
        f"{n_rep - 1} with the same demand paths as the baseline (common random numbers), "
        "so deltas are paired; ranked by the swing in MedRelay stockout days",
        "baseline": {
            "medrelay_stockout_days": _r4(mr0.mean()),
            "reactive_stockout_days": _r4(re0.mean()),
            "gap_stockout_days": _r4(gap0.mean()),
        },
        "rows": rows,
        "ranking_medrelay": [x["parameter"] for x in rows],
        "ranking_gap": [
            x["parameter"] for x in sorted(rows, key=lambda x: (-x["swing_gap_stockout_days"], x["parameter"]))
        ],
    }


# ---------------------------------------------------------------- public API


def simulate(
    session: Session,
    days: int = DEFAULT_DAYS,
    *,
    with_series: bool = True,
    replications: int = 1,
    sensitivity: bool = False,
    timing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the three policies over `days` simulated days from the current state. Pure read of the DB.

    Replication 0 is the original single replay (top-level policies / kpis / series unchanged); with
    replications > 1 the result adds the replication distribution, paired differences and
    cost-effectiveness; sensitivity=True adds the one-at-a-time tornado (slower). Wall times go into the
    optional `timing` dict (kept out of the result so the result itself is deterministic).
    """
    days = int(days)
    if not MIN_DAYS <= days <= MAX_DAYS:
        raise ValueError(f"days must be between {MIN_DAYS} and {MAX_DAYS}")
    n_rep = int(replications)
    if not MIN_REPLICATIONS <= n_rep <= MAX_REPLICATIONS:
        raise ValueError(f"replications must be between {MIN_REPLICATIONS} and {MAX_REPLICATIONS}")
    t0 = time.perf_counter()
    base = _load_base(session, days)
    reps = [base] + [_with_demand(base, _demand_paths(base, r)) for r in range(1, n_rep)]
    keys = [k for k, _ in POLICIES]
    run_keys = [*keys, ABLATION_KEY]
    jobs: list[Job] = [
        (reps[r], k, with_series and r == 0 and k != ABLATION_KEY) for r in range(n_rep) for k in run_keys
    ]
    results = _run_jobs(jobs)
    by_rep = [results[r * len(run_keys) : (r + 1) * len(run_keys)] for r in range(n_rep)]
    t_main = time.perf_counter() - t0

    policies = []
    for (key, name), r in zip(POLICIES, by_rep[0][: len(keys)], strict=True):
        r = dict(r)
        extra, series = r.pop("_extra"), r.pop("_series")
        item: dict[str, Any] = {"key": key, "name": name, "kpis": r, "details": extra}
        if with_series:
            item["series"] = series
        policies.append(item)

    values: dict[str, dict[str, list[float]]] = {
        key: {k: [by_rep[r][pi][k] for r in range(n_rep)] for k in KPI_KEYS} for pi, key in enumerate(keys)
    }
    uncertainty = {key: {k: summarize(values[key][k]) for k in KPI_KEYS} for key in keys}
    paired = {
        f"MEDRELAY_vs_{ref}": {k: paired_diff(values["MEDRELAY"][k], values[ref][k], KPI_BETTER[k]) for k in KPI_KEYS}
        for ref in ("REACTIVE", "STATIC_MAXMIN")
    }
    rng = rng_for("impact-bootstrap", base.seed, days, n_rep)
    ce = {
        f"MEDRELAY_vs_{ref}": cost_effectiveness(values["MEDRELAY"], values[ref], rng)
        for ref in ("REACTIVE", "STATIC_MAXMIN")
    }
    abl = {k: [by_rep[r][len(keys)][k] for r in range(n_rep)] for k in KPI_KEYS}
    out: dict[str, Any] = {
        "days": days,
        "seed": base.seed,
        "label": LABEL,
        "start_date": base.start.isoformat(),
        "end_date": (base.start + timedelta(days=days - 1)).isoformat(),
        "notes": list(NOTES),
        "policies": policies,
        "replications": {
            "count": n_rep,
            "method": "replication 0 = the single replay above; replication r >= 1 draws new demand paths from "
            "the same demand model with rng_for('impact', seed, date, 'rep', r); the three policies "
            "share each replication's demand (common random numbers -> paired comparisons)",
            "values": values,
        },
        "uncertainty": uncertainty,
        "paired": paired,
        "cost_effectiveness": ce,
        "attribution": _attribution(values, abl),
    }
    if timing is not None:
        timing.update(main_s=round(t_main, 3), workers=_workers(len(jobs)))
    if sensitivity:
        t1 = time.perf_counter()
        out["sensitivity"] = _sensitivity(reps, values, min(SENSITIVITY_REPLICATIONS, n_rep))
        if timing is not None:
            timing["sensitivity_s"] = round(time.perf_counter() - t1, 3)
    return out


# ---------------------------------------------------------------- in-process cache

_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
_CACHE_MAX = 16
_LOCK = threading.Lock()


def state_fingerprint(session: Session) -> tuple[Any, ...]:
    """Cheap fingerprint of every input the replay reads (cache key part).

    Besides the stock and shipments it covers the inputs an admin can change WITHOUT a new engine run:
    the engine params (PUT /settings: lead time, service level, max transfer km, ...), the medicines' VED
    class / unit cost / pack size (PATCH /medicines) and the facilities' cold-chain state. Without them a
    cached replay computed under the old settings was served after a settings change.
    """
    st = get_sim_state(session)
    b = session.execute(
        select(func.count(), func.coalesce(func.sum(Batch.qty_on_hand), 0), func.coalesce(func.max(Batch.id), 0)).where(
            Batch.qty_on_hand > 0
        )
    ).one()
    s = session.execute(
        select(
            func.count(),
            func.coalesce(func.sum(IncomingShipment.qty), 0),
            func.coalesce(func.max(IncomingShipment.id), 0),
        ).where(IncomingShipment.status == "PENDING")
    ).one()
    params = tuple(sorted(params_dict(load_params(session)).items()))
    meds = tuple(
        tuple(r)
        for r in session.execute(
            select(Medicine.id, Medicine.ved_class, Medicine.unit_cost_inr, Medicine.pack_size).order_by(Medicine.id)
        )
    )
    facs = tuple(
        tuple(r)
        for r in session.execute(
            select(Facility.id, Facility.has_cold_chain, Facility.fridge_online).order_by(Facility.id)
        )
    )
    return (
        st.latest_run_id,
        st.current_sim_date.isoformat(),
        int(st.seed),
        tuple(int(x) for x in b),
        tuple(int(x) for x in s),
        params,
        meds,
        facs,
    )


def cached_simulate(
    session: Session, days: int = DEFAULT_DAYS, replications: int = 1, sensitivity: bool = False
) -> dict[str, Any]:
    """simulate() cached in-process by (latest run id, state fingerprint, days, replications, sensitivity)."""
    bind = session.get_bind()
    key = (
        *state_fingerprint(session),
        int(days),
        int(replications),
        bool(sensitivity),
        str(getattr(bind, "url", id(bind))),
    )
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is None:
            timing: dict[str, Any] = {}
            hit = simulate(session, days, replications=replications, sensitivity=sensitivity, timing=timing)
            hit["runtime"] = timing  # wall time of the computation that filled the cache
            if len(_CACHE) >= _CACHE_MAX:
                _CACHE.pop(next(iter(_CACHE)))
            _CACHE[key] = hit
    return copy.deepcopy(hit)


def clear_cache() -> None:
    """Drop every cached replay (thread-safe)."""
    with _LOCK:
        _CACHE.clear()


__all__ = [
    "DEFAULT_REPLICATIONS",
    "KPI_KEYS",
    "LABEL",
    "POLICIES",
    "cached_simulate",
    "clear_cache",
    "cost_effectiveness",
    "paired_diff",
    "simulate",
    "state_fingerprint",
    "summarize",
]
