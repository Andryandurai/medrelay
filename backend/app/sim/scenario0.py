"""Scenario 0: the A/B/C x X/Y/Z reference table, applied at the end of the seeded history.

Exact on-hand stock is reached with ADJUSTMENT ledger rows (note "Scenario 0 stock count"), so the
ledger still reconciles. Each A/B/C x X/Y/Z series ends with exactly one batch: B-X expires in exactly
30 days, C-Z in exactly 45 days, all others more than 300 days out. Every other non-warehouse
facility holds ~16 days of its own cover of X/Y/Z (long expiry), so it is neither a donor nor
critical and the expected proposals stay B->A (X), A->B (Y), C->B (Z). Pending replenishment for
the nine Scenario 0 series is pushed beyond the 14-day redistribution horizon.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np

from app.db.models import Facility, Medicine
from app.sim import catalogue, demand
from app.sim.stock import Book

NOTE = "Scenario 0 stock count"
OTHER_COVER_DAYS = 16.0
NO_INCOMING_DAYS = 14


def s0_lot(m: Medicine, f: Facility) -> str:
    """Lot number of a Scenario 0 batch: medicine code prefix, facility code, S0."""
    return f"{m.code[:4]}-{f.code}-S0"


def apply(
    book: Book,
    facs: dict[str, Facility],
    meds: dict[str, Medicine],
    profiles: list[demand.SeriesProfile],
    shipments: list[dict[str, Any]],
    today: date,
    rng: np.random.Generator,
) -> dict[str, Any]:
    """Mutates the in-memory book and the shipments list. Returns a small summary."""
    adj_day = today - timedelta(days=1)
    fac_by_label = {f.scenario_label: f for f in facs.values() if f.scenario_label}
    med_by_label = {m.scenario_label: m for m in meds.values() if m.scenario_label}
    fac_by_id = {f.id: f for f in facs.values()}
    med_by_id = {m.id: m for m in meds.values()}
    s0_ids = {m.id for m in med_by_label.values()}
    s0_series: set[tuple[int, int]] = set()

    def reset_series(f: Facility, m: Medicine, qty: int, expiry: date, received_on: date) -> None:
        for b in list(book.batches(f.id, m.id)):
            book.adjust(adj_day, b, 0, NOTE)
        if qty > 0:
            book.receive(
                adj_day,
                f.id,
                m.id,
                qty,
                s0_lot(m, f),
                expiry,
                None,
                txn="ADJUSTMENT",
                ref_type="SIM",
                note=NOTE,
                received_on=received_on,
            )

    # the nine Scenario 0 series
    for mlabel, row in catalogue.S0_STOCK.items():
        m = med_by_label[mlabel]
        for flabel, qty in row.items():
            f = fac_by_label[flabel]
            special = catalogue.S0_EXPIRY_DAYS.get((mlabel, flabel))
            if special is not None:
                expiry = today + timedelta(days=special)
                received_on = expiry - timedelta(days=540)
            else:
                expiry = today + timedelta(days=int(rng.integers(330, 600)))
                received_on = today - timedelta(days=int(rng.integers(20, 60)))
            reset_series(f, m, qty, expiry, received_on)
            s0_series.add((f.id, m.id))

    # all other non-warehouse facilities: ~16 days of their own cover of X/Y/Z
    week = [today + timedelta(days=k) for k in range(7)]
    others = 0
    for p in profiles:
        if p.medicine_id not in s0_ids or (p.facility_id, p.medicine_id) in s0_series:
            continue
        f, m = fac_by_id[p.facility_id], med_by_id[p.medicine_id]
        mean = float(demand.expected_means(p, week).mean())
        qty = max(1, int(round(OTHER_COVER_DAYS * mean)))
        reset_series(
            f,
            m,
            qty,
            today + timedelta(days=int(rng.integers(330, 600))),
            today - timedelta(days=int(rng.integers(20, 60))),
        )
        others += 1

    # no pending incoming for the nine series within the next 14 days
    shifted = 0
    limit = today + timedelta(days=NO_INCOMING_DAYS)
    for sh in shipments:
        if sh["status"] != "PENDING" or (sh["facility_id"], sh["medicine_id"]) not in s0_series:
            continue
        if sh["expected_date"] <= limit:
            sh["expected_date"] = limit + timedelta(days=1)
            shifted += 1
    return {"series": len(s0_series), "other_series_set_to_16d": others, "shipments_shifted": shifted}
