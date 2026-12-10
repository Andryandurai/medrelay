"""Daily briefing, Command Centre dashboard KPIs and the audit-log endpoint."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ExpiryRisk, StockoutRisk, TransferProposal
from app.engines.explain import build_briefing
from app.tests.conftest import login
from app.tests.insights.world import RUN, build_world

RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def test_briefing_top5_sorted_by_severity(db_session: Session) -> None:
    build_world(db_session)
    for lang in ("en", "ta"):
        b = build_briefing(db_session, lang)
        items = b["items"]
        assert 0 < len(items) <= 5 and b["method"] == "TEMPLATE" and b["headline"]
        ranks = [RANK[i["severity"]] for i in items]
        assert ranks == sorted(ranks)
        assert [i["rank"] for i in items] == list(range(1, len(items) + 1))
        assert all(
            i["action"]["type"] in {"OPEN_PROPOSAL", "OPEN_RISK", "OPEN_EXPIRY", "OPEN_PROCUREMENT"} for i in items
        )
        assert all(i["title"] and i["text"] for i in items)
    b = build_briefing(db_session, "en")
    # the critical risk at facility A has a proposed transfer -> its action opens the proposal
    assert b["items"][0]["severity"] == "CRITICAL"
    assert "2 critical" in b["headline"]


def test_briefing_endpoint_rbac(client: TestClient, db_session: Session) -> None:
    build_world(db_session)
    assert client.get("/api/v1/briefing", headers=login(client, "officer@medrelay.demo")).status_code == 200
    assert client.get("/api/v1/briefing?lang=ta", headers=login(client, "auditor@medrelay.demo")).status_code == 200
    assert client.get("/api/v1/briefing", headers=login(client, "pharmacist.a@medrelay.demo")).status_code == 403


def test_briefing_without_runs(db_session: Session) -> None:
    b = build_briefing(db_session, "en")
    assert b["items"] == [] and b["run_id"] is None and b["headline"]


def test_dashboard_kpis_match_fixture(client: TestClient, db_session: Session) -> None:
    build_world(db_session)
    risks = list(db_session.scalars(select(StockoutRisk).where(StockoutRisk.run_id == RUN)))
    exp = [e for e in db_session.scalars(select(ExpiryRisk).where(ExpiryRisk.run_id == RUN)) if e.days_to_expiry <= 30]
    props = list(db_session.scalars(select(TransferProposal)))
    expected = {
        "facilities_at_risk": len({r.facility_id for r in risks if r.level in ("CRITICAL", "HIGH")}),
        "critical_medicines": sum(1 for r in risks if r.level == "CRITICAL"),
        "expiry_value_30d_inr": round(sum(e.value_at_risk_inr for e in exp), 2),
        "units_at_risk_30d": sum(e.units_at_risk for e in exp),
        "pending_approvals": sum(1 for p in props if p.status == "PROPOSED"),
        "in_transit": sum(1 for p in props if p.status in ("DISPATCHED", "IN_TRANSIT")),
    }
    r = client.get("/api/v1/dashboard/summary", headers=login(client, "officer@medrelay.demo"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kpis"] == expected
    assert body["run_id"] == RUN and body["sim_date"] == "2026-06-01"
    kinds = {a["kind"] for a in body["activity"]}
    assert kinds == {"ENGINE", "AUDIT"}
    assert any("Dr. Kavya Raman" in a["text"] or "System" in a["text"] for a in body["activity"])
    # pharmacist A: pending approvals scoped to proposals touching facility A
    w_a = client.get("/api/v1/dashboard/summary", headers=login(client, "pharmacist.a@medrelay.demo")).json()
    assert w_a["kpis"]["pending_approvals"] == 1 and w_a["kpis"]["facilities_at_risk"] == 1


def test_audit_rbac_and_filters(client: TestClient, db_session: Session) -> None:
    build_world(db_session)
    for email in ("auditor@medrelay.demo", "admin@medrelay.demo"):
        r = client.get("/api/v1/audit", headers=login(client, email))
        assert r.status_code == 200
        rows = r.json()
        assert len(rows) == 2 and {"user_name", "action", "entity", "before", "after"} <= set(rows[0])
    h = login(client, "auditor@medrelay.demo")
    rows = client.get("/api/v1/audit?entity=transfer_proposal", headers=h).json()
    assert len(rows) == 1 and rows[0]["user_name"] == "Dr. Kavya Raman"
    assert client.get("/api/v1/audit", headers=login(client, "pharmacist.a@medrelay.demo")).status_code == 403
    assert client.get("/api/v1/audit", headers=login(client, "officer@medrelay.demo")).status_code == 403
