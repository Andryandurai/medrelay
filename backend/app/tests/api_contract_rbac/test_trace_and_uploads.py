"""Trace (every subject type, redaction for pharmacists) and the CSV upload round trip through the API.

Upload path: download a template -> upload it back -> VALIDATED with no errors -> apply -> visible in history
and detail; applying twice -> 409; an oversize file -> 413; a pharmacist's template contains only their facility.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.models import ExpiryRisk, Facility, PurchaseSuggestion
from app.db.session import SessionLocal
from app.engines.pipeline import latest_run_id
from app.services import uploads as upl
from app.tests.api_contract_rbac.conftest import API, SeedIds, headers, must


def test_trace_every_subject_type(app_client: TestClient, tokens: dict[str, str], seed_ids: SeedIds,
                                  fresh_db: Path) -> None:
    with SessionLocal() as s:
        run = latest_run_id(s)
        expiry_id = s.scalars(select(ExpiryRisk.id).where(ExpiryRisk.run_id == run)).first()
        suggestion_id = s.scalars(select(PurchaseSuggestion.id).where(PurchaseSuggestion.run_id == run)).first()
    subjects = {"risk": seed_ids.risk_x["A"], "proposal": seed_ids.p_x_ba, "expiry": expiry_id,
                "suggestion": suggestion_id, "forecast": f"{seed_ids.fac['A']}:{seed_ids.med['X']}"}
    h = headers(tokens, "admin")
    for kind, sid in subjects.items():
        assert sid is not None, kind
        r = app_client.get(f"{API}/trace/{kind}/{sid}", headers=h)
        assert r.status_code == 200, (kind, r.text[:300])
        body = r.json()
        assert body and isinstance(body, dict), kind
    # a pharmacist of the receiving facility sees the proposal, but the donor's stock and history are redacted
    r = app_client.get(f"{API}/trace/proposal/{seed_ids.p_x_ba}", headers=headers(tokens, "pharmacist_a"))
    assert r.status_code == 200
    text = r.text
    assert '"redacted":true' in text.replace(" ", "") and '"redacted":false' in text.replace(" ", "")


def _rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def test_upload_round_trip_and_errors(app_client: TestClient, tokens: dict[str, str], seed_ids: SeedIds,
                                      fresh_db: Path) -> None:
    admin, auditor = headers(tokens, "admin"), headers(tokens, "auditor")
    for kind in upl.KINDS:
        t = app_client.get(f"{API}/uploads/templates/{kind}", headers=admin)
        assert t.status_code == 200 and t.headers["content-type"].startswith("text/csv")
        assert list(_rows(t.text)[0]) == upl.COLUMNS[kind]
    # a pharmacist's template only shows their own facility
    with SessionLocal() as s:
        code_a = must(s.get(Facility, seed_ids.fac["A"])).code
    t = app_client.get(f"{API}/uploads/templates/stock_count", headers=headers(tokens, "pharmacist_a"))
    assert t.status_code == 200 and {r["facility_code"] for r in _rows(t.text)} <= {code_a}

    tpl = app_client.get(f"{API}/uploads/templates/stock_count", headers=admin).text
    r = app_client.post(f"{API}/uploads/stock_count", headers=admin,
                        files={"file": ("count.csv", tpl.encode("utf-8"), "text/csv")})
    assert r.status_code == 200, r.text
    up = r.json()
    assert up["status"] == "VALIDATED" and up["rows_error"] == 0, up
    r = app_client.post(f"{API}/uploads/{up['id']}/apply", headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["upload"]["status"] == "APPLIED" and r.json()["run"] is None
    again = app_client.post(f"{API}/uploads/{up['id']}/apply", headers=admin)
    assert again.status_code == 409
    hist = app_client.get(f"{API}/uploads", headers=auditor).json()
    assert hist and hist[0]["id"] == up["id"]
    assert app_client.get(f"{API}/uploads/{up['id']}", headers=auditor).json()["id"] == up["id"]

    # a file with broken rows is validated (never applied) and reports per-row errors
    bad = "facility_code,medicine_code,lot_no,expiry_date,counted_qty,count_date\nNOPE,NOPE,L1,2027-01-01,-5,2099-01-01\n"
    r = app_client.post(f"{API}/uploads/stock_count", headers=admin, files={"file": ("bad.csv", bad.encode(), "text/csv")})
    assert r.status_code == 200 and r.json()["rows_error"] >= 1
    assert app_client.post(f"{API}/uploads/{r.json()['id']}/apply", headers=admin).status_code == 409
    # oversize upload is refused before parsing
    big = b"a" * (upl.MAX_BYTES + 10)
    r = app_client.post(f"{API}/uploads/consumption", headers=admin, files={"file": ("big.csv", big, "text/csv")})
    assert r.status_code == 413
