"""Impact simulator (plan 6.9, SHOULD): replay N simulated days under three policies.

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

Every number is SIMULATED: the response is labelled "Simulated outcome on simulated data".
"""

from __future__ import annotations

import copy
import math
import threading
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Batch, ConsumptionDaily, Facility, IncomingShipment, LeadTime, Medicine
from app.engines import redistribute as rd
from app.engines.common import get_sim_state, rng_for
from app.engines.params import EngineParams, load_params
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
TRANSFER_HORIZON_DAYS = 7  # = facility lead time: transfers bridge the gap until a warehouse order arrives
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

    # demand paths: generated once, identical for every policy
    dates = demand.date_range(start, days)
    dem = np.zeros((n_s, days), dtype=np.int64)
    for t, d in enumerate(dates):
        if n_s:
            dem[:, t] = demand.sample_day(rng_for("impact", st.seed, d.isoformat()), profiles, d)

    # history: last 28 days (MedRelay forecast window) and the full-year mean / sd (static max-min)
    recent_hist = np.zeros((n_s, RECENT_DAYS), dtype=float)
    since = start - timedelta(days=RECENT_DAYS)
    for fid, mid, d, q in session.execute(
            select(ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id, ConsumptionDaily.date,
                   ConsumptionDaily.demand).where(ConsumptionDaily.date >= since, ConsumptionDaily.date < start)):
        i = idx.get((int(fid), int(mid)))
        if i is not None:
            recent_hist[i, (d - since).days] = float(q or 0)
    hist_mean = np.zeros(n_s, dtype=float)
    hist_sd = np.zeros(n_s, dtype=float)
    year_ago = start - timedelta(days=history.HISTORY_DAYS)
    for fid, mid, n, s1, s2 in session.execute(
            select(ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id, func.count(),
                   func.sum(ConsumptionDaily.demand), func.sum(ConsumptionDaily.demand * ConsumptionDaily.demand))
            .where(ConsumptionDaily.date >= year_ago, ConsumptionDaily.date < start)
            .group_by(ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id)):
        i = idx.get((int(fid), int(mid)))
        if i is None or not n:
            continue
        mean = float(s1 or 0) / int(n)
        var = max(0.0, float(s2 or 0) / int(n) - mean * mean)
        hist_mean[i], hist_sd[i] = mean, math.sqrt(var)
    recent = np.concatenate([recent_hist, dem.astype(float)], axis=1)

    lots: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
    max_bid = 0
    for b in session.scalars(select(Batch).where(Batch.qty_on_hand > 0, Batch.expiry_date > start)
                             .order_by(Batch.expiry_date, Batch.id)):
        lots[(b.facility_id, b.medicine_id)].append((int(b.id), (b.expiry_date - start).days, int(b.qty_on_hand)))
        max_bid = max(max_bid, int(b.id))

    ships: list[tuple[int, int, int, int, int | None]] = []
    for s in session.scalars(select(IncomingShipment).where(IncomingShipment.status == "PENDING")
                             .order_by(IncomingShipment.id)):
        t = max(0, (s.expected_date - start).days)
        if s.source == "REPLENISHMENT" and wh is not None and s.facility_id != wh.id:
            exp = None  # taken FEFO from the warehouse on arrival (like the time machine)
        else:
            exp = (s.expiry_date - start).days if s.expiry_date is not None else t + SUPPLIER_EXPIRY_DAYS
        ships.append((t, int(s.facility_id), int(s.medicine_id), int(s.qty), exp))

    wh_lead: dict[int, int] = {}
    for lt in session.scalars(select(LeadTime).order_by(LeadTime.id)):
        wh_lead.setdefault(int(lt.medicine_id),
                           max(1, int(round(float(lt.mean_lead_days) + float(lt.delay_days or 0.0)))))

    routes = rd.load_routes(session)
    for fa in network:
        for fb in network:
            if fa != fb and (fa, fb) not in routes:
                routes[(fa, fb)] = rd.estimated_route(facs[fa], facs[fb], params)

    seasons = tuple(None if p.s0_rate is not None or p.season == "flat" else p.season for p in profiles)
    return _Base(
        start=start, days=days, seed=int(st.seed), params=params, wh_id=wh.id if wh is not None else None,
        network=network, facs=facs, meds=meds, med_infos={mid: rd.med_info(m, params) for mid, m in meds.items()},
        keys=keys, seasons=seasons, demand=dem, recent=recent, hist_mean=hist_mean, hist_sd=hist_sd,
        lots=dict(lots), shipments=tuple(ships), wh_lead=wh_lead, routes=routes,
        anchor_offset=(start - history_anchor()).days, max_bid=max_bid,
    )


def _new_world(base: _Base) -> _World:
    w = _World(lots={k: [_Lot(bid, exp, q) for bid, exp, q in v] for k, v in base.lots.items()},
               arrivals=defaultdict(list), pending=defaultdict(list), next_bid=base.max_bid)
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


def _order_from_warehouse(base: _Base, w: _World, t: int, key: tuple[int, int], qty: int) -> None:
    if qty > 0:
        lead = max(1, int(round(base.params.facility_lead_time_days)))
        w.schedule(t + lead, _Arrival(key[0], key[1], int(qty)))


def _warehouse_review(base: _Base, w: _World, t: int) -> None:
    """Common for every policy: the time machine's weekly supplier rule on the network's recent demand."""
    if base.wh_id is None or (base.anchor_offset + t) % history.WAREHOUSE_REVIEW_DAYS != 0:
        return
    window = base.recent[:, t + 1:t + 1 + RECENT_DAYS]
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
    pol = maxmin_policy(mean_daily=mean, sd_daily=sd, lead_days=lead, review_days=float(p.review_period_days),
                        z=float(p.z), on_hand=w.on_hand(key, t + 1), incoming=w.incoming(key, t + math.ceil(lead)),
                        committed_out=0, transfer_in=0, pack_size=int(base.meds[key[1]].pack_size or 1))
    _order_from_warehouse(base, w, t, key, pol.qty)


def _static_maxmin(base: _Base, w: _World, t: int) -> None:
    if t % CYCLE_DAYS != 0:
        return
    for i, key in enumerate(base.keys):
        if base.hist_mean[i] > 0:
            _maxmin_order(base, w, t, key, float(base.hist_mean[i]), float(base.hist_sd[i]))


def _forecast(base: _Base, t: int) -> tuple[np.ndarray, np.ndarray]:
    """Recent 28-day mean x seasonal ratio (next review cycle + lead time vs the last 28 days)."""
    window = base.recent[:, t + 1:t + 1 + RECENT_DAYS]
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


def _medrelay(base: _Base, w: _World, t: int) -> None:
    if t % CYCLE_DAYS != 0:
        return
    p = base.params
    lead = float(p.facility_lead_time_days)
    # receivers' need: the gap until a warehouse order placed today can arrive (transfers bridge it,
    # procurement covers the rest); near-expiry / excess donor stock is offered first by the optimiser
    # (measured on the seed, 90 days: H = 7 -> 12 stockout days, 84 trips; the live engine's H = 14 ->
    # 28 stockout days, 219 trips, because the larger need pulls stock donors would soon use themselves)
    horizon = TRANSFER_HORIZON_DAYS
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
            used = 0.0
            near: list[tuple[int, int]] = []
            for lot in lots:  # FEFO projection: units expected to expire unused
                dte = lot.exp - (t + 1)
                consumed = min(max(mu * dte - used, 0.0), float(lot.qty))
                used += consumed
                risk = int(round(lot.qty - consumed))
                if risk > 0:
                    near.append((lot.bid, risk))
            p90_cover = mu * cover + rd.Z90 * sig * math.sqrt(cover)
            shares, excess = shareable_split(oh, near, p90_cover, ss, 0)
            share = dict(shares)
            at_risk = dict(near)
            for lot in lots:  # spread the excess over lots in FEFO order
                if excess <= 0:
                    break
                room = lot.qty - share.get(lot.bid, 0)
                take = min(excess, room)
                if take > 0:
                    share[lot.bid] = share.get(lot.bid, 0) + take
                    excess -= take
            dbs = [rd.DonorBatch(lot.bid, fid, share[lot.bid], lot.exp - (t + 1),
                                 units_at_risk=min(at_risk.get(lot.bid, 0), share[lot.bid]),
                                 reason="NEAR_EXPIRY" if at_risk.get(lot.bid) else "EXCESS")
                   for lot in lots if share.get(lot.bid, 0) > 0]
            donor = rd.DonorInfo(fid, oh, ss, 0)
            if dbs and donor.capacity > 0:
                donors[fid] = donor
                donor_batches.extend(dbs)
        if not donors:
            continue
        receivers: list[rd.ReceiverInfo] = []
        for fid, (mu, sig, oh, level) in sorted(stats.items()):
            if fid in donors or mu <= 0:
                continue
            p90_h = mu * horizon + rd.Z90 * sig * math.sqrt(horizon)
            need = rd.receiver_need(p90_h, rd.safety_stock(p, sig, lead), oh, w.incoming((fid, mid), t + horizon))
            if need > 0:
                f = base.facs[fid]
                receivers.append(rd.ReceiverInfo(fid, need, mu, bool(f.has_cold_chain), bool(f.fridge_online), level))
        if not receivers:
            continue
        med_routes = {(d, r.facility_id): base.routes[(d, r.facility_id)] for d in donors for r in receivers
                      if (d, r.facility_id) in base.routes}
        seed = int(rng_for("impact-optimise", base.seed, t, mid).integers(0, 2**31 - 2))
        res = rd.solve_medicine(mi, donor_batches, donors.values(), receivers, med_routes, solve_params,
                                method=SOLVER_METHOD, seed=seed)
        w.kpi[f"solver_{res.solver}"] += 1
        moved: dict[tuple[int, int], int] = defaultdict(int)
        for a in res.allocations:
            src = next((x for x in w.lots.get((a.donor_id, mid), []) if x.bid == a.batch_id), None)
            if src is None:
                continue
            q = min(int(a.qty), src.qty)
            if q <= 0:
                continue
            src.qty -= q
            route = med_routes[(a.donor_id, a.receiver_id)]
            w.schedule(t + route.transit_days, _Arrival(a.receiver_id, mid, q, src.exp))
            moved[(a.donor_id, a.receiver_id)] += q
            trips.add((a.donor_id, a.receiver_id))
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


_POLICY_FN = {"REACTIVE": _reactive, "STATIC_MAXMIN": _static_maxmin, "MEDRELAY": _medrelay}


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
            w.series.append({"date": (base.start + timedelta(days=t)).isoformat(),
                             "stockout_series_count": int(stockouts),
                             "stock_value_inr": round(_stock_value(base, w, t), 2)})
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
        "_extra": {"demand_units": int(dem), "units_transferred": int(k["units_transferred"]),
                   "trips": int(k["trips"]),
                   "solvers": {s[len("solver_"):]: int(v) for s, v in sorted(k.items()) if s.startswith("solver_")}},
        "_series": w.series,
    }


# ---------------------------------------------------------------- public API


def simulate(session: Session, days: int = DEFAULT_DAYS, *, with_series: bool = True) -> dict[str, Any]:
    """Run the three policies over `days` simulated days from the current state. Pure read of the DB."""
    days = int(days)
    if not MIN_DAYS <= days <= MAX_DAYS:
        raise ValueError(f"days must be between {MIN_DAYS} and {MAX_DAYS}")
    base = _load_base(session, days)
    policies = []
    for key, name in POLICIES:
        r = _run_policy(base, key, with_series=with_series)
        extra, series = r.pop("_extra"), r.pop("_series")
        item: dict[str, Any] = {"key": key, "name": name, "kpis": r, "details": extra}
        if with_series:
            item["series"] = series
        policies.append(item)
    return {
        "days": days,
        "seed": base.seed,
        "label": LABEL,
        "start_date": base.start.isoformat(),
        "end_date": (base.start + timedelta(days=days - 1)).isoformat(),
        "notes": list(NOTES),
        "policies": policies,
    }


# ---------------------------------------------------------------- in-process cache

_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
_CACHE_MAX = 16
_LOCK = threading.Lock()


def state_fingerprint(session: Session) -> tuple[Any, ...]:
    """Cheap fingerprint of the state the replay starts from (cache key part)."""
    st = get_sim_state(session)
    b = session.execute(select(func.count(), func.coalesce(func.sum(Batch.qty_on_hand), 0),
                               func.coalesce(func.max(Batch.id), 0)).where(Batch.qty_on_hand > 0)).one()
    s = session.execute(select(func.count(), func.coalesce(func.sum(IncomingShipment.qty), 0),
                               func.coalesce(func.max(IncomingShipment.id), 0))
                        .where(IncomingShipment.status == "PENDING")).one()
    return (st.latest_run_id, st.current_sim_date.isoformat(), int(st.seed), tuple(int(x) for x in b),
            tuple(int(x) for x in s))


def cached_simulate(session: Session, days: int = DEFAULT_DAYS) -> dict[str, Any]:
    """simulate() cached in-process by (latest run id, state fingerprint, days)."""
    bind = session.get_bind()
    key = (*state_fingerprint(session), int(days), str(getattr(bind, "url", id(bind))))
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is None:
            hit = simulate(session, days)
            if len(_CACHE) >= _CACHE_MAX:
                _CACHE.pop(next(iter(_CACHE)))
            _CACHE[key] = hit
    return copy.deepcopy(hit)


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()


__all__ = ["LABEL", "POLICIES", "simulate", "cached_simulate", "clear_cache", "state_fingerprint"]
