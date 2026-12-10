"""simulate_day was split into five step helpers (cyclomatic complexity 26 -> under 15, ruff C901).

Golden test: four simulated days on a fresh seed (no engines) must produce exactly the events, consumption,
ledger, shipments and batches of the code before the refactor (digest recorded from commit 574c525).
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db.models import Batch, ConsumptionDaily, IncomingShipment, SimState, StockLedger
from app.db.session import make_engine

# sha256 over 4 days of events + consumption_daily + stock_ledger + incoming_shipments + batches,
# measured with the pre-refactor code (574c525) on the default settings (seed 42, start 2026-12-09).
GOLDEN = "8ce9c34541e7562d591826ee42c2531e0581d9579a1705f2c790629fd9c4551d"

TABLES = (
    (ConsumptionDaily, ("facility_id", "medicine_id", "date", "qty_issued", "demand", "unmet_qty")),
    (
        StockLedger,
        ("id", "sim_date", "facility_id", "medicine_id", "batch_id", "txn_type", "qty", "ref_type", "ref_id", "note"),
    ),
    (
        IncomingShipment,
        ("id", "facility_id", "medicine_id", "qty", "expected_date", "source", "status", "lot_no", "expiry_date"),
    ),
    (Batch, ("id", "facility_id", "medicine_id", "lot_no", "expiry_date", "qty_on_hand")),
)


def _digest_four_days(seed_path: Path) -> str:
    from app.sim import clock

    eng = make_engine("sqlite:///" + seed_path.as_posix())
    s = sessionmaker(bind=eng, expire_on_commit=False, future=True)()
    try:
        d0 = s.get(SimState, 1).current_sim_date  # type: ignore[union-attr]
        h = hashlib.sha256()
        for k in range(4):
            ev = clock.simulate_day(s, d0 + timedelta(days=k), data_gap_facility_id=None)
            s.commit()
            h.update(json.dumps(ev, sort_keys=True).encode())
        for model, cols in TABLES:
            attrs = [getattr(model, c) for c in cols]
            rows = s.execute(select(*attrs).order_by(*attrs[:3])).all()
            h.update(json.dumps([list(map(str, r)) for r in rows]).encode())
        return h.hexdigest()
    finally:
        s.close()
        eng.dispose()


def test_simulate_day_output_unchanged_by_refactor(tmp_path: Path) -> None:
    from app.db.seed_demo import build_seed

    seed = tmp_path / "seed.db"
    build_seed(seed, run_engines=False, log=lambda *a: None)
    assert _digest_four_days(seed) == GOLDEN


def test_step_helpers_exist_and_simulate_day_is_small() -> None:
    import ast
    import inspect

    from app.sim import clock

    for name in (
        "_receive_due_shipments",
        "_auto_progress_transfers",
        "_write_off_expired",
        "_issue_demand",
        "_place_orders",
    ):
        assert callable(getattr(clock, name)), name
    tree = ast.parse(inspect.getsource(clock.simulate_day))
    branches = sum(
        isinstance(n, (ast.If, ast.For, ast.While, ast.Try, ast.BoolOp, ast.IfExp, ast.comprehension))
        for n in ast.walk(tree)
    )
    assert branches <= 6  # was 25 decision points before the split
