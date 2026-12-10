"""Forecast, risk and expiry endpoints: response shapes (docs/API.md), pharmacist scope and authentication."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.demo_accounts import seed_demo_users
from app.db.models import Facility, Medicine
from app.engines.pipeline import run_pipeline
from app.tests.conftest import login
from app.tests.forecast_risk_expiry import synth

RISK_KEYS = {
    "id",
    "run_id",
    "facility",
    "medicine",
    "on_hand",
    "incoming_qty",
    "daily_p50",
    "days_of_cover",
    "lead_time_days",
    "p_stockout_7d",
    "p_stockout_14d",
    "p_stockout_30d",
    "days_p10",
    "days_p50",
    "days_p90",
    "stockout_date_p50",
    "level",
    "sort_score",
}
EXPIRY_KEYS = {
    "id",
    "batch_id",
    "lot_no",
    "facility",
    "medicine",
    "expiry_date",
    "days_to_expiry",
    "qty_on_hand",
    "expected_consumed_before_expiry",
    "units_at_risk",
    "value_at_risk_inr",
    "action",
    "expiry_week",
}


@pytest.fixture
def net(db_session: Session) -> dict:
    facs, meds = synth.build_network(db_session, 4, 4, 200, seed=3)
    seed_demo_users(db_session)
    db_session.commit()
    run = run_pipeline(db_session, trigger="seed", only=["validate", "forecast", "risk", "expiry", "surplus", "spikes"])
    assert run.status == "OK", run.steps
    by_label = {f.scenario_label: f for f in facs if f.scenario_label}
    return {"facs": facs, "meds": meds, "A": by_label["A"], "B": by_label["B"], "run_id": run.id}


def test_requires_login(client: TestClient, net: dict) -> None:
    for path in (
        "/api/v1/risks",
        "/api/v1/expiry",
        "/api/v1/models/metrics",
        f"/api/v1/forecasts/{net['A'].id}/{net['meds'][0].id}",
    ):
        assert client.get(path).status_code == 401, path


def test_risks_shape_sorted_and_filters(client: TestClient, net: dict) -> None:
    h = login(client, "officer@medrelay.demo")
    rows = client.get("/api/v1/risks", headers=h).json()
    assert rows and set(rows[0]) == RISK_KEYS
    assert all(r["run_id"] == net["run_id"] for r in rows)
    scores = [r["sort_score"] for r in rows]
    assert scores == sorted(scores, reverse=True)
    assert {"id", "code", "name", "label"} <= set(rows[0]["facility"])
    assert {"display_name", "ved_class", "cold_chain", "unit"} <= set(rows[0]["medicine"])
    for r in rows:
        if r["days_p50"] is not None:
            d = (date.fromisoformat(r["stockout_date_p50"]) - synth.SIM_DATE).days
            assert d == int(r["days_p50"])
        else:
            assert r["stockout_date_p50"] is None
    # warehouse series are included
    wh = net["facs"][0]
    assert any(r["facility"]["id"] == wh.id for r in rows)
    lvl = rows[0]["level"]
    only = client.get(f"/api/v1/risks?level={lvl}", headers=h).json()
    assert only and all(r["level"] == lvl for r in only)
    assert len(client.get("/api/v1/risks?limit=2", headers=h).json()) == 2
    mid = net["meds"][1].id
    assert all(r["medicine"]["id"] == mid for r in client.get(f"/api/v1/risks?medicine_id={mid}", headers=h).json())
    assert client.get("/api/v1/risks?level=BOGUS", headers=h).status_code == 422


def test_pharmacist_scope(client: TestClient, net: dict) -> None:
    h = login(client, "pharmacist.a@medrelay.demo")
    a, b = net["A"].id, net["B"].id
    rows = client.get("/api/v1/risks", headers=h).json()
    assert rows and {r["facility"]["id"] for r in rows} == {a}
    assert client.get(f"/api/v1/risks?facility_id={b}", headers=h).status_code == 403
    exp = client.get("/api/v1/expiry?horizon=365", headers=h).json()
    assert all(i["facility"]["id"] == a for i in exp["items"])
    assert client.get(f"/api/v1/expiry?facility_id={b}", headers=h).status_code == 403
    mid = net["meds"][0].id
    assert client.get(f"/api/v1/forecasts/{a}/{mid}", headers=h).status_code == 200
    assert client.get(f"/api/v1/forecasts/{b}/{mid}", headers=h).status_code == 403
    m = client.get("/api/v1/models/metrics", headers=h).json()
    assert all(s["facility"]["id"] == a for s in m["series"])


def test_expiry_shape_and_totals(client: TestClient, net: dict) -> None:
    h = login(client, "admin@medrelay.demo")
    out = client.get("/api/v1/expiry?horizon=365", headers=h).json()
    assert {"horizon_days", "total_units_at_risk", "total_value_at_risk_inr", "value_at_risk_30d_inr", "items"} == set(
        out
    )
    assert out["horizon_days"] == 365
    assert out["items"] and set(out["items"][0]) == EXPIRY_KEYS
    assert out["total_units_at_risk"] == sum(i["units_at_risk"] for i in out["items"])
    assert abs(out["total_value_at_risk_inr"] - sum(i["value_at_risk_inr"] for i in out["items"])) < 0.05
    v30 = sum(i["value_at_risk_inr"] for i in out["items"] if i["days_to_expiry"] <= 30)
    assert abs(out["value_at_risk_30d_inr"] - v30) < 0.05
    for i in out["items"]:
        wk = date.fromisoformat(i["expiry_week"])
        assert wk.weekday() == 0 and 0 <= (date.fromisoformat(i["expiry_date"]) - wk).days < 7
        assert 0 <= i["units_at_risk"] <= i["qty_on_hand"]
        assert i["action"] in {"NONE", "USE_FIRST", "TRANSFER", "RETURN", "WRITE_OFF"}
    short = client.get("/api/v1/expiry?horizon=30", headers=h).json()
    assert all(i["days_to_expiry"] <= 30 for i in short["items"])
    assert short["value_at_risk_30d_inr"] == out["value_at_risk_30d_inr"]
    assert client.get("/api/v1/expiry?horizon=0", headers=h).status_code == 422


def test_forecast_detail_shape(client: TestClient, net: dict, db_session: Session) -> None:
    h = login(client, "officer@medrelay.demo")
    fac: Facility = net["B"]
    med: Medicine = net["meds"][0]
    r = client.get(f"/api/v1/forecasts/{fac.id}/{med.id}?history_days=60", headers=h)
    assert r.status_code == 200, r.text
    out = r.json()
    assert {
        "facility",
        "medicine",
        "run_id",
        "sim_date",
        "history",
        "forecast",
        "projected_stock",
        "incoming",
        "risk",
        "model",
        "batches",
    } == set(out)
    assert out["run_id"] == net["run_id"] and out["sim_date"] == synth.SIM_DATE.isoformat()
    assert len(out["history"]) == 60
    assert set(out["history"][0]) == {"date", "qty_issued", "demand_recorded", "stockout"}
    assert len(out["forecast"]) == 60 and set(out["forecast"][0]) == {"date", "p10", "p50", "p90"}
    assert out["forecast"][0]["date"] == synth.SIM_DATE.isoformat()
    assert len(out["projected_stock"]) == 60
    assert set(out["risk"]) == RISK_KEYS
    assert {
        "name",
        "demand_class",
        "adi",
        "cv2",
        "mase",
        "wape",
        "p90_coverage",
        "beats_naive",
        "trend_pct",
        "seasonal_factor",
        "low_confidence",
    } == set(out["model"])
    assert out["batches"] and {
        "id",
        "lot_no",
        "expiry_date",
        "qty_on_hand",
        "days_to_expiry",
        "expected_consumed_before_expiry",
        "units_at_risk",
        "action",
    } == set(out["batches"][0])
    assert client.get(f"/api/v1/forecasts/{fac.id}/99999", headers=h).status_code == 404


def test_models_metrics_shape(client: TestClient, net: dict) -> None:
    h = login(client, "auditor@medrelay.demo")
    m = client.get("/api/v1/models/metrics", headers=h).json()
    # depth/forecast added keys additively (calibration, mean_pinball, ...): superset check
    assert {
        "run_id",
        "n_series",
        "share_beating_naive",
        "median_mase",
        "mean_wape",
        "mean_p90_coverage",
        "by_class",
        "series",
        "spike_eval",
        "signals",
    } <= set(m)
    assert m["run_id"] == net["run_id"]
    assert m["n_series"] == len(m["series"]) == 16  # 3 facilities x 4 + warehouse x 4
    assert sum(v["n"] for v in m["by_class"].values()) == m["n_series"]
    assert 0 <= m["share_beating_naive"] <= 1
    assert set(m["spike_eval"]) >= {"precision", "recall", "n_events", "n_signals"}  # spikes summary passed through
    assert set(m["series"][0]) >= {
        "facility",
        "medicine",
        "demand_class",
        "model",
        "mase",
        "wape",
        "p90_coverage",
        "beats_naive",
    }


def test_endpoints_before_any_run(client: TestClient, db_session: Session) -> None:
    synth.build_network(db_session, 4, 2, 60, seed=1)
    seed_demo_users(db_session)
    db_session.commit()
    h = login(client, "admin@medrelay.demo")
    assert client.get("/api/v1/risks", headers=h).json() == []
    assert client.get("/api/v1/expiry", headers=h).json()["items"] == []
    assert client.get("/api/v1/models/metrics", headers=h).json()["n_series"] == 0
