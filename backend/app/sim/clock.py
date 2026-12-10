"""Time machine: advance the simulated date day by day, then rerun the pipeline.

Per day: receive due REPLENISHMENT / PO shipments, auto-progress transfers (if the transfers service
exists), write off expired batches, generate and issue demand FEFO (same generator as the history,
seeded by date, active scenarios applied), continue monthly / weekly replenishment, refresh
last_data_update (except a facility in a data gap), then current_sim_date += 1.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any, cast

from sqlalchemy import Table, func, insert, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import (
    Batch,
    ConsumptionDaily,
    EngineRun,
    Facility,
    IncomingShipment,
    LeadTime,
    Medicine,
    OutbreakEvent,
    SimState,
    StockLedger,
)
from app.engines.common import get_sim_state, rng_for
from app.engines.params import EngineParams, load_params
from app.sim import demand, history
from app.sim.stock import Book

log = logging.getLogger("medrelay.sim.clock")

MAX_EVENTS = 300


def history_anchor() -> date:
    """Day index 0 of the replenishment calendar (first day of the seeded history)."""
    return date.fromisoformat(get_settings().sim_start_date) - timedelta(days=history.HISTORY_DAYS)


def _outbreaks(session: Session) -> list[demand.Outbreak]:
    return [
        demand.Outbreak(
            start=o.start_date,
            end=o.end_date,
            facility_ids=frozenset(int(x) for x in o.facility_ids),
            group=o.therapeutic_group,
            multiplier=float(o.multiplier),
        )
        for o in session.scalars(select(OutbreakEvent))
    ]


def _orm_new_batch(session: Session) -> Callable[[int, int, str, date, int, date, int | None], Batch]:
    def make(f: int, m: int, lot: str, expiry: date, qty: int, received_on: date, sup: int | None) -> Batch:
        b = Batch(
            facility_id=f,
            medicine_id=m,
            lot_no=lot,
            expiry_date=expiry,
            qty_on_hand=qty,
            received_on=received_on,
            supplier_id=sup,
        )
        session.add(b)
        session.flush()
        return b

    return make


def _recent_means(session: Session, d: date) -> dict[tuple[int, int], float]:
    since = d - timedelta(days=history.RECENT_WINDOW - 1)
    rows = session.execute(
        select(
            ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id, func.sum(ConsumptionDaily.demand), func.count()
        )
        .where(ConsumptionDaily.date >= since, ConsumptionDaily.date <= d)
        .group_by(ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id)
    )
    return {(int(f), int(m)): float(s or 0) / max(1, int(n)) for f, m, s, n in rows}


def simulate_day(session: Session, d: date, *, data_gap_facility_id: int | None = None) -> list[dict[str, str]]:
    """Simulate one day d (= the current sim date). Caller advances the date and commits.

    Steps, in this fixed order (each seeded RNG stream is keyed by name and date, see rng_for):
    1. receive due shipments, 2. auto-progress transfers, 3. expiry write-offs, 4. demand and issues,
    5. replenishment / supplier orders, 6. data freshness. Returns the day's events."""
    events: list[dict[str, str]] = []
    params = load_params(session)
    facs = {f.id: f for f in session.scalars(select(Facility))}
    meds = {m.id: m for m in session.scalars(select(Medicine))}
    wh = next((f for f in facs.values() if f.type == "WAREHOUSE"), None)
    ts = datetime.combine(d, datetime.min.time()).replace(hour=6)
    book = Book(session.scalars(select(Batch).where(Batch.qty_on_hand > 0)), ts, _orm_new_batch(session))

    _receive_due_shipments(session, book, d, facs, meds, wh, events)
    book = _auto_progress_transfers(session, book, d, ts, events)
    _write_off_expired(book, d, facs, meds, events)
    profiles = _issue_demand(session, book, d, facs, meds, events)
    _place_orders(session, book, d, facs, meds, wh, profiles, params)

    # 6. data freshness: every facility reports today except one in a data gap
    for f in facs.values():
        if f.id != data_gap_facility_id:
            f.last_data_update = d + timedelta(days=1)
    session.flush()
    return events


def _receive_due_shipments(
    session: Session,
    book: Book,
    d: date,
    facs: dict[int, Facility],
    meds: dict[int, Medicine],
    wh: Facility | None,
    events: list[dict[str, str]],
) -> None:
    """1. Receive due shipments (warehouse replenishment and supplier POs); flushes the ledger rows."""
    iso = d.isoformat()
    due = list(
        session.scalars(
            select(IncomingShipment)
            .where(
                IncomingShipment.status == "PENDING",
                IncomingShipment.source.in_(("REPLENISHMENT", "PO")),
                IncomingShipment.expected_date <= d,
            )
            .order_by(IncomingShipment.id)
        )
    )
    recv_by_fac: dict[int, list[int]] = defaultdict(list)
    for sh in due:
        got = 0
        if sh.source == "REPLENISHMENT" and wh is not None and sh.facility_id != wh.id:
            fcode = facs[sh.facility_id].code if sh.facility_id in facs else "?"
            taken = book.issue(
                d,
                wh.id,
                sh.medicine_id,
                sh.qty,
                min_shelf_days=history.MIN_SHELF_FOR_SUPPLY,
                note=f"Replenishment dispatch to {fcode}",
                ref_type="SIM",
                ref_id=sh.id,
            )
            for b, n in taken:
                book.receive(
                    d,
                    sh.facility_id,
                    sh.medicine_id,
                    n,
                    b.lot_no,
                    b.expiry_date,
                    b.supplier_id,
                    note="Replenishment from district warehouse",
                    ref_type="SIM",
                    ref_id=sh.id,
                )
                got += n
        else:
            m = meds.get(sh.medicine_id)
            lot = sh.lot_no or history.lot_number(m.code if m else "MED", d, sh.id)
            exp = sh.expiry_date or (d + timedelta(days=540))
            book.receive(
                d,
                sh.facility_id,
                sh.medicine_id,
                sh.qty,
                lot,
                exp,
                sh.supplier_id,
                note="Supplier delivery",
                ref_type="PO",
                ref_id=sh.ref_id or sh.id,
            )
            got = sh.qty
        if got > 0:
            sh.status = "RECEIVED"
            sh.qty = got
            recv_by_fac[sh.facility_id].append(got)
        else:
            sh.status = "CANCELLED"
            events.append(
                {
                    "date": iso,
                    "type": "RECEIPT_SHORT",
                    "message": f"Replenishment of {meds[sh.medicine_id].generic_name} to "
                    f"{facs[sh.facility_id].name} cancelled: warehouse has no usable stock",
                }
            )
    for fid, qtys in sorted(recv_by_fac.items()):
        events.append(
            {
                "date": iso,
                "type": "RECEIPT",
                "message": f"{facs[fid].name}: {len(qtys)} shipment line(s), {sum(qtys)} units received",
            }
        )
    # flush ledger so far (transfers service writes its own rows)
    if book.ledger:
        session.execute(insert(StockLedger), book.ledger)
        book.ledger = []
    session.flush()


def _auto_progress_transfers(session: Session, book: Book, d: date, ts: datetime, events: list[dict[str, str]]) -> Book:
    """2. Transfers auto-progress (transfers service; optional). Returns the book, re-read when transfers ran."""
    iso = d.isoformat()
    auto_progress: Callable[[Session, date], list[dict[str, str]]] | None
    try:
        from app.services.transfers import auto_progress
    except (ImportError, AttributeError):
        auto_progress = None
    if auto_progress is not None:
        try:
            with session.begin_nested():
                events.extend(auto_progress(session, d) or [])
        except Exception as exc:  # noqa: BLE001 - the clock must keep running; report it as an event
            log.error("transfers.auto_progress failed on %s: %s", iso, exc)
            events.append({"date": iso, "type": "TRANSFER_ERROR", "message": f"Transfer auto-progress failed: {exc}"})
        session.flush()
        book = Book(session.scalars(select(Batch).where(Batch.qty_on_hand > 0)), ts, _orm_new_batch(session))
    return book


def _write_off_expired(
    book: Book, d: date, facs: dict[int, Facility], meds: dict[int, Medicine], events: list[dict[str, str]]
) -> None:
    """3. Expiry write-offs (one event per written-off batch)."""
    iso = d.isoformat()
    for b, n in book.write_off_expired(d):
        m, f = meds.get(b.medicine_id), facs.get(b.facility_id)
        events.append(
            {
                "date": iso,
                "type": "EXPIRY_WRITEOFF",
                "message": f"{n} units of {m.generic_name if m else '?'} {m.strength if m else ''} "
                f"(lot {b.lot_no}) expired at {f.name if f else '?'}",
            }
        )


def _issue_demand(
    session: Session,
    book: Book,
    d: date,
    facs: dict[int, Facility],
    meds: dict[int, Medicine],
    events: list[dict[str, str]],
) -> list[demand.SeriesProfile]:
    """4. Sample the day's demand, issue FEFO, record consumption (replacing the day's rows) and stock-outs."""
    iso = d.isoformat()
    profiles = demand.build_profiles(list(facs.values()), list(meds.values()))
    day_qtys = demand.sample_day(rng_for("demand", d), profiles, d, _outbreaks(session))
    cons: list[dict[str, Any]] = []
    for p, q in zip(profiles, day_qtys, strict=True):
        q = int(q)
        issued = int(sum(n for _b, n in book.issue(d, p.facility_id, p.medicine_id, q))) if q > 0 else 0
        unmet = q - issued
        cons.append(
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
            events.append(
                {
                    "date": iso,
                    "type": "STOCKOUT",
                    "message": f"{facs[p.facility_id].name}: {meds[p.medicine_id].generic_name} "
                    f"{meds[p.medicine_id].strength} short by {unmet} of {q} units",
                }
            )
    cd_table = cast(Table, ConsumptionDaily.__table__)  # Core DELETE (no ORM session synchronisation), as before
    session.execute(cd_table.delete().where(ConsumptionDaily.date == d))
    if cons:
        session.execute(insert(ConsumptionDaily), cons)
    if book.ledger:
        session.execute(insert(StockLedger), book.ledger)
        book.ledger = []
    session.flush()
    return profiles


def _place_orders(
    session: Session,
    book: Book,
    d: date,
    facs: dict[int, Facility],
    meds: dict[int, Medicine],
    wh: Facility | None,
    profiles: list[demand.SeriesProfile],
    params: EngineParams,
) -> None:
    """5. Ordering: monthly facility replenishment, weekly warehouse supplier review."""
    day_idx = (d - history_anchor()).days
    offsets = history.facility_order_offsets(list(facs.values()))
    means = _recent_means(session, d)
    pending: defaultdict[tuple[int, int], int] = defaultdict(int)
    for f_id, m_id, q in session.execute(
        select(IncomingShipment.facility_id, IncomingShipment.medicine_id, IncomingShipment.qty).where(
            IncomingShipment.status == "PENDING"
        )
    ):
        pending[(int(f_id), int(m_id))] += int(q)
    lead = int(round(params.facility_lead_time_days))
    new_rows: list[dict[str, Any]] = []
    for p in profiles:
        if not history.is_order_day(day_idx, offsets.get(p.facility_id, 0)):
            continue
        m = meds[p.medicine_id]
        qty = history.facility_order_qty(
            means.get(p.key, 0.0),
            book.on_hand(p.facility_id, p.medicine_id, d),
            pending[p.key],
            history.TARGET_COVER_DAYS,
            m.pack_size,
        )
        if qty > 0:
            new_rows.append(
                {
                    "facility_id": p.facility_id,
                    "medicine_id": p.medicine_id,
                    "qty": qty,
                    "expected_date": d + timedelta(days=lead),
                    "source": "REPLENISHMENT",
                    "ref_id": None,
                    "status": "PENDING",
                    "lot_no": None,
                    "expiry_date": None,
                    "supplier_id": None,
                }
            )
    if wh is not None and day_idx % history.WAREHOUSE_REVIEW_DAYS == 0:
        lts = {lt.medicine_id: lt for lt in session.scalars(select(LeadTime))}
        rng = rng_for("warehouse-orders", d)
        net: dict[int, float] = defaultdict(float)
        for (_f, m_id), v in means.items():
            net[m_id] += v
        for m in sorted(meds.values(), key=lambda x: x.id):
            lt = lts.get(m.id)
            lead_m = (float(lt.mean_lead_days) + float(lt.delay_days or 0.0)) if lt else 21.0
            pos = book.on_hand(wh.id, m.id, d) + pending[(wh.id, m.id)]
            qty = history.warehouse_order_qty(net.get(m.id, 0.0), pos, lead_m, m.pack_size)
            if qty > 0:
                arr = d + timedelta(days=history.sample_lead_days(rng, lt))
                new_rows.append(
                    {
                        "facility_id": wh.id,
                        "medicine_id": m.id,
                        "qty": qty,
                        "expected_date": arr,
                        "source": "PO",
                        "ref_id": None,
                        "status": "PENDING",
                        "lot_no": history.lot_number(m.code, arr, int(rng.integers(1000, 9999))),
                        "expiry_date": arr + timedelta(days=int(rng.integers(365, 900))),
                        "supplier_id": lt.supplier_id if lt else None,
                    }
                )
    if new_rows:
        session.execute(insert(IncomingShipment), new_rows)


def advance(session: Session, days: int, user_id: int | None = None) -> dict[str, Any]:
    """Advance the simulation by `days` days, then rerun the pipeline. Returns {state, run, events}."""
    from app.engines.pipeline import run_pipeline
    from app.sim import scenarios

    if days < 1:
        raise ValueError("days must be >= 1")
    state: SimState = get_sim_state(session)
    events: list[dict[str, str]] = []
    for _ in range(days):
        d = state.current_sim_date
        gap = scenarios.data_gap_facility_id(session) if "data_gap" in (state.active_scenarios or []) else None
        events.extend(simulate_day(session, d, data_gap_facility_id=gap))
        state.current_sim_date = d + timedelta(days=1)
        session.flush()
    session.commit()
    run: EngineRun = run_pipeline(session, trigger="advance")
    if len(events) > MAX_EVENTS:
        extra = len(events) - MAX_EVENTS
        events = events[:MAX_EVENTS] + [
            {"date": state.current_sim_date.isoformat(), "type": "INFO", "message": f"... and {extra} more events"}
        ]
    return {"state": state, "run": run, "events": events}
