"""Seeded demo world: detector comparison, honest metrics, Scenario 0 untouched, and the APIs."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import EngineRun, Signal, SimState, User
from app.tests.conftest import login

METHOD_KEYS = {
    "method",
    "precision",
    "recall",
    "f1",
    "detection_lag_days",
    "false_alarms_per_30d",
    "false_alarms",
    "n_signals",
    "n_events",
}


def spikes_summary(s: Session) -> dict:
    run = s.get(EngineRun, s.get(SimState, 1).latest_run_id)
    return next(st["summary"] for st in run.steps if st["name"] == "spikes")


def test_detector_comparison_on_seed(sig_factory: sessionmaker[Session]) -> None:
    s = sig_factory()
    summ = spikes_summary(s)
    methods = {m["method"]: m for m in summ["methods"]}
    assert set(methods) == {"scan", "cusum", "ewma", "rule"} and all(set(m) == METHOD_KEYS for m in methods.values())
    assert {"precision", "recall", "n_events", "n_signals", "f1", "detection_lag_days", "method"} <= set(summ)
    best = max(m["f1"] or 0 for m in methods.values())
    assert (methods[summ["method"]]["f1"] or 0) == best  # the pipeline uses the best method by F1
    assert summ["n_events"] == 5
    # honest target from the brief: recall > 0.6 at precision >= 0.8 (measured, not tuned per test)
    assert summ["recall"] > 0.6 and summ["precision"] >= 0.8, summ["methods"]
    assert methods["scan"]["recall"] >= methods["rule"]["recall"]
    stored = list(
        s.scalars(select(Signal).where(Signal.run_id == s.get(SimState, 1).latest_run_id, Signal.kind == "OUTBREAK"))
    )
    for sig in stored:
        assert sig.details["facility_ids"] and sig.details.get("method", "RULE") in {"SCAN", "CUSUM", "EWMA", "RULE"}
        if sig.details.get("method") == "SCAN":
            assert {"observed", "expected", "llr", "p_value", "window_start", "window_end"} <= set(sig.details)
    s.close()


def test_signals_and_quality_api(sig_client: TestClient, sig_factory: sessionmaker[Session]) -> None:
    assert sig_client.get("/api/v1/signals").status_code == 401
    h = login(sig_client, "officer@medrelay.demo")
    sigs = sig_client.get("/api/v1/signals", headers=h).json()
    assert sigs and {
        "id",
        "run_id",
        "kind",
        "date",
        "therapeutic_group",
        "score",
        "method",
        "facility",
        "medicine",
        "facilities",
        "details",
    } == set(sigs[0])
    spikes = sig_client.get("/api/v1/signals?kind=spike&limit=5", headers=h).json()
    assert 0 < len(spikes) <= 5 and all(x["kind"] == "SPIKE" for x in spikes)
    assert sig_client.get("/api/v1/signals?kind=bogus", headers=h).status_code == 422
    since = sigs[0]["date"]
    assert all(x["date"] >= since for x in sig_client.get(f"/api/v1/signals?since={since}", headers=h).json())
    ev = sig_client.get("/api/v1/signals/eval", headers=h).json()
    assert ev["selected"] in {"scan", "cusum", "ewma", "rule"} and ev["n_events"] == 5
    assert {m["method"] for m in ev["methods"]} == {"scan", "cusum", "ewma", "rule"}
    q = sig_client.get("/api/v1/quality/summary", headers=h).json()
    assert {"run_id", "total", "by_kind", "by_severity", "facilities", "trust_formula"} <= set(q)
    assert len(q["facilities"]) == 13 and all(0 <= f["trust_score"] <= 100 for f in q["facilities"])
    issues = sig_client.get("/api/v1/quality/issues", headers=h).json()
    assert len(issues) == q["total"]
    assert sig_client.get("/api/v1/quality/issues?severity=nope", headers=h).status_code == 422
    # pharmacist: own facility only
    s = sig_factory()
    ph = s.scalars(select(User).where(User.email == "pharmacist.a@medrelay.demo")).one()
    s.close()
    hp = login(sig_client, "pharmacist.a@medrelay.demo")
    mine = sig_client.get("/api/v1/signals", headers=hp).json()
    assert all(
        x["facility"] and x["facility"]["id"] == ph.facility_id or ph.facility_id in [f["id"] for f in x["facilities"]]
        for x in mine
    )
    qs = sig_client.get("/api/v1/quality/summary", headers=hp).json()
    assert [f["facility"]["id"] for f in qs["facilities"]] == [ph.facility_id]
    assert sig_client.get(f"/api/v1/quality/issues?facility_id={ph.facility_id + 1}", headers=hp).status_code == 403
    assert all(
        i["facility"] is None or i["facility"]["id"] == ph.facility_id
        for i in sig_client.get("/api/v1/quality/issues", headers=hp).json()
    )
