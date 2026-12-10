"""Redistribution and procurement endpoints: shapes, RBAC, scope, PDFs."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.db.models import TransferProposal
from app.engines import procurement as proc
from app.engines import redistribute as rd
from app.tests.conftest import login
from app.tests.redistribution_procurement import scenario


@pytest.fixture
def sc(db_session):
    s = scenario.build(db_session)
    ctx = s.ctx(db_session)
    rd.run_step(ctx)
    proc.run_step(ctx)
    db_session.commit()
    return s


def _pid(db_session, sc, med, src, dst) -> int:
    return db_session.scalars(
        select(TransferProposal.id).where(
            TransferProposal.medicine_id == sc.med[med].id,
            TransferProposal.from_facility_id == sc.fac[src].id,
            TransferProposal.to_facility_id == sc.fac[dst].id,
        )
    ).first()


ADMIN, OFFICER, AUDITOR = "admin@medrelay.demo", "officer@medrelay.demo", "auditor@medrelay.demo"
PH_A, PH_B = "pharmacist.a@medrelay.demo", "pharmacist.b@medrelay.demo"


def test_list_and_get_shape(client, db_session, sc) -> None:
    h = login(client, OFFICER)
    r = client.get("/api/v1/proposals?status=PROPOSED", headers=h)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) >= 3
    p = rows[0]
    for key in (
        "id",
        "run_id",
        "medicine",
        "from_facility",
        "to_facility",
        "batch",
        "qty",
        "packs",
        "status",
        "score",
        "value_inr",
        "waste_avoided_inr",
        "shortfall_covered_units",
        "distance_km",
        "travel_minutes",
        "constraint_checks",
        "all_passed",
        "solver",
        "source",
        "receiver_level",
        "requires_admin",
        "created_by_name",
        "approved_by_name",
        "reason",
        "created_sim_date",
        "eta_sim_date",
        "received_qty",
        "mismatch",
        "allowed_actions",
    ):
        assert key in p, key
    assert {"lat", "lon", "label"} <= set(p["from_facility"])
    assert p["receiver_level"] == "CRITICAL"  # critical receivers first
    assert set(p["allowed_actions"]) == {"approve", "reject", "edit"}
    pid = _pid(db_session, sc, "X", "B", "A")
    one = client.get(f"/api/v1/proposals/{pid}", headers=h).json()
    assert one["medicine"]["display_name"].startswith("Medicine X") and one["batch"]["lot_no"] == "LOT-XB"
    chk = client.get(f"/api/v1/proposals/{pid}/check?qty=1000", headers=h).json()
    assert chk["all_passed"] is False and len(chk["checks"]) == 7
    assert client.get("/api/v1/proposals/999999", headers=h).status_code == 404


def test_rbac(client, db_session, sc) -> None:
    pid = _pid(db_session, sc, "X", "B", "A")
    assert client.post(f"/api/v1/proposals/{pid}/approve", headers=login(client, PH_A)).status_code == 403
    assert client.patch(f"/api/v1/proposals/{pid}", json={"qty": 12}, headers=login(client, AUDITOR)).status_code == 403
    assert client.post(f"/api/v1/proposals/{pid}/approve").status_code == 401
    p = db_session.get(TransferProposal, pid)
    p.value_inr = 75000.0  # simulated value above the officer threshold
    db_session.commit()
    h_off = login(client, OFFICER)
    r = client.get(f"/api/v1/proposals/{pid}", headers=h_off).json()
    assert r["requires_admin"] is True and "approve" not in r["allowed_actions"]
    assert client.post(f"/api/v1/proposals/{pid}/approve", headers=h_off).status_code == 403
    r = client.post(f"/api/v1/proposals/{pid}/approve", headers=login(client, ADMIN))
    assert r.status_code == 200 and r.json()["status"] == "APPROVED"
    assert r.json()["approved_by_name"]
    assert client.post(f"/api/v1/proposals/{pid}/approve", headers=login(client, ADMIN)).status_code == 409


def test_pharmacist_scope_and_request(client, db_session, sc) -> None:
    h = login(client, PH_A)
    a_id = sc.fac["A"].id
    rows = client.get("/api/v1/proposals", headers=h).json()
    assert rows and all(a_id in (r["from_facility"]["id"], r["to_facility"]["id"]) for r in rows)
    other = _pid(db_session, sc, "Z", "C", "B")
    assert client.get(f"/api/v1/proposals/{other}", headers=h).status_code == 404
    body = {
        "medicine_id": sc.med["Z"].id,
        "from_facility_id": sc.fac["C"].id,
        "to_facility_id": sc.fac["B"].id,
        "qty": 5,
    }
    assert client.post("/api/v1/proposals", json=body, headers=h).status_code == 403
    body["to_facility_id"] = a_id
    r = client.post("/api/v1/proposals", json=body, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["source"] == "USER" and r.json()["created_by_name"]


def test_transfer_flow_via_api(client, db_session, sc) -> None:
    pid = _pid(db_session, sc, "Y", "A", "B")
    h_off = login(client, OFFICER)
    r = client.patch(f"/api/v1/proposals/{pid}", json={"qty": 30}, headers=h_off)
    assert r.status_code == 200 and r.json()["qty"] == 30
    assert client.patch(f"/api/v1/proposals/{pid}", json={"qty": 5000}, headers=h_off).status_code == 409
    assert client.post(f"/api/v1/proposals/{pid}/approve", headers=h_off).status_code == 200
    h_a, h_b = login(client, PH_A), login(client, PH_B)
    assert client.post(f"/api/v1/transfers/{pid}/dispatch", headers=h_b).status_code == 403  # B is the receiver
    tr = client.get("/api/v1/transfers", headers=h_a).json()
    assert [t["id"] for t in tr] == [pid] and tr[0]["allowed_actions"] == ["dispatch"]
    r = client.post(f"/api/v1/transfers/{pid}/dispatch", headers=h_a)
    assert r.status_code == 200 and r.json()["status"] == "IN_TRANSIT"
    assert client.post(f"/api/v1/transfers/{pid}/receive", json={}, headers=h_a).status_code == 403
    r = client.post(f"/api/v1/transfers/{pid}/receive", json={"received_qty": 30}, headers=h_b)
    assert r.status_code == 200 and r.json()["status"] == "CLOSED" and r.json()["received_qty"] == 30
    rej = _pid(db_session, sc, "Z", "C", "B")
    assert client.post(f"/api/v1/proposals/{rej}/reject", json={"reason": ""}, headers=h_off).status_code == 422
    r = client.post(f"/api/v1/proposals/{rej}/reject", json={"reason": "duplicate"}, headers=h_off)
    assert r.status_code == 200 and r.json()["status"] == "REJECTED"
    db_session.expire_all()
    assert scenario.ledger_reconciles(db_session) == []


def test_pdfs(client, db_session, sc) -> None:
    h = login(client, OFFICER)
    pid = _pid(db_session, sc, "X", "B", "A")
    r = client.get(f"/api/v1/transfers/{pid}/note.pdf", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    sug = client.get("/api/v1/procurement/suggestions", headers=h).json()
    ids = [i["id"] for i in sug["items"]][:2]
    assert ids
    po = client.post("/api/v1/procurement/po", json={"suggestion_ids": ids}, headers=h)
    assert po.status_code == 200, po.text
    r = client.get(po.json()["pdf_url"], headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert client.get("/api/v1/procurement/po/9999.pdf", headers=h).status_code == 404


def test_procurement_endpoints(client, db_session, sc) -> None:
    h = login(client, OFFICER)
    r = client.get("/api/v1/procurement/suggestions?budget_inr=0", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["budget_inr"] == 0 and body["funded_inr"] == 0
    assert body["unfunded_inr"] == pytest.approx(body["total_required_inr"])
    for it in body["items"]:
        for key in (
            "facility",
            "medicine",
            "qty",
            "packs",
            "reorder_point",
            "max_level",
            "safety_stock",
            "projected_position",
            "mean_daily",
            "lead_time_days",
            "value_inr",
            "priority",
            "abc_class",
            "risk_level",
            "transfer_covered_qty",
            "budget_ok",
            "status",
        ):
            assert key in it
    assert (
        client.post("/api/v1/procurement/po", json={"suggestion_ids": [1]}, headers=login(client, AUDITOR)).status_code
        == 403
    )
    assert client.get("/api/v1/procurement/pos", headers=h).json() == []
