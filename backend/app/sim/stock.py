"""FEFO stock book shared by the seed history (in-memory batches) and the time machine (ORM batches).

Every movement appends a stock_ledger row dict, so per batch sum(ledger.qty) == qty_on_hand.
A batch is usable on day d while expiry_date > d; on day d batches with expiry_date <= d are written off.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta
from typing import Any


class MemBatch:
    """In-memory stand-in for app.db.models.Batch (same attribute names)."""

    __slots__ = (
        "id",
        "facility_id",
        "medicine_id",
        "lot_no",
        "expiry_date",
        "qty_on_hand",
        "received_on",
        "supplier_id",
    )

    def __init__(
        self,
        id: int,
        facility_id: int,
        medicine_id: int,
        lot_no: str,
        expiry_date: date,  # `id` mirrors the ORM column
        qty_on_hand: int,
        received_on: date,
        supplier_id: int | None,
    ) -> None:
        self.id = id
        self.facility_id = facility_id
        self.medicine_id = medicine_id
        self.lot_no = lot_no
        self.expiry_date = expiry_date
        self.qty_on_hand = qty_on_hand
        self.received_on = received_on
        self.supplier_id = supplier_id

    def as_row(self) -> dict[str, Any]:
        return {s: getattr(self, s) for s in self.__slots__}


def _fefo_key(b: Any) -> tuple[date, int]:
    return (b.expiry_date, b.id or 0)


NewBatchFn = Callable[[int, int, str, date, int, date, "int | None"], Any]


class Book:
    """In-memory stock book: FEFO batch lists per facility x medicine plus the ledger rows of every movement."""

    def __init__(self, batches: Iterable[Any], ts: datetime, new_batch: NewBatchFn) -> None:
        self.series: dict[tuple[int, int], list[Any]] = defaultdict(list)
        for b in batches:
            if b.qty_on_hand > 0:
                self.series[(b.facility_id, b.medicine_id)].append(b)
        for lst in self.series.values():
            lst.sort(key=_fefo_key)
        self.ledger: list[dict[str, Any]] = []
        self.ts = ts
        self._new_batch = new_batch

    # ------------------------------------------------------------------ helpers
    def _led(
        self,
        d: date,
        b: Any,
        txn: str,
        qty: int,
        ref_type: str | None,
        ref_id: int | None,
        note: str | None,
        user_id: int | None = None,
    ) -> None:
        self.ledger.append(
            {
                "ts": self.ts,
                "sim_date": d,
                "facility_id": b.facility_id,
                "medicine_id": b.medicine_id,
                "batch_id": b.id,
                "txn_type": txn,
                "qty": int(qty),
                "ref_type": ref_type,
                "ref_id": ref_id,
                "user_id": user_id,
                "note": note,
            }
        )

    def batches(self, f: int, m: int) -> list[Any]:
        return self.series.get((f, m), [])

    def on_hand(self, f: int, m: int, d: date | None = None) -> int:
        lst = self.series.get((f, m), [])
        if d is None:
            return sum(b.qty_on_hand for b in lst)
        return sum(b.qty_on_hand for b in lst if b.expiry_date > d)

    # ------------------------------------------------------------------ movements
    def receive(
        self,
        d: date,
        f: int,
        m: int,
        qty: int,
        lot: str,
        expiry: date,
        supplier_id: int | None,
        *,
        txn: str = "RECEIPT",
        ref_type: str | None = "SIM",
        ref_id: int | None = None,
        note: str | None = None,
        received_on: date | None = None,
    ) -> Any:
        if qty <= 0:
            raise ValueError("receive qty must be positive")
        lst = self.series[(f, m)]
        for b in lst:
            if b.lot_no == lot and b.expiry_date == expiry:
                b.qty_on_hand += int(qty)
                self._led(d, b, txn, qty, ref_type, ref_id, note)
                return b
        b = self._new_batch(f, m, lot, expiry, int(qty), received_on or d, supplier_id)
        lst.append(b)
        lst.sort(key=_fefo_key)
        self._led(d, b, txn, qty, ref_type, ref_id, note)
        return b

    def issue(
        self,
        d: date,
        f: int,
        m: int,
        qty: int,
        *,
        min_shelf_days: int = 0,
        txn: str = "ISSUE",
        ref_type: str | None = "SIM",
        ref_id: int | None = None,
        note: str | None = None,
    ) -> list[tuple[Any, int]]:
        """FEFO issue of up to qty units from batches usable on day d (expiry > d + min_shelf_days)."""
        taken: list[tuple[Any, int]] = []
        if qty <= 0:
            return taken
        lst = self.series.get((f, m))
        if not lst:
            return taken
        limit = d + timedelta(days=min_shelf_days)
        remaining = int(qty)
        for b in lst:
            if remaining <= 0:
                break
            if b.expiry_date <= limit or b.qty_on_hand <= 0:
                continue
            n = min(remaining, b.qty_on_hand)
            b.qty_on_hand -= n
            remaining -= n
            taken.append((b, n))
            self._led(d, b, txn, -n, ref_type, ref_id, note)
        if taken:
            self.series[(f, m)] = [b for b in lst if b.qty_on_hand > 0]
        return taken

    def write_off_expired(self, d: date, note: str = "Expired stock written off") -> list[tuple[Any, int]]:
        out: list[tuple[Any, int]] = []
        for key, lst in self.series.items():
            changed = False
            for b in lst:
                if b.expiry_date <= d and b.qty_on_hand > 0:
                    n = b.qty_on_hand
                    b.qty_on_hand = 0
                    self._led(d, b, "EXPIRY_WRITEOFF", -n, "SIM", None, note)
                    out.append((b, n))
                    changed = True
            if changed:
                self.series[key] = [b for b in lst if b.qty_on_hand > 0]
        return out

    def adjust(self, d: date, b: Any, new_qty: int, note: str, user_id: int | None = None) -> int:
        delta = int(new_qty) - int(b.qty_on_hand)
        if delta == 0:
            return 0
        b.qty_on_hand = int(new_qty)
        self._led(d, b, "ADJUSTMENT", delta, "SIM", None, note, user_id)
        key = (b.facility_id, b.medicine_id)
        lst = [x for x in self.series.get(key, []) if x is not b]
        if b.qty_on_hand > 0:
            lst.append(b)
            lst.sort(key=_fefo_key)
        self.series[key] = lst
        return delta
