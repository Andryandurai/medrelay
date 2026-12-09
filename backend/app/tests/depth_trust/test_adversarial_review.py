"""Adversarial review of the trust package: attacks and edge cases the first test pass did not cover.

Each test documents a defect found in review (fixed in the same commit) or an attack that must keep failing.
"""

from __future__ import annotations

import csv
import io
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.demo_accounts import seed_demo_users
from app.db.models import AuditChain, AuditLog, Batch, StockLedger, TransferProposal, UploadBatch, User
from app.engines.common import get_sim_date
from app.services import audit as audit_mod
from app.services.audit import chain_hash, verify_chain, write_audit, write_checkpoint
from app.services.uploads import UploadError, apply_upload
from app.tests.conftest import login
from app.tests.depth_trust.test_uploads import SC_HEAD, _ledger_mismatches, _lot, _post


def _lot_ids(s: Session, b: Batch) -> list[int]:
    return list(s.scalars(select(Batch.id).where(Batch.facility_id == b.facility_id, Batch.medicine_id == b.medicine_id,
                                                 Batch.lot_no == b.lot_no, Batch.expiry_date == b.expiry_date)))


def _lot_total(s: Session, ids: list[int]) -> int:
    s.expire_all()
    return int(s.scalar(select(func.sum(Batch.qty_on_hand)).where(Batch.id.in_(ids))) or 0)


def _book_at(s: Session, ids: list[int], day) -> int:  # type: ignore[no-untyped-def]
    return int(s.scalar(select(func.coalesce(func.sum(StockLedger.qty), 0)).where(
        StockLedger.batch_id.in_(ids), StockLedger.sim_date <= day)) or 0)


def _apply(c: TestClient, upload_id: int, h: dict[str, str]) -> dict:  # type: ignore[type-arg]
    r = c.post(f"/api/v1/uploads/{upload_id}/apply", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ uploads: idempotency and supersession


def test_backdated_count_uploaded_twice_does_not_double_count(tclient: TestClient, tdb: Session) -> None:
    """Defect: the variance of a count dated c was posted TODAY, so the book at c never saw it and the same
    count uploaded again (or a re-sent file) posted the same variance a second time."""
    ha = login(tclient, "admin@medrelay.demo")
    fac, med, b, total = _lot(tdb)
    ids = _lot_ids(tdb, b)
    c = get_sim_date(tdb) - timedelta(days=2)
    counted = _book_at(tdb, ids, c) + 7
    body = f"{SC_HEAD}\n{fac.code},{med.code},{b.lot_no},{b.expiry_date},{counted},{c}\n"
    first = _post(tclient, "stock_count", body, ha).json()
    assert first["applicable"] is True and first["rows"][0]["effect"]["variance"] == 7
    _apply(tclient, first["id"], ha)
    assert _lot_total(tdb, ids) == total + 7
    again = _post(tclient, "stock_count", body, ha, name="resent.csv").json()
    eff = again["rows"][0]["effect"]
    assert (eff["variance"], eff["action"], eff["new_qty"]) == (0, "NO_CHANGE", total + 7)
    assert again["same_file_as"]["id"] == first["id"]
    _apply(tclient, again["id"], ha)
    assert _lot_total(tdb, ids) == total + 7
    # a recount of the same day replaces the first count: only the difference is posted
    recount = body.replace(f",{counted},", f",{counted - 3},")
    rc = _post(tclient, "stock_count", recount, ha, name="recount.csv").json()
    assert rc["rows"][0]["effect"]["variance"] == -3
    _apply(tclient, rc["id"], ha)
    assert _lot_total(tdb, ids) == total + 4
    assert _ledger_mismatches(tdb) == 0


def test_older_count_after_a_newer_one_is_superseded(tclient: TestClient, tdb: Session) -> None:
    ha = login(tclient, "admin@medrelay.demo")
    fac, med, b, total = _lot(tdb)
    ids = _lot_ids(tdb, b)
    today = get_sim_date(tdb)
    c_new, c_old = today - timedelta(days=1), today - timedelta(days=4)
    newer = f"{SC_HEAD}\n{fac.code},{med.code},{b.lot_no},{b.expiry_date},{_book_at(tdb, ids, c_new) + 5},{c_new}\n"
    _apply(tclient, _post(tclient, "stock_count", newer, ha).json()["id"], ha)
    older = f"{SC_HEAD}\n{fac.code},{med.code},{b.lot_no},{b.expiry_date},{_book_at(tdb, ids, c_old) + 9},{c_old}\n"
    rep = _post(tclient, "stock_count", older, ha).json()
    assert rep["applicable"] is False
    assert "SUPERSEDED" in {e["code"] for e in rep["rows"][0]["errors"]}
    assert _lot_total(tdb, ids) == total + 5


def test_new_lot_count_uploaded_twice_creates_one_batch(tclient: TestClient, tdb: Session) -> None:
    ha = login(tclient, "admin@medrelay.demo")
    fac, med, _b, _t = _lot(tdb)
    today = get_sim_date(tdb)
    body = f"{SC_HEAD}\n{fac.code},{med.code},ADV-NEW-1,{today + timedelta(days=300)},25,{today - timedelta(days=1)}\n"
    _apply(tclient, _post(tclient, "stock_count", body, ha).json()["id"], ha)
    again = _post(tclient, "stock_count", body, ha, name="again.csv").json()
    assert again["rows"][0]["effect"]["action"] == "NO_CHANGE"
    _apply(tclient, again["id"], ha)
    tdb.expire_all()
    rows = tdb.scalars(select(Batch).where(Batch.lot_no == "ADV-NEW-1")).all()
    assert len(rows) == 1 and rows[0].qty_on_hand == 25
    assert _ledger_mismatches(tdb) == 0


def test_racing_second_apply_is_refused(tclient: TestClient, tdb: Session, trust_factory) -> None:  # type: ignore[no-untyped-def]
    """Defect: two apply requests (a double click) both read status VALIDATED before either committed and
    both applied. The status change is now an atomic compare-and-set."""
    ha = login(tclient, "admin@medrelay.demo")
    fac, med, b, total = _lot(tdb)
    ids = _lot_ids(tdb, b)
    today = get_sim_date(tdb)
    body = f"{SC_HEAD}\n{fac.code},{med.code},{b.lot_no},{b.expiry_date},{total + 6},{today}\n"
    up = _post(tclient, "stock_count", body, ha).json()
    racer = trust_factory()
    try:
        assert racer.get(UploadBatch, up["id"]).status == "VALIDATED"  # read before the other request commits
        admin = racer.scalars(select(User).where(User.email == "admin@medrelay.demo")).one()
        _apply(tclient, up["id"], ha)
        with pytest.raises(UploadError) as exc:
            apply_upload(racer, up["id"], admin, None)
        assert exc.value.status == 409
    finally:
        racer.close()
    assert _lot_total(tdb, ids) == total + 6
    n_apply = tdb.scalar(select(func.count()).select_from(AuditLog).where(
        AuditLog.action == "upload.apply", AuditLog.entity_id == str(up["id"])))
    assert n_apply == 1


# ------------------------------------------------------------------ uploads: hostile cells and encodings


def _csv(rows: list[list[str]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(SC_HEAD.split(","))
    w.writerows(rows)
    return buf.getvalue()


@pytest.mark.parametrize("lot", ['=HYPERLINK("http://evil","x")', "+1+cmd|' /C calc'!A0", "@SUM(A1:A9)", "-2+3",
                                 "L" * 33])
def test_formula_or_overlong_lot_numbers_are_rejected(tclient: TestClient, tdb: Session, lot: str) -> None:
    """Defect: a lot starting with = + - @ was stored as a new batch and then served back inside the CSV
    template (spreadsheet formula injection); a lot longer than 32 characters was truncated on apply, so the
    same file applied again created a second batch."""
    ha = login(tclient, "admin@medrelay.demo")
    fac, med, _b, _t = _lot(tdb)
    today = get_sim_date(tdb)
    body = _csv([[fac.code, med.code, lot, str(today + timedelta(days=300)), "10", str(today)]])
    rep = _post(tclient, "stock_count", body, ha).json()
    assert rep["applicable"] is False
    assert "BAD_LOT" in {e["code"] for e in rep["rows"][0]["errors"]}


def test_excel_unicode_text_export_utf16_tab(tclient: TestClient) -> None:
    """Excel's 'Unicode Text' export is UTF-16 with a BOM and tab-delimited."""
    ha = login(tclient, "admin@medrelay.demo")
    tpl = tclient.get("/api/v1/uploads/templates/stock_count", headers=ha).text
    data = tpl.replace(",", "\t").replace("\n", "\r\n").encode("utf-16")
    r = tclient.post("/api/v1/uploads/stock_count", headers=ha, files={"file": ("u16.txt", data, "text/plain")})
    rep = r.json()
    assert r.status_code == 200 and rep["status"] == "VALIDATED", rep.get("file_errors")
    assert rep["rows_total"] == 2 and rep["rows_error"] == 0 and rep["file"]["delimiter"] == "\t"


def test_bom_semicolon_and_oversize(tclient: TestClient) -> None:
    ha = login(tclient, "admin@medrelay.demo")
    tpl = tclient.get("/api/v1/uploads/templates/stock_count", headers=ha).text
    data = b"\xef\xbb\xbf" + tpl.replace(",", ";").encode("utf-8")
    rep = tclient.post("/api/v1/uploads/stock_count", headers=ha, files={"file": ("x.csv", data, "text/csv")}).json()
    assert rep["status"] == "VALIDATED" and rep["rows_error"] == 0 and rep["file"]["columns"][0] == "facility_code"
    big = tpl.encode() + b"#" * (2 * 1024 * 1024)
    r = tclient.post("/api/v1/uploads/stock_count", headers=ha, files={"file": ("big.csv", big, "text/csv")})
    assert r.status_code == 413


# ------------------------------------------------------------------ trace: no cross-facility inventory for pharmacists


def test_trace_does_not_leak_the_counterparty_inventory_to_a_pharmacist(tclient: TestClient, tdb: Session) -> None:
    """Defect: a pharmacist party to a proposal saw the OTHER facility's batches, lot numbers, consumption
    history and stock through /trace, which /inventory and /models refuse them."""
    own = tdb.scalars(select(User).where(User.email == "pharmacist.a@medrelay.demo")).one().facility_id
    prop = tdb.scalars(select(TransferProposal).where(
        (TransferProposal.from_facility_id == own) | (TransferProposal.to_facility_id == own))
        .order_by(TransferProposal.id)).first()
    assert prop is not None
    hp = login(tclient, "pharmacist.a@medrelay.demo")
    body = tclient.get(f"/api/v1/trace/proposal/{prop.id}", headers=hp).json()
    series = body["inputs"]["series"]
    assert len(series) == 2
    mine = [s for s in series if s["facility"]["id"] == own]
    other = [s for s in series if s["facility"]["id"] != own]
    assert mine and mine[0]["history"] is not None and mine[0]["batches"]["current"] is not None
    assert other and other[0]["redacted"] is True
    for key in ("history", "batches", "forecast", "incoming_shipments", "stock_check"):
        assert other[0].get(key) is None, key
    for alt in body["alternatives_considered"]:
        assert alt.get("available_units") is None or alt.get("facility_id") == own
    full = tclient.get(f"/api/v1/trace/proposal/{prop.id}", headers=login(tclient, "officer@medrelay.demo")).json()
    assert all(s.get("history") is not None for s in full["inputs"]["series"])


# ------------------------------------------------------------------ audit chain: attacks on the checkpoints


def _five(s: Session) -> list[int]:
    ids = [write_audit(s, user_id=1, action=f"a{i}", entity="e", entity_id=i, after={"i": i}).id for i in range(5)]
    s.commit()
    return ids


def _rehash(s: Session) -> None:
    s.expire_all()
    prev = audit_mod.GENESIS
    for row in s.query(AuditLog).order_by(AuditLog.id).all():
        entry = s.get(AuditChain, row.id)
        entry.prev_hash, entry.hash = prev, chain_hash(prev, row)
        prev = entry.hash
    s.commit()


def test_deleting_the_checkpoint_rows_defeats_the_in_db_check_but_not_a_kept_receipt(db_session: Session) -> None:
    """Overstated claim in review: checkpoints stored in the same DB do not stop an attacker who can rewrite
    the DB: they delete the checkpoint rows too and re-hash. Only a receipt kept OUTSIDE the DB catches it."""
    ids = _five(db_session)
    cp = write_checkpoint(db_session, user_id=6)
    db_session.commit()
    receipt = dict(cp.after)
    assert verify_chain(db_session, receipt=receipt)["ok"] is True
    db_session.execute(text("UPDATE audit_log SET after = '{\"i\": 99}' WHERE id = :i"), {"i": ids[1]})
    db_session.execute(text("DELETE FROM audit_chain WHERE audit_id = :i"), {"i": cp.id})
    db_session.execute(text("DELETE FROM audit_log WHERE id = :i"), {"i": cp.id})
    db_session.commit()
    _rehash(db_session)
    blind = verify_chain(db_session)
    assert blind["ok"] is True and blind["checkpoints"]["count"] == 0  # the server alone cannot see it
    caught = verify_chain(db_session, receipt=receipt)
    assert caught["ok"] is False and caught["first_bad_kind"] == "RECEIPT_MISMATCH"
    assert caught["receipt"] == {"head_id": ids[-1], "signature_valid": True, "matches_chain": False}
    forged = dict(receipt, head_hash=db_session.get(AuditChain, ids[-1]).hash)  # point it at the rewritten head
    out = verify_chain(db_session, receipt=forged)
    assert out["ok"] is False and out["first_bad_kind"] == "RECEIPT_FORGED"


def test_tail_truncation_is_caught_by_a_receipt(db_session: Session) -> None:
    ids = _five(db_session)
    receipt = dict(write_checkpoint(db_session, user_id=6).after)
    db_session.commit()
    # attacker drops the last real rows and everything after them (chain entries too): the plain chain is intact
    db_session.execute(text("DELETE FROM audit_chain WHERE audit_id >= :i"), {"i": ids[-1]})
    db_session.execute(text("DELETE FROM audit_log WHERE id >= :i"), {"i": ids[-1]})
    db_session.commit()
    db_session.expire_all()
    assert verify_chain(db_session)["ok"] is True
    out = verify_chain(db_session, receipt=receipt)
    assert out["ok"] is False and out["first_bad_kind"] == "RECEIPT_MISMATCH" and out["first_bad_id"] == ids[-1]


def test_verify_endpoint_accepts_a_receipt(client: TestClient, db_session: Session) -> None:
    seed_demo_users(db_session)
    _five(db_session)
    h = login(client, "auditor@medrelay.demo")
    rec = client.post("/api/v1/audit/checkpoint", headers=h).json()
    q = {"head_id": rec["head_id"], "head_hash": rec["head_hash"], "mac": rec["mac"]}
    ok = client.get("/api/v1/audit/verify", params=q, headers=h).json()
    assert ok["ok"] is True and ok["receipt"]["matches_chain"] is True
    bad = client.get("/api/v1/audit/verify", params=dict(q, mac="0" * 64), headers=h).json()
    assert bad["ok"] is False and bad["first_bad_kind"] == "RECEIPT_FORGED"
    assert client.get("/api/v1/audit/verify", params={"head_id": 1}, headers=h).status_code == 422


def test_concurrent_backfill_does_not_500(client: TestClient, db_session: Session, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Defect: GET /audit/verify read the head before its first write, so two verifies backfilling the same
    unchained rows collided on the audit_chain primary key (500). The loser now rolls back and just verifies."""
    seed_demo_users(db_session)
    _five(db_session)
    db_session.add_all([AuditLog(user_id=None, action="bulk", entity="x", entity_id=str(i)) for i in range(3)])
    db_session.commit()
    stale = audit_mod.chain_head(db_session)
    assert audit_mod.ensure_chain(db_session) == 3  # the other request wins the race and commits
    db_session.commit()
    h = login(client, "auditor@medrelay.demo")
    monkeypatch.setattr(audit_mod, "chain_head", lambda _s: stale)  # this request still sees the old head
    r = client.get("/api/v1/audit/verify", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["checked"] == 8 and body["backfilled"] == 0


def test_receipt_taken_on_an_empty_chain_verifies(db_session: Session) -> None:
    receipt = dict(write_checkpoint(db_session, user_id=6).after)
    db_session.commit()
    assert receipt["head_id"] == 0
    out = verify_chain(db_session, receipt=receipt)
    assert out["ok"] is True and out["receipt"]["matches_chain"] is True
