"""Data-quality detectors (validate step): injected anomalies are caught, clean data is not flagged."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.db.models import Batch, DataQualityIssue, StockLedger
from app.engines.pipeline import run_pipeline
from app.engines.validate import robust_z, trust_scores
from app.tests.forecast_risk_expiry import synth

D0 = synth.SIM_DATE


def world(s: Session, dirty: bool) -> dict[str, int]:
    synth.add_state(s)
    synth.add_facility(s, "WH", "WAREHOUSE")
    f1 = synth.add_facility(s, "P1", lat=11.0, lon=78.0)
    f2 = synth.add_facility(s, "P2", lat=11.05, lon=78.0, last=(D0 - timedelta(days=10)) if dirty else None)
    m = synth.add_medicine(s, "PCM")
    rng = np.random.default_rng(4)
    for f in (f1, f2):
        d = rng.poisson(10.0, 120)
        if dirty and f is f1:
            d[-5] = 400  # consumption outlier (a slipped digit)
        synth.add_history(s, f.id, m.id, d)
    rows = []
    for f in (f1, f2):
        b = Batch(
            facility_id=f.id,
            medicine_id=m.id,
            lot_no=f"L{f.id}",
            expiry_date=D0 + timedelta(days=300),
            qty_on_hand=0,
            received_on=D0 - timedelta(days=60),
        )
        s.add(b)
        s.flush()
        bal = 0
        rows.append(
            {
                "sim_date": D0 - timedelta(days=60),
                "facility_id": f.id,
                "medicine_id": m.id,
                "batch_id": b.id,
                "txn_type": "RECEIPT",
                "qty": 600,
            }
        )
        bal += 600
        for k in range(1, 50):
            q = 10
            if dirty and f is f1 and k == 45:
                q = bal + 50  # an issue larger than what is on the shelf -> negative balance
            rows.append(
                {
                    "sim_date": D0 - timedelta(days=60 - k),
                    "facility_id": f.id,
                    "medicine_id": m.id,
                    "batch_id": b.id,
                    "txn_type": "ISSUE",
                    "qty": -q,
                }
            )
            bal -= q
        for k in range(8):  # routine small stock-count corrections
            rows.append(
                {
                    "sim_date": D0 - timedelta(days=5 + k),
                    "facility_id": f.id,
                    "medicine_id": m.id,
                    "batch_id": b.id,
                    "txn_type": "ADJUSTMENT",
                    "qty": (-1) ** k * (k % 3 + 1),
                }
            )
            bal += (-1) ** k * (k % 3 + 1)
        if dirty and f is f2:
            rows.append(
                {
                    "sim_date": D0 - timedelta(days=3),
                    "facility_id": f.id,
                    "medicine_id": m.id,
                    "batch_id": b.id,
                    "txn_type": "ADJUSTMENT",
                    "qty": 3000,
                }
            )  # huge adjustment
            bal += 3000
        b.qty_on_hand = bal
    s.execute(insert(StockLedger), rows)
    if dirty:
        s.add(
            Batch(
                facility_id=f2.id,
                medicine_id=m.id,
                lot_no="BAD",
                expiry_date=D0 - timedelta(days=40),
                qty_on_hand=0,
                received_on=D0 - timedelta(days=20),
            )
        )
    s.commit()
    return {"f1": f1.id, "f2": f2.id, "m": m.id}


def issues_of(s: Session, run_id: str) -> list[DataQualityIssue]:
    return list(s.scalars(select(DataQualityIssue).where(DataQualityIssue.run_id == run_id)))


def test_detectors_catch_injected_anomalies(db_session: Session) -> None:
    ids = world(db_session, dirty=True)
    run = run_pipeline(db_session, only=["validate"])
    summ = run.steps[0]["summary"]
    got = {(i.kind, i.facility_id) for i in issues_of(db_session, run.id)}
    assert ("NEGATIVE_BALANCE", ids["f1"]) in got
    assert ("ISSUE_EXCEEDS_STOCK", ids["f1"]) in got
    assert ("CONSUMPTION_OUTLIER", ids["f1"]) in got
    assert ("LARGE_ADJUSTMENT", ids["f2"]) in got
    assert ("EXPIRY_BEFORE_RECEIPT", ids["f2"]) in got
    assert ("STALE_FACILITY", ids["f2"]) in got
    assert ("LARGE_ADJUSTMENT", ids["f1"]) not in got  # routine small corrections are not flagged
    assert summ["dq_issues"] == sum(summ["dq_by_kind"].values()) and summ["dq_by_severity"]["HIGH"] >= 4
    assert summ["min_trust_score"] < 100


def test_clean_data_is_not_flagged(db_session: Session) -> None:
    world(db_session, dirty=False)
    run = run_pipeline(db_session, only=["validate"])
    assert issues_of(db_session, run.id) == []
    assert run.steps[0]["summary"]["dq_issues"] == 0 and run.steps[0]["summary"]["min_trust_score"] == 100.0


def test_robust_z_and_trust_formula() -> None:
    z, med, mad = robust_z(np.array([1.0, 2.0, 2.0, 3.0, 50.0]))
    assert med == 2.0 and mad == 1.0 and z[-1] > 30
    issues = [
        {"facility_id": 1, "kind": "STALE_FACILITY", "severity": "HIGH"},
        *[{"facility_id": 1, "kind": "CONSUMPTION_OUTLIER", "severity": "LOW"} for _ in range(50)],
        {"facility_id": 2, "kind": "NEGATIVE_BALANCE", "severity": "HIGH"},
        {"facility_id": 2, "kind": "NEGATIVE_BALANCE", "severity": "HIGH"},
        {"facility_id": 2, "kind": "NEGATIVE_BALANCE", "severity": "HIGH"},
    ]
    sc = trust_scores(issues, [1, 2, 3])
    assert sc == {1: 100 - 15 - 30, 2: 100 - 30, 3: 100.0}  # each kind capped at 30 points
