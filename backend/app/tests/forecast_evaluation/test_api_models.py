"""Model-quality endpoints: /models/metrics (additive keys), /models/backtest, /models/eval; RBAC scope."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.demo_accounts import seed_demo_users
from app.db.models import ForecastEval
from app.engines.forecast import CANDIDATES, POLICIES
from app.engines.pipeline import run_pipeline
from app.tests.conftest import login
from app.tests.forecast_risk_expiry import synth

CAL_KEYS = {"q", "nominal", "observed_before", "observed_after", "mid_before", "mid_after", "adjusted"}
METRIC_KEYS = {
    "pinball_p10",
    "pinball_p50",
    "pinball_p90",
    "crps",
    "coverage_p10",
    "coverage_p50",
    "coverage_p90",
    "mase",
    "fva_pct",
}


@pytest.fixture
def net(db_session: Session) -> dict:
    facs, meds = synth.build_network(db_session, 4, 4, 200, seed=3)
    seed_demo_users(db_session)
    db_session.commit()
    run = run_pipeline(db_session, trigger="seed", only=["validate", "forecast", "spikes"])
    assert run.status == "OK", run.steps
    by_label = {f.scenario_label: f for f in facs if f.scenario_label}
    return {"facs": facs, "meds": meds, "A": by_label["A"], "B": by_label["B"], "run": run}


def test_one_eval_row_per_series_per_run(db_session: Session, net: dict) -> None:
    rows = list(db_session.scalars(select(ForecastEval).where(ForecastEval.run_id == net["run"].id)))
    assert len(rows) == 16  # 3 facilities x 4 + warehouse x 4
    for r in rows:
        assert len(r.candidates) == len(CANDIDATES) and sum(c["selected"] for c in r.candidates) <= 1
        assert len(r.details["folds"]) == 4 and all(len(f["actual"]) == 14 for f in r.details["folds"])
    steps = {s["name"]: s for s in net["run"].steps}
    assert steps["forecast"]["summary"]["eval_rows"] == 16
    assert set(steps["forecast"]["summary"]["eval"]["nested_scaled_pinball"]) == set(POLICIES)


def test_metrics_extended_additively(client: TestClient, net: dict) -> None:
    h = login(client, "officer@medrelay.demo")
    m = client.get("/api/v1/models/metrics", headers=h).json()
    assert {"calibration", "mean_pinball", "mean_crps", "fva", "model_selection", "selection_eval"} <= set(m)
    assert [c["q"] for c in m["calibration"]["overall"]] == [0.1, 0.5, 0.9]
    assert all(set(c) == CAL_KEYS for c in m["calibration"]["overall"])
    assert set(m["calibration"]["by_class"]) <= {"SMOOTH", "ERRATIC", "INTERMITTENT", "LUMPY"}
    lead = m["calibration"]["by_lead"]
    assert [x["lead"] for x in lead] == list(range(1, 15)) and all(0 <= x["p10"] <= x["p90"] <= 1 for x in lead)
    summ = next(s for s in net["run"].steps if s["name"] == "forecast")["summary"]["eval"]
    assert summ["coverage_by_lead"] == lead  # API (from stored folds) == engine (in memory)
    assert m["mean_pinball"] > 0 and m["mean_crps"] > 0
    assert set(m["fva"]) >= {"median", "share_positive", "share_significant", "share_naive_significant"}
    assert 0 <= m["fva"]["share_positive"] <= 1 and 0 <= m["fva"]["share_significant"] <= m["fva"]["share_positive"]
    assert sum(m["model_selection"].values()) == m["n_series"] == 16
    assert set(m["selection_eval"]["nested_scaled_pinball"]) == set(POLICIES)
    assert {"pinball_mean", "crps", "fva_pct"} <= set(m["series"][0])
    # spike_eval passes through every key of the spikes step summary
    spikes = next(s for s in net["run"].steps if s["name"] == "spikes")["summary"]
    assert set(m["spike_eval"]) >= set(spikes) | {"precision", "recall", "n_events", "n_signals"}


def test_backtest_shape(client: TestClient, net: dict) -> None:
    h = login(client, "admin@medrelay.demo")
    a, med = net["A"], net["meds"][0]
    b = client.get(f"/api/v1/models/backtest/{a.id}/{med.id}", headers=h)
    assert b.status_code == 200, b.text
    out = b.json()
    assert out["facility"]["id"] == a.id and out["medicine"]["id"] == med.id
    assert out["selected_model"] in (*CANDIDATES, "zero")
    assert len(out["folds"]) == 4
    for f in out["folds"]:
        assert {"origin", "dates", "actual", "p10", "p50", "p90", "naive"} == set(f)
        n = len(f["dates"])
        assert n == 14 and all(len(f[k]) == n for k in ("actual", "p10", "p50", "p90", "naive"))
        assert f["dates"][0] == f["origin"]
        assert all(lo <= mid + 1e-9 <= hi + 2e-9 for lo, mid, hi in zip(f["p10"], f["p50"], f["p90"], strict=True))
    folds = out["folds"]
    assert all(folds[i]["dates"][-1] < folds[i + 1]["origin"] for i in range(3))  # non-overlapping, in order
    assert METRIC_KEYS <= set(out["metrics"])
    assert len(out["candidates"]) == len(CANDIDATES)
    assert set(out["dm_vs_naive"]) == {"stat", "p_value"} and 0 <= out["dm_vs_naive"]["p_value"] <= 1
    assert client.get(f"/api/v1/models/backtest/{a.id}/99999", headers=h).status_code == 404


def test_eval_rows_filters_and_limit(client: TestClient, net: dict) -> None:
    h = login(client, "auditor@medrelay.demo")
    allr = client.get("/api/v1/models/eval", headers=h).json()
    assert allr["total"] == 16 and len(allr["items"]) == 16
    it = allr["items"][0]
    assert {"facility", "medicine", "selected_model", "selected_model_name", "metrics", "candidates"} <= set(it)
    assert "folds" not in it  # folds only via /models/backtest
    med = net["meds"][1]
    one = client.get(f"/api/v1/models/eval?medicine_id={med.id}&limit=2", headers=h).json()
    assert one["total"] == 4 and len(one["items"]) == 2
    assert all(i["medicine"]["id"] == med.id for i in one["items"])


def test_pharmacist_scope_and_auth(client: TestClient, net: dict) -> None:
    a, b, med = net["A"], net["B"], net["meds"][0]
    for path in ("/api/v1/models/eval", f"/api/v1/models/backtest/{a.id}/{med.id}"):
        assert client.get(path).status_code == 401
    h = login(client, "pharmacist.a@medrelay.demo")
    assert client.get(f"/api/v1/models/backtest/{a.id}/{med.id}", headers=h).status_code == 200
    assert client.get(f"/api/v1/models/backtest/{b.id}/{med.id}", headers=h).status_code == 403
    assert client.get(f"/api/v1/models/eval?facility_id={b.id}", headers=h).status_code == 403
    own = client.get("/api/v1/models/eval", headers=h).json()
    assert own["total"] == 4 and {i["facility"]["id"] for i in own["items"]} == {a.id}
    m = client.get("/api/v1/models/metrics", headers=h).json()
    assert m["n_series"] == 4 and sum(m["model_selection"].values()) == 4


def test_endpoints_before_any_run(client: TestClient, db_session: Session) -> None:
    synth.build_network(db_session, 4, 2, 60, seed=1)
    seed_demo_users(db_session)
    db_session.commit()
    h = login(client, "admin@medrelay.demo")
    m = client.get("/api/v1/models/metrics", headers=h).json()
    assert m["n_series"] == 0 and m["mean_pinball"] is None and m["calibration"]["overall"][0]["observed_after"] is None
    assert client.get("/api/v1/models/eval", headers=h).json() == {"run_id": None, "total": 0, "items": []}
    assert client.get("/api/v1/models/backtest/1/1", headers=h).status_code == 404
