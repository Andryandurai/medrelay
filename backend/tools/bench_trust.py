"""Benchmark for the trust package (not collected by pytest). Works on a COPY of a seed DB.

    python -m tools.bench_trust --db <path to a copy of seed.db>

Prints JSON: audit write/verify cost for N chained rows, upload validate/apply cost for a 5,000-row file,
trace / methodology latency, and the validator evaluation. Numbers are wall-clock on the machine it runs on.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from datetime import timedelta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--audit-rows", type=int, default=10_000)
    a = ap.parse_args()
    os.environ["DATABASE_URL"] = "sqlite:///" + a.db.replace("\\", "/")
    os.environ["DEMO_MODE"] = "true"
    os.environ.setdefault("SEED_DB_PATH", a.db + ".none")

    from fastapi.testclient import TestClient
    from sqlalchemy import func, select

    from app.db.demo_accounts import DEMO_PASSWORD
    from app.db.models import AuditLog, Batch, Facility, Medicine, StockLedger, StockoutRisk
    from app.db.session import SessionLocal
    from app.engines.common import get_sim_date, get_sim_state
    from app.main import app
    from app.services.audit import verify_chain, write_audit
    from app.services.uploads import evaluate_validator

    out: dict = {}
    s = SessionLocal()
    t0 = time.perf_counter()
    for i in range(a.audit_rows):
        write_audit(s, user_id=1, action="bench.write", entity="bench", entity_id=i,
                    before={"i": i}, after={"i": i + 1, "note": "simulated"})
        if i % 500 == 499:
            s.commit()
    s.commit()
    w = time.perf_counter() - t0
    t0 = time.perf_counter()
    v = verify_chain(s)
    out["audit"] = {"rows_written": a.audit_rows, "write_ms_per_row": round(1000 * w / a.audit_rows, 3),
                    "verify_ok": v["ok"], "verify_rows": v["checked"], "verify_ms": round(1000 * (time.perf_counter() - t0), 1)}

    c = TestClient(app)
    tok = c.post("/api/v1/auth/login", json={"email": "admin@medrelay.demo", "password": DEMO_PASSWORD}).json()
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    today = get_sim_date(s)
    facs = list(s.scalars(select(Facility).where(Facility.type != "WAREHOUSE").order_by(Facility.id)))
    meds = list(s.scalars(select(Medicine).order_by(Medicine.id)))
    lines = ["facility_code,medicine_code,lot_no,expiry_date,counted_qty,count_date"]
    for i in range(5000):
        f, m = facs[i % len(facs)], meds[(i // len(facs)) % len(meds)]
        lines.append(f"{f.code},{m.code},BENCH-{i:05d},{today + timedelta(days=400)},{5 + i % 50},{today}")
    body = ("\n".join(lines) + "\n").encode()
    t0 = time.perf_counter()
    rep = c.post("/api/v1/uploads/stock_count", headers=h, files={"file": ("bench.csv", body, "text/csv")}).json()
    val_ms = 1000 * (time.perf_counter() - t0)
    t0 = time.perf_counter()
    ap_res = c.post(f"/api/v1/uploads/{rep['id']}/apply", headers=h).json()
    apply_ms = 1000 * (time.perf_counter() - t0)
    s.expire_all()
    sums = dict(s.execute(select(StockLedger.batch_id, func.sum(StockLedger.qty)).group_by(StockLedger.batch_id)).all())
    mism = sum(1 for b in s.scalars(select(Batch)) if int(sums.get(b.id, 0) or 0) != b.qty_on_hand)
    out["upload_5000_rows"] = {"bytes": len(body), "validate_ms": round(val_ms), "apply_ms": round(apply_ms),
                               "rows_error": rep["rows_error"], "warnings": rep["summary"]["warnings"],
                               "ledger_rows": ap_res["applied"]["ledger_rows"], "ledger_mismatches_all_batches": mism}

    run = get_sim_state(s).latest_run_id
    rids = list(s.scalars(select(StockoutRisk.id).where(StockoutRisk.run_id == run).order_by(StockoutRisk.id).limit(20)))
    lat = []
    for rid in rids:
        t0 = time.perf_counter()
        assert c.get(f"/api/v1/trace/risk/{rid}", headers=h).status_code == 200
        lat.append(1000 * (time.perf_counter() - t0))
    out["trace_risk_ms"] = {"n": len(lat), "median": round(statistics.median(lat), 1), "max": round(max(lat), 1)}
    lat = []
    for _ in range(5):
        t0 = time.perf_counter()
        assert c.get("/api/v1/methodology", headers=h).status_code == 200
        lat.append(1000 * (time.perf_counter() - t0))
    out["methodology_ms"] = {"n": 5, "median": round(statistics.median(lat), 1)}
    t0 = time.perf_counter()
    ev = evaluate_validator(s)
    out["validator_evaluation_ms"] = round(1000 * (time.perf_counter() - t0))
    out["validator_evaluation"] = ev
    out["audit_rows_total"] = int(s.scalar(select(func.count()).select_from(AuditLog)) or 0)
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
