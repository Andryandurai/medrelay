"""CSV uploads on the real seed: template round trip, every validation rule, apply + ledger invariant, RBAC."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AuditLog, Batch, ConsumptionDaily, Facility, Medicine, StockLedger, UploadBatch
from app.engines.common import get_sim_date, get_sim_state
from app.services.audit import verify_chain
from app.services.uploads import MAX_BYTES, robust_z
from app.tests.conftest import login

SC_HEAD = "facility_code,medicine_code,lot_no,expiry_date,counted_qty,count_date"
CO_HEAD = "facility_code,medicine_code,date,qty_issued,unmet_qty"


def _post(c: TestClient, kind: str, body: str, h: dict[str, str], name: str = "f.csv") -> Any:
    return c.post(f"/api/v1/uploads/{kind}", headers=h, files={"file": (name, body.encode("utf-8"), "text/csv")})


def _codes(rep: dict[str, Any], row: int) -> set[str]:
    r = next(x for x in rep["rows"] if x["row"] == row)
    return {i["code"] for i in r["errors"] + r["warnings"]}


def _ledger_mismatches(s: Session) -> int:
    sums = dict(s.execute(select(StockLedger.batch_id, func.sum(StockLedger.qty)).group_by(StockLedger.batch_id)).all())
    return sum(1 for b in s.scalars(select(Batch)) if int(sums.get(b.id, 0) or 0) != b.qty_on_hand)


def _lot(s: Session) -> tuple[Facility, Medicine, Batch, int]:
    """A non-warehouse lot with stock (its batch rows summed), deterministic."""
    today = get_sim_date(s)
    b = s.scalars(
        select(Batch)
        .join(Facility, Facility.id == Batch.facility_id)
        .where(Batch.qty_on_hand > 20, Batch.expiry_date > today + timedelta(days=90), Facility.type != "WAREHOUSE")
        .order_by(Batch.id)
    ).first()
    total = int(
        s.scalar(
            select(func.sum(Batch.qty_on_hand)).where(
                Batch.facility_id == b.facility_id,
                Batch.medicine_id == b.medicine_id,
                Batch.lot_no == b.lot_no,
                Batch.expiry_date == b.expiry_date,
            )
        )
        or 0
    )
    return s.get(Facility, b.facility_id), s.get(Medicine, b.medicine_id), b, total


def test_templates_round_trip_both_kinds(tclient: TestClient) -> None:
    ha = login(tclient, "admin@medrelay.demo")
    for kind, head in (("stock_count", SC_HEAD), ("consumption", CO_HEAD)):
        r = tclient.get(f"/api/v1/uploads/templates/{kind}", headers=ha)
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        lines = r.text.strip().splitlines()
        assert lines[0] == head and len(lines) == 3
        rep = _post(tclient, kind, r.text, ha).json()
        assert rep["status"] == "VALIDATED" and rep["rows_total"] == 2 and rep["rows_error"] == 0
        assert rep["applicable"] is True and rep["summary"]["warnings"] == 0
        ap = tclient.post(f"/api/v1/uploads/{rep['id']}/apply", headers=ha)
        assert ap.status_code == 200, ap.text
        assert ap.json()["upload"]["status"] == "APPLIED"
    assert tclient.get("/api/v1/uploads/templates/nope", headers=ha).status_code == 404


def test_stock_count_rules(tclient: TestClient, tdb: Session) -> None:
    ha = login(tclient, "admin@medrelay.demo")
    fac, med, b, total = _lot(tdb)
    today = get_sim_date(tdb)
    t, exp, lot = today.isoformat(), b.expiry_date.isoformat(), b.lot_no
    big = total * 3 + 500
    rows = [
        f"NOPE-99,{med.code},{lot},{exp},10,{t}",  # 2 unknown facility
        f"{fac.code},NOPE,{lot},{exp},10,{t}",  # 3 unknown medicine
        f"{fac.code},{med.code},{lot},{exp},-4,{t}",  # 4 negative
        f"{fac.code},{med.code},{lot},{exp},12.5,{t}",  # 5 not integer
        f"{fac.code},{med.code},{lot},{exp},10,{(today + timedelta(days=3)).isoformat()}",  # 6 future
        f"{fac.code},{med.code},LOT-X1,{(today - timedelta(days=5)).isoformat()},10,"
        f"{(today - timedelta(days=2)).isoformat()}",  # 7 expired at count
        f"{fac.code},{med.code},NEWLOT-1,{(today + timedelta(days=400)).isoformat()},30,{t}",  # 8 new lot
        f"{fac.code},{med.code},{lot},{exp},{big},{t}",  # 9 large variance
        f"{fac.code},{med.code},{lot},{exp},{big},{t}",  # 10 exact duplicate
        f"{fac.code},{med.code},{lot},{exp},{big + 1},{t}",  # 11 conflicting duplicate
        f"{fac.code},{med.code},LOT-Y,31-31-2027,10,{t}",  # 12 bad date
        f"{fac.code},{med.code},,{exp},10,{t}",  # 13 missing lot
    ]
    rep = _post(tclient, "stock_count", SC_HEAD + "\n" + "\n".join(rows) + "\n", ha).json()
    assert rep["status"] == "VALIDATED" and rep["applicable"] is False
    assert "UNKNOWN_FACILITY" in _codes(rep, 2)
    assert "UNKNOWN_MEDICINE" in _codes(rep, 3)
    assert "NEGATIVE_QTY" in _codes(rep, 4)
    assert "NOT_INTEGER" in _codes(rep, 5)
    assert "FUTURE_DATE" in _codes(rep, 6)
    assert "EXPIRED_AT_COUNT" in _codes(rep, 7)
    assert _codes(rep, 8) == {"LOT_NOT_FOUND"}
    assert _codes(rep, 9) == {"LARGE_VARIANCE"}
    r9 = next(x for x in rep["rows"] if x["row"] == 9)
    assert r9["effect"]["system_qty_at_count"] == total and r9["effect"]["variance"] == big - total
    assert _codes(rep, 10) == {"DUPLICATE_ROW"}
    assert "DUPLICATE_KEY" in _codes(rep, 11)
    assert "BAD_DATE" in _codes(rep, 12)
    assert "MISSING_FIELD" in _codes(rep, 13)
    assert rep["rows_error"] == 9 and rep["summary"]["rows_warning"] == 3
    assert tclient.post(f"/api/v1/uploads/{rep['id']}/apply", headers=ha).status_code == 409


def test_negative_result_for_a_backdated_count(tclient: TestClient, tdb: Session) -> None:
    """Count dated c compares with the book at c; if stock issued since exceeds the count -> error."""
    ha = login(tclient, "admin@medrelay.demo")
    today = get_sim_date(tdb)
    c = today - timedelta(days=10)
    found = None
    for b in tdb.scalars(select(Batch).where(Batch.qty_on_hand > 0, Batch.expiry_date > today).order_by(Batch.id)):
        ids = list(
            tdb.scalars(
                select(Batch.id).where(
                    Batch.facility_id == b.facility_id,
                    Batch.medicine_id == b.medicine_id,
                    Batch.lot_no == b.lot_no,
                    Batch.expiry_date == b.expiry_date,
                )
            )
        )
        book_c = int(
            tdb.scalar(
                select(func.coalesce(func.sum(StockLedger.qty), 0)).where(
                    StockLedger.batch_id.in_(ids), StockLedger.sim_date <= c
                )
            )
            or 0
        )
        cur = int(tdb.scalar(select(func.sum(Batch.qty_on_hand)).where(Batch.id.in_(ids))) or 0)
        if book_c > cur + 5:
            found = (b, book_c, cur)
            break
    assert found is not None, "seed has issues in the last 10 days"
    b, book_c, cur = found
    fac, med = tdb.get(Facility, b.facility_id), tdb.get(Medicine, b.medicine_id)
    body = f"{SC_HEAD}\n{fac.code},{med.code},{b.lot_no},{b.expiry_date},0,{c}\n"
    rep = _post(tclient, "stock_count", body, ha).json()
    assert "NEGATIVE_RESULT" in _codes(rep, 2)
    ok = f"{SC_HEAD}\n{fac.code},{med.code},{b.lot_no},{b.expiry_date},{book_c},{c}\n"
    rep2 = _post(tclient, "stock_count", ok, ha).json()
    assert rep2["rows"][0]["effect"]["variance"] == 0 and rep2["rows"][0]["effect"]["new_qty"] == cur


def test_apply_stock_count_keeps_ledger_reconciled(tclient: TestClient, tdb: Session) -> None:
    ha = login(tclient, "admin@medrelay.demo")
    fac, med, b, total = _lot(tdb)
    today = get_sim_date(tdb)
    assert _ledger_mismatches(tdb) == 0
    fac.last_data_update = today - timedelta(days=3)
    tdb.commit()
    body = (
        f"{SC_HEAD}\n{fac.code},{med.code},{b.lot_no},{b.expiry_date},{total - 7},{today}\n"
        f"{fac.code},{med.code},NEWLOT-9,{today + timedelta(days=300)},25,{today}\n"
    )
    rep = _post(tclient, "stock_count", body, ha).json()
    assert rep["applicable"] is True, rep["rows"]
    out = tclient.post(f"/api/v1/uploads/{rep['id']}/apply", headers=ha)
    assert out.status_code == 200, out.text
    applied = out.json()["applied"]
    assert applied["net_units"] == 18 and applied["new_batches"] == 1
    assert applied["ledger_check"]["mismatches"] == 0
    tdb.expire_all()
    assert _ledger_mismatches(tdb) == 0
    lot_total = int(
        tdb.scalar(
            select(func.sum(Batch.qty_on_hand)).where(
                Batch.facility_id == fac.id, Batch.medicine_id == med.id, Batch.lot_no == b.lot_no
            )
        )
        or 0
    )
    assert lot_total == total - 7
    nb = tdb.scalars(select(Batch).where(Batch.lot_no == "NEWLOT-9")).one()
    assert nb.qty_on_hand == 25 and nb.facility_id == fac.id
    adj = tdb.scalars(
        select(StockLedger).where(StockLedger.ref_type == "UPLOAD", StockLedger.ref_id == rep["id"])
    ).all()
    assert {a.txn_type for a in adj} == {"ADJUSTMENT"} and sum(a.qty for a in adj) == 18
    assert all(a.sim_date == today for a in adj)
    assert tdb.get(Facility, fac.id).last_data_update == today
    assert tdb.scalars(select(AuditLog).where(AuditLog.action == "upload.apply")).one().entity_id == str(rep["id"])
    assert verify_chain(tdb)["ok"] is True
    again = tclient.post(f"/api/v1/uploads/{rep['id']}/apply", headers=ha)
    assert again.status_code == 409


def test_apply_revalidates_against_current_data(tclient: TestClient, tdb: Session) -> None:
    """Validation is a dry run: apply re-checks against the DB as it is now."""
    ha = login(tclient, "admin@medrelay.demo")
    fac, med, b, total = _lot(tdb)
    today = get_sim_date(tdb)
    body = f"{SC_HEAD}\n{fac.code},{med.code},{b.lot_no},{b.expiry_date},0,{today - timedelta(days=1)}\n"
    rep = _post(tclient, "stock_count", body, ha).json()
    eff = rep["rows"][0]["effect"]
    assert rep["applicable"] is True and eff["new_qty"] == 0 and eff["variance"] == -total
    # after validation 5 units are issued today: the count (0 at yesterday's close) would now go negative
    tdb.get(Batch, b.id).qty_on_hand -= 5
    tdb.add(
        StockLedger(
            sim_date=today,
            facility_id=fac.id,
            medicine_id=med.id,
            batch_id=b.id,
            txn_type="ISSUE",
            qty=-5,
            ref_type="SIM",
            note="issued after validation",
        )
    )
    tdb.commit()
    r = tclient.post(f"/api/v1/uploads/{rep['id']}/apply", headers=ha)
    assert r.status_code == 409 and "changed since validation" in r.json()["detail"]
    tdb.expire_all()
    ub = tdb.get(UploadBatch, rep["id"])
    assert ub.status == "VALIDATED" and ub.rows_error == 1
    assert "NEGATIVE_RESULT" in {e["code"] for e in ub.report["rows"][0]["errors"]}
    assert _ledger_mismatches(tdb) == 0


def test_consumption_rules_and_apply(tclient: TestClient, tdb: Session) -> None:
    ha = login(tclient, "admin@medrelay.demo")
    today = get_sim_date(tdb)
    y = today - timedelta(days=1)
    ex = tdb.scalars(
        select(ConsumptionDaily)
        .where(ConsumptionDaily.date == y, ConsumptionDaily.qty_issued > 3)
        .order_by(ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id)
    ).first()
    fac, med = tdb.get(Facility, ex.facility_id), tdb.get(Medicine, ex.medicine_id)
    q0 = int(ex.qty_issued)  # ex is refreshed after the apply below
    d2 = today - timedelta(days=2)
    old = today - timedelta(days=200)
    rows = [
        f"{fac.code},{med.code},{y},{ex.qty_issued + 1},0",  # 2 replaces existing
        f"{fac.code},{med.code},{today},5,0",  # 3 open day
        f"{fac.code},{med.code},{today + timedelta(days=4)},5,0",  # 4 future
        f"{fac.code},{med.code},{d2},100000,0",  # 5 outlier
        f"{fac.code},{med.code},{old},1,0",  # 6 old date
        f"{fac.code},{med.code},{today - timedelta(days=3)},2,-1",  # 7 negative unmet
        f"{fac.code},{med.code},{y},{ex.qty_issued + 2},0",  # 8 conflicting duplicate of row 2
        f"{fac.code},{med.code},,2,0",  # 9 missing date
        f"{fac.code},{med.code},{today - timedelta(days=4)},3",  # 10 unmet optional (short row)
    ]
    rep = _post(tclient, "consumption", CO_HEAD + "\n" + "\n".join(rows) + "\n", ha).json()
    assert _codes(rep, 2) == {"REPLACES_EXISTING"}
    assert "OPEN_DAY" in _codes(rep, 3)
    assert "FUTURE_DATE" in _codes(rep, 4)
    assert "OUTLIER_HIGH" in _codes(rep, 5)
    assert "OLD_DATE" in _codes(rep, 6)
    assert "NEGATIVE_QTY" in _codes(rep, 7)
    assert "DUPLICATE_KEY" in _codes(rep, 8)
    assert "MISSING_FIELD" in _codes(rep, 9)
    assert next(x for x in rep["rows"] if x["row"] == 10)["status"] in ("OK", "WARNING")
    assert rep["applicable"] is False
    good = f"{CO_HEAD}\n{fac.code},{med.code},{y},{ex.qty_issued + 1},2\n{fac.code},{med.code},{d2},{ex.qty_issued},0\n"
    rep2 = _post(tclient, "consumption", good, ha).json()
    assert rep2["applicable"] is True
    res = tclient.post(f"/api/v1/uploads/{rep2['id']}/apply?recompute=true", headers=ha).json()
    ap = res["applied"]
    assert ap["consumption_rows"] >= 1
    assert res["run"]["status"] == "OK", res["run"]
    tdb.expire_all()
    assert get_sim_state(tdb).latest_run_id == res["run"]["id"]  # forecasts now include the corrected history
    tdb.expire_all()
    row = tdb.get(ConsumptionDaily, (fac.id, med.id, y))
    assert (row.qty_issued, row.unmet_qty, row.demand, row.stockout_flag) == (q0 + 1, 2, q0 + 3, True)


def test_file_level_checks(tclient: TestClient) -> None:
    ha = login(tclient, "admin@medrelay.demo")
    r = _post(tclient, "stock_count", "facility_code,medicine_code\nA,B\n", ha).json()
    assert r["status"] == "REJECTED" and r["file_errors"][0]["code"] == "MISSING_COLUMNS"
    assert _post(tclient, "consumption", "", ha).json()["status"] == "REJECTED"
    assert _post(tclient, "consumption", CO_HEAD + "\n\n", ha).json()["file_errors"][0]["code"] == "EMPTY"
    big = CO_HEAD + "\n" + ("x" * (MAX_BYTES + 10))
    assert _post(tclient, "consumption", big, ha).status_code == 413
    assert _post(tclient, "nope", CO_HEAD, ha).status_code == 404
    tpl = tclient.get("/api/v1/uploads/templates/consumption", headers=ha).text
    semi = "﻿" + tpl.replace(",", ";")  # Excel-style: BOM + semicolons
    rep = _post(tclient, "consumption", semi, ha).json()
    assert rep["status"] == "VALIDATED" and rep["rows_error"] == 0
    assert rep["same_file_as"] is None or rep["same_file_as"]["id"] >= 1
    hist = tclient.get("/api/v1/uploads", headers=ha).json()
    assert hist[0]["id"] == rep["id"] and {"status", "rows_total", "applicable", "summary"} <= set(hist[0])
    det = tclient.get(f"/api/v1/uploads/{rep['id']}", headers=ha).json()
    assert det["file"]["delimiter"] == ";" and len(det["rows"]) == 2
    assert tclient.get("/api/v1/uploads/99999", headers=ha).status_code == 404


def test_upload_rbac_and_scope(tclient: TestClient, tdb: Session) -> None:
    tpl = tclient.get("/api/v1/uploads/templates/stock_count", headers=login(tclient, "admin@medrelay.demo")).text
    for email in (
        "officer@medrelay.demo",
        "pharmacist.a@medrelay.demo",
        "warehouse@medrelay.demo",
        "auditor@medrelay.demo",
    ):
        h = login(tclient, email)
        assert _post(tclient, "stock_count", tpl, h).status_code == 403
        assert tclient.post("/api/v1/uploads/1/apply", headers=h).status_code == 403
    assert tclient.get("/api/v1/uploads", headers=login(tclient, "auditor@medrelay.demo")).status_code == 200
    assert tclient.get("/api/v1/uploads", headers=login(tclient, "pharmacist.a@medrelay.demo")).status_code == 403
    assert tclient.get("/api/v1/uploads").status_code == 401
    hp = login(tclient, "pharmacist.a@medrelay.demo")
    own = tclient.get("/api/v1/auth/me", headers=hp).json()["facility_id"]
    code = tdb.get(Facility, own).code
    lines = tclient.get("/api/v1/uploads/templates/stock_count", headers=hp).text.strip().splitlines()[1:]
    assert lines and all(line.split(",")[0] == code for line in lines)


def test_scope_rule_in_service(tdb: Session) -> None:
    """A facility-scoped uploader cannot touch other facilities (defence in depth beyond the permission)."""
    from app.services.uploads import validate_rows

    facs = tdb.scalars(select(Facility).order_by(Facility.id)).all()
    med = tdb.scalars(select(Medicine).order_by(Medicine.id)).first()
    d = (get_sim_date(tdb) - timedelta(days=1)).isoformat()
    rows = [
        (2, {"facility_code": facs[1].code, "medicine_code": med.code, "date": d, "qty_issued": "1", "unmet_qty": "0"})
    ]
    out = validate_rows(tdb, "consumption", rows, scope=facs[2].id)
    assert {i["code"] for i in out["rows"][0]["errors"]} == {"OUT_OF_SCOPE"}


def test_robust_z() -> None:
    z, med, scale = robust_z(50.0, [10, 12, 9, 11, 10, 13, 8])
    assert med == 10.0 and z is not None and z > 5
    z0, _, _ = robust_z(11.0, [10, 12, 9, 11, 10, 13, 8])
    assert z0 is not None and z0 < 1
    assert robust_z(5.0, [])[0] is None
    zi, _, sc = robust_z(4.0, [0] * 60 + [3, 2])  # intermittent series: MAD = 0 -> Poisson-style floor
    assert sc >= 1.0 and zi is not None and zi < 5


def test_validator_evaluation_endpoint(tclient: TestClient) -> None:
    ha = login(tclient, "auditor@medrelay.demo")
    r = tclient.get("/api/v1/uploads/evaluation?per_rule=3&clean_rows=30", headers=ha)
    assert r.status_code == 200, r.text
    body = r.json()
    sc = body["stock_count"]
    assert sc["clean_rows"] == 30 and sc["false_error_rate"] == 0.0 and sc["false_warning_rate"] == 0.0
    assert {x["code"] for x in sc["rules"]} >= {"UNKNOWN_FACILITY", "LARGE_VARIANCE", "DUPLICATE_KEY"}
    assert sc["macro_recall"] == 1.0
    co = body["consumption_outlier"]
    assert co["real_days_scored"] > 1000 and 0.0 <= co["flag_rate_on_real_days"] < 0.02
    rates = co["injected_spikes"]["detection_rate"]
    assert rates["10x_mean"] >= rates["5x_mean"] >= rates["2x_mean"]  # monotone in spike size
    sweep = co["threshold_sweep"]
    assert [s["flag_rate_on_real_days"] for s in sweep] == sorted(
        (s["flag_rate_on_real_days"] for s in sweep), reverse=True
    )
    assert tclient.get("/api/v1/uploads/evaluation", headers=login(tclient, "officer@medrelay.demo")).status_code == 403
    again = tclient.get("/api/v1/uploads/evaluation?per_rule=3&clean_rows=30", headers=ha).json()
    assert again == body  # deterministic per sim date
