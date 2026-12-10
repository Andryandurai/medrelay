"""Adversarial review of the model-quality endpoints: a pharmacist's aggregates use only their own facility."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.demo_accounts import seed_demo_users
from app.engines.pipeline import run_pipeline
from app.tests.conftest import login
from app.tests.forecast_risk_expiry import synth


@pytest.fixture
def net(db_session: Session) -> dict:
    facs, meds = synth.build_network(db_session, 4, 4, 200, seed=5)
    seed_demo_users(db_session)
    db_session.commit()
    run = run_pipeline(db_session, trigger="seed", only=["validate", "forecast", "spikes"])
    assert run.status == "OK", run.steps
    by_label = {f.scenario_label: f for f in facs if f.scenario_label}
    return {"meds": meds, "A": by_label["A"], "B": by_label["B"]}


def test_pharmacist_aggregates_equal_own_facility_rows_only(client: TestClient, net: dict) -> None:
    a, med = net["A"], net["meds"][2]
    officer = login(client, "officer@medrelay.demo")
    items = client.get("/api/v1/models/eval?limit=1000", headers=officer).json()["items"]
    own = [i for i in items if i["facility"]["id"] == a.id]
    assert 0 < len(own) < len(items)
    h = login(client, "pharmacist.a@medrelay.demo")
    m = client.get("/api/v1/models/metrics", headers=h).json()
    live = [i for i in own if i["selected_model"] != "zero"]
    expect = round(sum(i["metrics"]["pinball_mean"] for i in live) / len(live), 4)
    assert m["mean_pinball"] == expect  # recomputed over facility A only, not the network
    assert m["selection_eval"]["n_series"] == m["fva"]["n"] == len(live)
    # by_lead pools exactly the own live series' backtest days (recomputed here from /models/backtest)
    hits: dict[int, list[int]] = {}
    for i in live:
        for f in client.get(f"/api/v1/models/backtest/{a.id}/{i['medicine']['id']}", headers=h).json()["folds"]:
            for j, (y, hi) in enumerate(zip(f["actual"], f["p90"], strict=True)):
                hits.setdefault(j + 1, []).append(int(y <= hi + 1e-9))
    assert [x["p90"] for x in m["calibration"]["by_lead"]] == [round(sum(v) / len(v), 4) for _, v in
                                                                sorted(hits.items())]
    assert all(len(v) == 4 * len(live) for v in hits.values())
    # a medicine filter without facility_id stays pinned to the pharmacist's facility
    one = client.get(f"/api/v1/models/eval?medicine_id={med.id}", headers=h).json()
    assert one["total"] == 1 and one["items"][0]["facility"]["id"] == a.id
    assert client.get(f"/api/v1/models/eval?facility_id={net['B'].id}&medicine_id={med.id}",
                      headers=h).status_code == 403
