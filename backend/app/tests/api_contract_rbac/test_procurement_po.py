"""Purchase orders through the API: create, error branches, list and PDF, and the pharmacist scope on POs
(a pharmacist sees a PO only if it has a line for their own facility; otherwise the PDF is a 404)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.models import PurchaseSuggestion
from app.db.session import SessionLocal
from app.engines.pipeline import latest_run_id
from app.tests.api_contract_rbac.conftest import API, SeedIds, headers


def test_purchase_order_flow_and_scope(
    app_client: TestClient, tokens: dict[str, str], seed_ids: SeedIds, fresh_db: Path
) -> None:
    with SessionLocal() as s:
        run = latest_run_id(s)
        sug = {
            f: [
                x.id
                for x in s.scalars(
                    select(PurchaseSuggestion)
                    .where(
                        PurchaseSuggestion.run_id == run,
                        PurchaseSuggestion.facility_id == seed_ids.fac[f],
                        PurchaseSuggestion.qty > 0,
                        PurchaseSuggestion.status == "SUGGESTED",
                    )
                    .order_by(PurchaseSuggestion.id)
                )
            ]
            for f in ("A", "C")
        }
    assert sug["A"] and sug["C"], sug
    officer, ph_a = headers(tokens, "officer"), headers(tokens, "pharmacist_a")

    # error branches first (nothing is created)
    assert app_client.post(f"{API}/procurement/po", json={"suggestion_ids": []}, headers=officer).status_code == 422
    assert (
        app_client.post(f"{API}/procurement/po", json={"suggestion_ids": [999_999]}, headers=officer).status_code == 404
    )
    r = app_client.post(
        f"{API}/procurement/po", json={"suggestion_ids": sug["C"][:1], "budget_inr": 0.01}, headers=officer
    )
    assert r.status_code == 409 and "budget" in r.json()["detail"].lower()
    assert app_client.get(f"{API}/procurement/pos", headers=officer).json() == []

    # a PO for Facility C only: the officer sees it, pharmacist A does not
    r = app_client.post(f"{API}/procurement/po", json={"suggestion_ids": sug["C"][:1]}, headers=officer)
    assert r.status_code == 200, r.text
    po_c = r.json()
    assert po_c["po_number"] and po_c["total_inr"] > 0 and po_c["lines"]
    assert {ln["facility"]["id"] for ln in po_c["lines"]} == {seed_ids.fac["C"]}
    again = app_client.post(f"{API}/procurement/po", json={"suggestion_ids": sug["C"][:1]}, headers=officer)
    assert again.status_code == 409  # already in a purchase order
    pdf = app_client.get(f"{API}/procurement/po/{po_c['id']}.pdf", headers=officer)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert app_client.get(f"{API}/procurement/po/{po_c['id']}.pdf", headers=ph_a).status_code == 404
    assert po_c["id"] not in {p["id"] for p in app_client.get(f"{API}/procurement/pos", headers=ph_a).json()}

    # a PO with a line for Facility A is visible to pharmacist A
    r = app_client.post(f"{API}/procurement/po", json={"suggestion_ids": sug["A"][:1]}, headers=officer)
    assert r.status_code == 200, r.text
    po_a = r.json()
    assert po_a["id"] in {p["id"] for p in app_client.get(f"{API}/procurement/pos", headers=ph_a).json()}
    assert app_client.get(f"{API}/procurement/po/{po_a['id']}.pdf", headers=ph_a).status_code == 200
    items = app_client.get(f"{API}/procurement/suggestions", headers=officer).json()["items"]
    in_po = {i["id"] for i in items if i["status"] == "IN_PO"}
    assert set(sug["C"][:1]) | set(sug["A"][:1]) <= in_po
    audit = app_client.get(f"{API}/audit", headers=headers(tokens, "auditor")).json()
    assert sum(1 for a in audit if "po" in a["action"].lower() or a["entity"] == "purchase_order") >= 2
