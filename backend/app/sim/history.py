"""365-day simulated history built in memory, then bulk-inserted.

SIMULATED assumptions (documented in docs/DECISIONS.md):
- Demand: negative binomial per series (see app.sim.demand) for 365 days ending the day before
  sim today; Scenario 0 series (A/B/C x X/Y/Z) use a low-noise generator at the Scenario 0 rates.
- Outbreak ground truth: 4 clusters of 3 nearby PHCs, +150 % for 10 days, fever or diarrhoea group,
  plus one recent diarrhoea cluster 35-26 days before sim today (inside the spike evaluation window).
- Facilities are replenished monthly by the district warehouse (top up to ~45 days of cover based
  on the last 28 days of recorded demand), arriving params.facility_lead_time_days later; FEFO from
  the warehouse, skipping lots with < 30 days of shelf life.
- The warehouse reviews weekly: when its position is below (lead time + 30 days) of network demand
  it orders up to (lead time + 90 days) from the medicine's supplier (lead_times row); the delivery
  arrives after a normally distributed lead time; lots expire 12-30 months after receipt.
- Deliberate imbalances: two over-ordering facilities (5 medicines each at ~100 days of cover)
  and a few large near-expiry receipts (expiry 20-80 days after sim today).
Every movement goes through app.sim.stock.Book so per batch sum(ledger.qty) == qty_on_hand.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np

from app.db.models import Facility, LeadTime, Medicine, Supplier
from app.engines.params import EngineParams
from app.sim import catalogue, demand, network
from app.sim.stock import Book, MemBatch

HISTORY_DAYS = 365
TARGET_COVER_DAYS = 45.0
OVERSTOCK_COVER_DAYS = 100.0
REPLENISH_CYCLE_DAYS = 30
WAREHOUSE_REVIEW_DAYS = 7
WAREHOUSE_SAFETY_DAYS = 30.0
WAREHOUSE_MAX_DAYS = 90.0
MIN_SHELF_FOR_SUPPLY = 30  # warehouse does not send lots expiring within 30 days
RECENT_WINDOW = 28
N_OUTBREAKS = 4
RECENT_OUTBREAK_DAYS_AGO = 35
RECENT_OUTBREAK_CENTRE = "PHC-03"
OVERSTOCK_FACILITIES = ("CHC-02", "PHC-07")
N_NEAR_EXPIRY = 8


# ---------------------------------------------------------------- shared replenishment rules


def facility_order_offsets(facilities: list[Facility]) -> dict[int, int]:
    """Day-of-cycle on which each non-warehouse facility places its monthly order (staggered)."""
    out: dict[int, int] = {}
    others = sorted((f for f in facilities if f.type != "WAREHOUSE"), key=lambda f: f.code)
    for i, f in enumerate(others):
        out[f.id] = (3 + 2 * i) % REPLENISH_CYCLE_DAYS
    return out


def is_order_day(day_idx: int, offset: int) -> bool:
    """True on the facility's replenishment days (every REPLENISH_CYCLE_DAYS from its offset)."""
    return (day_idx - offset) % REPLENISH_CYCLE_DAYS == 0


def round_up_packs(qty: float, pack: int) -> int:
    """Quantity rounded up to whole packs (0 for a non-positive quantity)."""
    pack = max(1, int(pack))
    return int(math.ceil(max(0.0, qty) / pack) * pack)


def facility_order_qty(mean_daily: float, on_hand: int, pending: int, target_days: float, pack: int) -> int:
    """Monthly top-up of a facility to target_days of cover, in whole packs; 0 for a small gap."""
    need = target_days * mean_daily - on_hand - pending
    if need <= max(1.0, 0.1 * target_days * mean_daily):
        return 0
    return round_up_packs(need, pack)


def warehouse_order_qty(daily: float, position: int, lead_days: float, pack: int) -> int:
    """Warehouse supplier order: up to WAREHOUSE_MAX_DAYS of cover beyond the lead time, in packs,
    only when the position is below the safety level.
    """
    if position >= daily * (lead_days + WAREHOUSE_SAFETY_DAYS):
        return 0
    return round_up_packs(daily * (lead_days + WAREHOUSE_MAX_DAYS) - position, pack)


def sample_lead_days(rng: np.random.Generator, lt: LeadTime | None) -> int:
    """Simulated supplier lead time in days (mean + delay, normal noise, at least 3; 21 if unknown)."""
    if lt is None:
        return 21
    mean = float(lt.mean_lead_days) + float(lt.delay_days or 0.0)
    return int(max(3, round(rng.normal(mean, float(lt.sd_lead_days)))))


def lot_number(med_code: str, d: date, seq: int) -> str:
    """Simulated lot number: medicine code prefix, year-month of receipt and a sequence number."""
    return f"{med_code[:4]}-{d:%y%m}-{seq:04d}"


# ---------------------------------------------------------------- result container


@dataclass
class HistoryResult:
    """The in-memory 365-day history: batches, stock book, consumption, shipments, outbreaks, profiles."""

    batches: list[MemBatch]
    book: Book
    consumption: list[dict[str, Any]]
    shipments: list[dict[str, Any]]  # incoming_shipments rows (RECEIVED and PENDING)
    outbreaks: list[dict[str, Any]]
    profiles: list[demand.SeriesProfile]
    annual_value: dict[int, float]
    stats: dict[str, Any] = field(default_factory=dict)


def _outbreak_events(rng: np.random.Generator, facs: list[Facility], start: date) -> list[demand.Outbreak]:
    phcs = [f for f in facs if f.type == "PHC"]
    events: list[demand.Outbreak] = []
    starts = sorted(int(x) for x in rng.choice(np.arange(30, HISTORY_DAYS - 40, 7), size=N_OUTBREAKS, replace=False))
    for i, s in enumerate(starts):
        centre = phcs[int(rng.integers(0, len(phcs)))]
        cluster = [centre, *network.nearest(phcs, centre, 2)]
        group = "fever" if i % 2 == 0 else "diarrhoea"
        d0 = start + timedelta(days=s)
        events.append(
            demand.Outbreak(
                start=d0,
                end=d0 + timedelta(days=9),
                facility_ids=frozenset(f.id for f in cluster),
                group=group,
                multiplier=demand.OUTBREAK_MULTIPLIER,
            )
        )
    # one recent diarrhoea cluster inside the spike detector's evaluation window (ends 26 days before
    # today); diarrhoea medicines are not Scenario 0 medicines, so the A/B/C x X/Y/Z picture is unchanged
    # (the tight PHC-03 / PHC-02 / PHC-05 triangle, the only PHC triple within a 15 km radius)
    centre = next((f for f in phcs if f.code == RECENT_OUTBREAK_CENTRE), phcs[0])
    cluster = [centre, *network.nearest(phcs, centre, 2)]
    d0 = start + timedelta(days=HISTORY_DAYS - RECENT_OUTBREAK_DAYS_AGO)
    events.append(
        demand.Outbreak(
            start=d0,
            end=d0 + timedelta(days=9),
            facility_ids=frozenset(f.id for f in cluster),
            group="diarrhoea",
            multiplier=demand.OUTBREAK_MULTIPLIER,
        )
    )
    return events


# One function on purpose (complexity above the C901 cap). All random values come from one seeded stream, `rng`,
# in a fixed order: the set-up draws first, then the 365 days in turn. Some daily draws depend on the stock state:
# a warehouse lead time and lot expiry are drawn only on days when the warehouse orders. A split that moves a draw,
# or gives a step its own stream, shifts every later value. That changes the seeded batches, stock ledger,
# consumption and shipments, which app/tests/quality_gates/test_clock_golden_digest.py pins by sha256.
def generate(  # noqa: C901
    facs: dict[str, Facility],
    meds: dict[str, Medicine],
    sups: dict[str, Supplier],
    lead_times: dict[int, LeadTime],
    today: date,
    rng: np.random.Generator,
    params: EngineParams,
) -> HistoryResult:
    """Simulate 365 days ending today - 1. Pure in-memory; the caller bulk-inserts the result."""
    start = today - timedelta(days=HISTORY_DAYS)
    days = demand.date_range(start, HISTORY_DAYS)
    fac_list = sorted(facs.values(), key=lambda f: f.id)
    med_by_id = {m.id: m for m in meds.values()}
    fac_by_id = {f.id: f for f in fac_list}
    wh = next(f for f in fac_list if f.type == "WAREHOUSE")
    profiles = demand.build_profiles(fac_list, list(meds.values()))
    n_p = len(profiles)
    ts = datetime(today.year, today.month, today.day, 6, 0, 0)

    # ---- outbreaks and the demand matrix (profiles x days)
    outbreaks = _outbreak_events(rng, fac_list, start)
    mus = np.zeros((n_p, HISTORY_DAYS))
    for i, p in enumerate(profiles):
        mus[i] = demand.expected_means(p, days, outbreaks)
    ks = np.array([p.dispersion for p in profiles])[:, None] * np.ones((1, HISTORY_DAYS))
    dem = demand.sample_nb(rng, mus, ks)
    for i, p in enumerate(profiles):
        if p.s0_rate is not None:
            dem[i] = demand.sample_low_noise(rng, p.s0_rate, HISTORY_DAYS)
    cum = np.concatenate([np.zeros((n_p, 1), dtype=np.int64), np.cumsum(dem, axis=1)], axis=1)

    def recent_mean(i: int, t: int) -> float:
        if t < 7:
            return float(mus[i, : max(t, 1) + 6].mean())
        w = min(RECENT_WINDOW, t)
        return float(cum[i, t] - cum[i, t - w]) / w

    # ---- book with in-memory batches
    all_batches: list[MemBatch] = []

    def new_batch(f: int, m: int, lot: str, expiry: date, qty: int, received_on: date, sup: int | None) -> MemBatch:
        b = MemBatch(len(all_batches) + 1, f, m, lot, expiry, qty, received_on, sup)
        all_batches.append(b)
        return b

    book = Book([], ts, new_batch)
    lot_seq = [0]

    def next_lot(m: Medicine, d: date) -> str:
        lot_seq[0] += 1
        return lot_number(m.code, d, lot_seq[0])

    sup_of_med = {m_id: lt.supplier_id for m_id, lt in lead_times.items()}

    # overstocked (facility, medicine) pairs: two over-ordering facilities, 5 non-Scenario-0 medicines each
    over_pairs: set[tuple[int, int]] = set()
    plain_meds = [m for m in sorted(meds.values(), key=lambda x: x.id) if not m.scenario_label]
    for code in OVERSTOCK_FACILITIES:
        f = facs.get(code)
        if f is None:
            continue
        stocked = [
            m for m in plain_meds if demand.is_stocked(network.SPEC_BY_CODE[f.code], catalogue.SPEC_BY_CODE[m.code])
        ]
        for idx in rng.choice(len(stocked), size=min(5, len(stocked)), replace=False):
            over_pairs.add((f.id, stocked[int(idx)].id))

    def target_days(fid: int, mid: int) -> float:
        return OVERSTOCK_COVER_DAYS if (fid, mid) in over_pairs else TARGET_COVER_DAYS

    # ---- opening balances (day 0)
    d0 = days[0]
    for i, p in enumerate(profiles):
        m = med_by_id[p.medicine_id]
        qty = round_up_packs(target_days(p.facility_id, p.medicine_id) * float(mus[i, :30].mean()), m.pack_size)
        if qty <= 0:
            continue
        rec = d0 - timedelta(days=int(rng.integers(20, 200)))
        exp = rec + timedelta(days=int(rng.integers(365, 900)))
        if exp <= d0 + timedelta(days=60):
            exp = d0 + timedelta(days=int(rng.integers(120, 400)))
        book.receive(
            d0,
            p.facility_id,
            p.medicine_id,
            qty,
            next_lot(m, rec),
            exp,
            sup_of_med.get(m.id),
            note="Opening balance",
            received_on=rec,
        )
    profs_by_med: dict[int, list[int]] = {}
    for i, p in enumerate(profiles):
        profs_by_med.setdefault(p.medicine_id, []).append(i)
    for m in sorted(meds.values(), key=lambda x: x.id):
        daily = float(sum(mus[i, :30].mean() for i in profs_by_med.get(m.id, [])))
        qty = round_up_packs(daily * 90.0, m.pack_size)
        if qty <= 0:
            continue
        rec = d0 - timedelta(days=int(rng.integers(10, 90)))
        exp = rec + timedelta(days=int(rng.integers(450, 900)))
        book.receive(
            d0, wh.id, m.id, qty, next_lot(m, rec), exp, sup_of_med.get(m.id), note="Opening balance", received_on=rec
        )

    # ---- near-expiry imbalance injections (received ~25 days before today)
    near_day_idx = HISTORY_DAYS - 25
    candidates = [i for i, p in enumerate(profiles) if not med_by_id[p.medicine_id].scenario_label]
    near_inject = sorted(
        int(x) for x in rng.choice(candidates, size=min(N_NEAR_EXPIRY, len(candidates)), replace=False)
    )

    offsets = facility_order_offsets(fac_list)
    pending_fac: list[dict[str, Any]] = []  # REPLENISHMENT shipments not yet arrived
    pending_wh: list[dict[str, Any]] = []  # supplier (PO) deliveries not yet arrived
    shipments: list[dict[str, Any]] = []
    consumption: list[dict[str, Any]] = []
    stats = {"stockout_days": 0, "unmet_units": 0, "written_off_units": 0, "issued_units": 0}

    for t, d in enumerate(days):
        # 1. supplier deliveries to the warehouse
        for sh in [s for s in pending_wh if s["expected_date"] <= d]:
            pending_wh.remove(sh)
            book.receive(
                d,
                sh["facility_id"],
                sh["medicine_id"],
                sh["qty"],
                sh["lot_no"],
                sh["expiry_date"],
                sh["supplier_id"],
                ref_type="PO",
                note="Supplier delivery",
            )
            sh["status"] = "RECEIVED"
            shipments.append(sh)
        # 2. warehouse -> facility replenishment arrivals
        for sh in [s for s in pending_fac if s["expected_date"] <= d]:
            pending_fac.remove(sh)
            fcode = fac_by_id[sh["facility_id"]].code
            taken = book.issue(
                d,
                wh.id,
                sh["medicine_id"],
                sh["qty"],
                min_shelf_days=MIN_SHELF_FOR_SUPPLY,
                note=f"Replenishment dispatch to {fcode}",
            )
            for b, n in taken:
                book.receive(
                    d,
                    sh["facility_id"],
                    sh["medicine_id"],
                    n,
                    b.lot_no,
                    b.expiry_date,
                    b.supplier_id,
                    note="Replenishment from district warehouse",
                    received_on=d,
                )
            got = int(sum(n for _b, n in taken))
            sh["status"] = "RECEIVED" if got > 0 else "CANCELLED"
            if got > 0:
                sh["qty"] = got
            shipments.append(sh)
        # 2b. deliberate near-expiry bulk receipts
        if t == near_day_idx:
            for i in near_inject:
                p = profiles[i]
                m = med_by_id[p.medicine_id]
                qty = round_up_packs(max(20.0, float(mus[i].mean()) * float(rng.uniform(60, 120))), m.pack_size)
                exp = today + timedelta(days=int(rng.integers(20, 80)))
                book.receive(
                    d,
                    p.facility_id,
                    p.medicine_id,
                    qty,
                    next_lot(m, d - timedelta(days=500)),
                    exp,
                    sup_of_med.get(m.id),
                    note="Bulk receipt of older programme stock (simulated imbalance)",
                    received_on=d,
                )
        # 3. expiry write-offs
        for _b, n in book.write_off_expired(d):
            stats["written_off_units"] += n
        # 4. demand, FEFO issue
        for i, p in enumerate(profiles):
            q = int(dem[i, t])
            issued = 0
            if q > 0:
                issued = int(sum(n for _b, n in book.issue(d, p.facility_id, p.medicine_id, q)))
            unmet = q - issued
            consumption.append(
                {
                    "facility_id": p.facility_id,
                    "medicine_id": p.medicine_id,
                    "date": d,
                    "qty_issued": issued,
                    "demand": q,
                    "stockout_flag": unmet > 0,
                    "unmet_qty": unmet,
                }
            )
            if unmet > 0:
                stats["stockout_days"] += 1
                stats["unmet_units"] += unmet
            stats["issued_units"] += issued
        # 5. ordering (uses demand up to and including today)
        for i, p in enumerate(profiles):
            if not is_order_day(t, offsets[p.facility_id]):
                continue
            m = med_by_id[p.medicine_id]
            pend = sum(
                s["qty"] for s in pending_fac if s["facility_id"] == p.facility_id and s["medicine_id"] == p.medicine_id
            )
            qty = facility_order_qty(
                recent_mean(i, t + 1),
                book.on_hand(p.facility_id, p.medicine_id, d),
                pend,
                target_days(p.facility_id, p.medicine_id),
                m.pack_size,
            )
            if qty > 0:
                pending_fac.append(
                    {
                        "facility_id": p.facility_id,
                        "medicine_id": p.medicine_id,
                        "qty": qty,
                        "expected_date": d + timedelta(days=int(round(params.facility_lead_time_days))),
                        "source": "REPLENISHMENT",
                        "ref_id": None,
                        "status": "PENDING",
                        "lot_no": None,
                        "expiry_date": None,
                        "supplier_id": None,
                    }
                )
        if t % WAREHOUSE_REVIEW_DAYS == 0:
            for m in sorted(meds.values(), key=lambda x: x.id):
                idxs = profs_by_med.get(m.id, [])
                if not idxs:
                    continue
                daily = float(sum(recent_mean(i, t + 1) for i in idxs))
                lt = lead_times.get(m.id)
                lead = (float(lt.mean_lead_days) + float(lt.delay_days or 0.0)) if lt else 21.0
                pos = book.on_hand(wh.id, m.id, d) + sum(s["qty"] for s in pending_wh if s["medicine_id"] == m.id)
                qty = warehouse_order_qty(daily, pos, lead, m.pack_size)
                if qty > 0:
                    arr = d + timedelta(days=sample_lead_days(rng, lt))
                    pending_wh.append(
                        {
                            "facility_id": wh.id,
                            "medicine_id": m.id,
                            "qty": qty,
                            "expected_date": arr,
                            "source": "PO",
                            "ref_id": None,
                            "status": "PENDING",
                            "lot_no": next_lot(m, arr),
                            "expiry_date": arr + timedelta(days=int(rng.integers(365, 900))),
                            "supplier_id": lt.supplier_id if lt else None,
                        }
                    )

    # ---- next monthly cycle for every facility series without a pending shipment
    for i, p in enumerate(profiles):
        if any(s["facility_id"] == p.facility_id and s["medicine_id"] == p.medicine_id for s in pending_fac):
            continue
        off = offsets[p.facility_id]
        k = 0
        while not is_order_day(HISTORY_DAYS + k, off):
            k += 1
        m = med_by_id[p.medicine_id]
        qty = round_up_packs(target_days(p.facility_id, p.medicine_id) * recent_mean(i, HISTORY_DAYS), m.pack_size)
        if qty > 0:
            pending_fac.append(
                {
                    "facility_id": p.facility_id,
                    "medicine_id": p.medicine_id,
                    "qty": qty,
                    "expected_date": today + timedelta(days=k + int(round(params.facility_lead_time_days))),
                    "source": "REPLENISHMENT",
                    "ref_id": None,
                    "status": "PENDING",
                    "lot_no": None,
                    "expiry_date": None,
                    "supplier_id": None,
                }
            )
    shipments.extend(pending_fac)
    shipments.extend(pending_wh)

    annual_value: dict[int, float] = {}
    for i, p in enumerate(profiles):
        annual_value[p.medicine_id] = annual_value.get(p.medicine_id, 0.0) + float(dem[i].sum()) * float(
            med_by_id[p.medicine_id].unit_cost_inr
        )

    ob_rows = [
        {
            "start_date": o.start,
            "end_date": o.end,
            "facility_ids": sorted(o.facility_ids),
            "therapeutic_group": o.group,
            "multiplier": o.multiplier,
            "source": "HISTORY",
        }
        for o in outbreaks
    ]
    stats.update(
        profiles=n_p,
        overstock_pairs=len(over_pairs),
        near_expiry_injections=len(near_inject),
        outbreak_events=len(ob_rows),
    )
    return HistoryResult(
        batches=all_batches,
        book=book,
        consumption=consumption,
        shipments=shipments,
        outbreaks=ob_rows,
        profiles=profiles,
        annual_value=annual_value,
        stats=stats,
    )
