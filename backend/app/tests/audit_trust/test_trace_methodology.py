"""Provenance (/trace) and live methodology (/methodology) on the real seed: shapes, numbers, scope."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.trace import LINEAGE
from app.db.models import (
    AuditChain,
    AuditLog,
    ConsumptionDaily,
    EngineRun,
    ExpiryRisk,
    ForecastMetric,
    PurchaseSuggestion,
    StockoutRisk,
    TransferProposal,
    User,
)
from app.engines.common import get_sim_state
from app.tests.conftest import login


def _ids(s: Session) -> dict[str, str]:
    run = get_sim_state(s).latest_run_id
    risk = s.scalars(
        select(StockoutRisk)
        .where(StockoutRisk.run_id == run, StockoutRisk.level == "CRITICAL")
        .order_by(StockoutRisk.id)
    ).first()
    prop = s.scalars(
        select(TransferProposal).where(TransferProposal.status == "PROPOSED").order_by(TransferProposal.id)
    ).first()
    exp = s.scalars(select(ExpiryRisk).where(ExpiryRisk.run_id == run).order_by(ExpiryRisk.id)).first()
    sug = s.scalars(
        select(PurchaseSuggestion).where(PurchaseSuggestion.run_id == run).order_by(PurchaseSuggestion.id)
    ).first()
    return {
        "risk": str(risk.id),
        "proposal": str(prop.id),
        "expiry": str(exp.id),
        "suggestion": str(sug.id),
        "forecast": f"{risk.facility_id}:{risk.medicine_id}",
    }


def test_trace_every_subject_type(tclient: TestClient, tdb: Session) -> None:
    ha = login(tclient, "officer@medrelay.demo")
    latest = get_sim_state(tdb).latest_run_id
    for st, sid in _ids(tdb).items():
        r = tclient.get(f"/api/v1/trace/{st}/{sid}", headers=ha)
        assert r.status_code == 200, (st, r.text)
        body = r.json()
        assert {"subject", "run", "inputs", "lineage", "explanation_method"} <= set(body)
        assert body["subject"]["type"] == st and body["subject"]["medicine"]["id"]
        assert body["run"]["id"] == latest and body["run"]["is_latest"] is True
        assert [s["name"] for s in body["run"]["steps"]][:3] == ["validate", "forecast", "risk"]
        assert [x["step"] for x in body["lineage"]] == LINEAGE[st]
        assert all(x["status"] == "ok" for x in body["lineage"])
        series = body["inputs"]["series"]
        assert series and series[0]["forecast"]["model"] in ("Holt-Winters weekly", "Croston-SBA", "TSB")
        hist = series[0]["history"]
        assert hist["observed_days"] + hist["missing_days"] == hist["window"]["days"] == 180
        assert body["inputs"]["params_source"].startswith("current settings")
        if st == "proposal":
            assert {x["role"] for x in series} == {"receiver", "donor"}
            assert body["subject"]["values"]["constraint_checks"]["total"] >= 1
        if st == "risk":
            assert body["inputs"]["params"]["mc_paths"] == 1000 and body["inputs"]["risk_horizons_days"] == [7, 14, 30]
            assert series[0]["rng_stream"].startswith("sha256(SIM_SEED|")
            sc = series[0]["stock_check"]
            assert sc["on_hand_at_run"] == body["subject"]["values"]["on_hand"] and sc["changed_since_run"] is False
            assert body["explanation_method"]["method"] == "TEMPLATE"


def test_trace_numbers_match_the_tables(tclient: TestClient, tdb: Session) -> None:
    ids = _ids(tdb)
    risk = tdb.get(StockoutRisk, int(ids["risk"]))
    m = tdb.get(ForecastMetric, (risk.run_id, risk.facility_id, risk.medicine_id))
    body = tclient.get(f"/api/v1/trace/risk/{risk.id}", headers=login(tclient, "admin@medrelay.demo")).json()
    v = body["subject"]["values"]
    assert (v["p_stockout_7d"], v["on_hand"], v["level"]) == (risk.p_stockout_7d, risk.on_hand, risk.level)
    f = body["inputs"]["series"][0]["forecast"]
    assert (f["demand_class"], f["mean_daily"], f["backtest"]["mase"]) == (m.demand_class, m.mean_daily, m.mase)
    total = int(
        tdb.scalar(
            select(func.coalesce(func.sum(ConsumptionDaily.qty_issued), 0)).where(
                ConsumptionDaily.facility_id == risk.facility_id,
                ConsumptionDaily.medicine_id == risk.medicine_id,
                ConsumptionDaily.date >= body["inputs"]["series"][0]["history"]["window"]["from"],
            )
        )
        or 0
    )
    assert body["inputs"]["series"][0]["history"]["total_issued"] == total


def test_trace_reconstructs_params_after_a_settings_change(tclient: TestClient, tdb: Session) -> None:
    ha = login(tclient, "admin@medrelay.demo")
    rid = _ids(tdb)["risk"]
    assert tclient.put("/api/v1/settings", json={"mc_paths": 400}, headers=ha).status_code == 200
    body = tclient.get(f"/api/v1/trace/risk/{rid}", headers=ha).json()
    assert body["inputs"]["params"]["mc_paths"] == 1000  # the value the run actually used
    assert "mc_paths" in body["inputs"]["params_changed_since_run"]
    assert body["inputs"]["params_source"].startswith("reconstructed from audit row")


def test_trace_scope_and_errors(tclient: TestClient, tdb: Session) -> None:
    hp = login(tclient, "pharmacist.a@medrelay.demo")
    own = tdb.scalars(select(User).where(User.email == "pharmacist.a@medrelay.demo")).one().facility_id
    run = get_sim_state(tdb).latest_run_id
    mine = tdb.scalars(select(StockoutRisk).where(StockoutRisk.run_id == run, StockoutRisk.facility_id == own)).first()
    other = tdb.scalars(select(StockoutRisk).where(StockoutRisk.run_id == run, StockoutRisk.facility_id != own)).first()
    assert tclient.get(f"/api/v1/trace/risk/{mine.id}", headers=hp).status_code == 200
    assert tclient.get(f"/api/v1/trace/risk/{other.id}", headers=hp).status_code == 404
    assert tclient.get(f"/api/v1/trace/forecast/{other.facility_id}:{other.medicine_id}", headers=hp).status_code == 404
    assert tclient.get(f"/api/v1/trace/forecast/{mine.facility_id}:{mine.medicine_id}", headers=hp).status_code == 200
    prop = tdb.scalars(
        select(TransferProposal).where(
            (TransferProposal.from_facility_id == own) | (TransferProposal.to_facility_id == own)
        )
    ).first()
    if prop is not None:
        assert tclient.get(f"/api/v1/trace/proposal/{prop.id}", headers=hp).status_code == 200
    ha = login(tclient, "auditor@medrelay.demo")
    for path in (
        "/trace/nope/1",
        "/trace/risk/999999",
        "/trace/risk/abc",
        "/trace/forecast/abc",
        "/trace/forecast/1:999999",
        f"/trace/risk/{2**70}",
    ):
        assert tclient.get("/api/v1" + path, headers=ha).status_code == 404, path
    assert tclient.get(f"/api/v1/trace/risk/{mine.id}").status_code == 401


def test_methodology_is_live_and_consistent(tclient: TestClient, tdb: Session) -> None:
    for email in (
        "admin@medrelay.demo",
        "officer@medrelay.demo",
        "pharmacist.a@medrelay.demo",
        "warehouse@medrelay.demo",
        "auditor@medrelay.demo",
    ):
        assert tclient.get("/api/v1/methodology", headers=login(tclient, email)).status_code == 200
    assert tclient.get("/api/v1/methodology").status_code == 401
    body = tclient.get("/api/v1/methodology", headers=login(tclient, "auditor@medrelay.demo")).json()
    run_id = get_sim_state(tdb).latest_run_id
    run = tdb.get(EngineRun, run_id)
    assert body["run"]["id"] == run_id
    eng = {e["key"]: e for e in body["engines"]}
    assert list(eng) == [
        "forecasting",
        "risk",
        "expiry",
        "optimisation",
        "procurement",
        "signals",
        "explanations",
        "impact",
        "governance",
    ]
    for e in eng.values():
        assert e["formulas"] and e["technique"] and "live" in e
    n_series = tdb.scalar(select(func.count()).select_from(ForecastMetric).where(ForecastMetric.run_id == run_id))
    assert eng["forecasting"]["live"]["series"] == n_series
    assert sum(sum(v.values()) for v in eng["forecasting"]["live"]["class_by_model"].values()) == n_series
    n_risk = tdb.scalar(select(func.count()).select_from(StockoutRisk).where(StockoutRisk.run_id == run_id))
    assert sum(eng["risk"]["live"]["levels"].values()) == n_risk
    steps = {s["name"]: s for s in run.steps}
    assert eng["optimisation"]["live"]["proposals"] == steps["optimise"]["summary"]["proposals"]
    gb = steps["optimise"]["summary"].get("greedy_baseline")
    if gb:
        assert eng["optimisation"]["live"]["cp_sat_vs_greedy"] == gb
    assert body["data"]["consumption_rows"] == tdb.scalar(select(func.count()).select_from(ConsumptionDaily))
    gov = eng["governance"]["live"]
    assert gov["audit_rows"] == tdb.scalar(select(func.count()).select_from(AuditLog))
    assert gov["chain_entries"] == tdb.scalar(select(func.count()).select_from(AuditChain))
    assert body["references"] and all(g["items"] for g in body["references"])
