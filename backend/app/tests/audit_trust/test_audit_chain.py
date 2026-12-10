"""Tamper-evident audit chain: any edited field, deleted row or chain entry breaks verify at that id."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.demo_accounts import seed_demo_users
from app.db.models import AuditChain, AuditLog
from app.services.audit import GENESIS, canonical_payload, chain_hash, ensure_chain, verify_chain, write_audit
from app.tests.conftest import login


def _five(s: Session) -> list[AuditLog]:
    rows = [
        write_audit(
            s,
            user_id=1,
            action="proposal.approve",
            entity="transfer_proposal",
            entity_id=9,
            before={"status": "PROPOSED"},
            after={"status": "APPROVED", "qty": 40},
            reason="urgent",
        ),
        write_audit(s, user_id=None, action="ENGINE_RECOMPUTE", entity="engine_run", entity_id="R1"),
        write_audit(
            s,
            user_id=2,
            action="SETTINGS_UPDATE",
            entity="settings",
            before={"z": 1.65, "mc_paths": 1000},
            after={"z": 1.96, "mc_paths": 1000},
        ),
        write_audit(
            s,
            user_id=2,
            action="MEDICINE_EDIT",
            entity="medicine",
            entity_id=3,
            before={"ved_class": "E"},
            after={"ved_class": "V"},
            reason="Tamil text: மருந்து",
        ),
        write_audit(
            s,
            user_id=1,
            action="po.create",
            entity="purchase_order",
            entity_id=7,
            after={"lines": [{"qty": 10, "value_inr": 22.5}]},
        ),
    ]
    s.commit()
    return rows


def test_chain_links_from_genesis_and_verifies(db_session: Session) -> None:
    rows = _five(db_session)
    chain = db_session.query(AuditChain).order_by(AuditChain.audit_id).all()
    assert [c.audit_id for c in chain] == [r.id for r in rows]
    assert chain[0].prev_hash == GENESIS
    for prev, cur in zip(chain, chain[1:], strict=False):
        assert cur.prev_hash == prev.hash
    for r, c in zip(rows, chain, strict=True):
        assert c.hash == chain_hash(c.prev_hash, r)
    out = verify_chain(db_session)
    assert out["ok"] is True and out["checked"] == 5 and out["first_bad_id"] is None
    assert out["head_hash"] == chain[-1].hash


TAMPER = [
    ("ts", "'2030-01-01 00:00:00.000000'"),
    ("sim_date", "'2030-01-01'"),
    ("user_id", "99"),
    ("action", "'proposal.reject'"),
    ("entity", "'medicine'"),
    ("entity_id", "'10'"),
    ("before", '\'{"status": "DRAFT"}\''),
    ("after", '\'{"status": "APPROVED", "qty": 400}\''),
    ("reason", "'routine'"),
]


@pytest.mark.parametrize(("column", "value"), TAMPER)
def test_altering_any_field_breaks_verify_at_that_id(db_session: Session, column: str, value: str) -> None:
    rows = _five(db_session)
    target = rows[2].id
    # column and value come from the TAMPER table above, never from a request (tests are outside the bandit scan)
    db_session.execute(text(f"UPDATE audit_log SET {column} = {value} WHERE id = :i"), {"i": target})
    db_session.commit()
    db_session.expire_all()
    out = verify_chain(db_session)
    assert out["ok"] is False
    assert out["first_bad_id"] == target
    assert out["first_bad_kind"] == "ROW_ALTERED"


def test_deleted_row_and_deleted_entry_are_detected(db_session: Session) -> None:
    ids = [r.id for r in _five(db_session)]
    db_session.execute(text("DELETE FROM audit_log WHERE id = :i"), {"i": ids[1]})
    db_session.commit()
    db_session.expire_all()
    out = verify_chain(db_session)
    assert (out["ok"], out["first_bad_id"], out["first_bad_kind"]) == (False, ids[1], "ROW_DELETED")


def test_deleted_chain_entry_is_detected(db_session: Session) -> None:
    rows = _five(db_session)
    db_session.execute(text("DELETE FROM audit_chain WHERE audit_id = :i"), {"i": rows[2].id})
    db_session.commit()
    out = verify_chain(db_session)
    kinds = {(p["audit_id"], p["kind"]) for p in out["problems"]}
    assert out["ok"] is False and out["first_bad_id"] == rows[2].id
    assert (rows[2].id, "UNCHAINED_ROW") in kinds and (rows[3].id, "LINK_BROKEN") in kinds
    # ensure_chain never silently re-chains a hole below the head
    assert ensure_chain(db_session) == 0
    assert verify_chain(db_session)["ok"] is False


def test_rehashing_one_entry_breaks_the_next_link(db_session: Session) -> None:
    rows = _five(db_session)
    victim = rows[1]
    db_session.execute(text("UPDATE audit_log SET reason = 'covered up' WHERE id = :i"), {"i": victim.id})
    db_session.commit()
    db_session.expire_all()
    fixed = db_session.get(AuditLog, victim.id)
    entry = db_session.get(AuditChain, victim.id)
    entry.hash = chain_hash(entry.prev_hash, fixed)  # attacker recomputes this row's hash only
    db_session.commit()
    out = verify_chain(db_session)
    assert out["ok"] is False and out["first_bad_id"] == rows[2].id and out["first_bad_kind"] == "LINK_BROKEN"


def test_appending_keeps_ok_and_bulk_rows_are_backfilled(db_session: Session) -> None:
    _five(db_session)
    write_audit(
        db_session,
        user_id=1,
        action="upload.apply",
        entity="upload_batch",
        entity_id=1,
        before={1: "int key", "t": (1, 2)},
        after={"nested": {"x": [1.5, None, True]}},
    )
    db_session.commit()
    assert verify_chain(db_session)["ok"] is True
    db_session.add_all([AuditLog(user_id=None, action="bulk", entity="x", entity_id=str(i)) for i in range(3)])
    db_session.commit()
    pre = verify_chain(db_session)
    assert pre["ok"] is True and pre["unchained_tail"] == 3
    assert ensure_chain(db_session) == 3
    db_session.commit()
    out = verify_chain(db_session)
    assert out["ok"] is True and out["checked"] == 9 and out["unchained_tail"] == 0


def test_canonical_payload_is_stable_after_db_round_trip(db_session: Session) -> None:
    row = write_audit(db_session, user_id=3, action="a", entity="e", before={2: (1, 2)}, after={"k": "வணக்கம்"})
    db_session.commit()
    p1 = canonical_payload(row)
    db_session.expire_all()
    p2 = canonical_payload(db_session.get(AuditLog, row.id))
    assert p1 == p2
    assert '"before":{"2":[1,2]}' in p1


def test_verify_endpoint_rbac_and_chain_entry(client: TestClient, db_session: Session) -> None:
    seed_demo_users(db_session)
    _five(db_session)
    for email in ("auditor@medrelay.demo", "admin@medrelay.demo"):
        r = client.get("/api/v1/audit/verify", headers=login(client, email))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["ok"] is True and body["checked"] == 5 and len(body["head_hash"]) == 64
        assert {"ok", "checked", "first_bad_id", "head_hash", "verified_at"} <= set(body)
    for email in ("officer@medrelay.demo", "pharmacist.a@medrelay.demo", "warehouse@medrelay.demo"):
        assert client.get("/api/v1/audit/verify", headers=login(client, email)).status_code == 403
    assert client.get("/api/v1/audit/verify").status_code == 401
    h = login(client, "auditor@medrelay.demo")
    e = client.get("/api/v1/audit/chain/3", headers=h).json()
    assert e["matches"] is True and e["recomputed_hash"] == e["hash"]
    assert client.get("/api/v1/audit/chain/999", headers=h).status_code == 404
    db_session.execute(text("UPDATE audit_log SET action = 'forged' WHERE id = 4"))
    db_session.commit()
    bad = client.get("/api/v1/audit/verify", headers=h).json()
    assert bad["ok"] is False and bad["first_bad_id"] == 4
    assert client.get("/api/v1/audit/chain/4", headers=h).json()["matches"] is False


def test_real_endpoint_writes_are_chained(client: TestClient, db_session: Session) -> None:
    seed_demo_users(db_session)
    db_session.commit()
    ha = login(client, "admin@medrelay.demo")
    assert client.put("/api/v1/settings", json={"mc_paths": 500}, headers=ha).status_code == 200
    assert client.put("/api/v1/settings", json={"mc_paths": 1000}, headers=ha).status_code == 200
    out = client.get("/api/v1/audit/verify", headers=ha).json()
    assert out["ok"] is True and out["checked"] == 2 and out["backfilled"] == 0


def _rehash_everything(s: Session) -> None:
    """The strongest DB-only attacker: recompute every chain entry so all links and hashes are consistent."""
    from app.services.audit import GENESIS as G

    s.expire_all()
    prev = G
    for row in s.query(AuditLog).order_by(AuditLog.id).all():
        entry = s.get(AuditChain, row.id)
        entry.prev_hash = prev
        entry.hash = chain_hash(prev, row)
        prev = entry.hash
    s.commit()


def test_signed_checkpoint_catches_a_full_rewrite(db_session: Session) -> None:
    from app.services.audit import write_checkpoint

    ids = [r.id for r in _five(db_session)]
    cp = write_checkpoint(db_session, user_id=6)
    db_session.commit()
    write_audit(db_session, user_id=1, action="after.checkpoint", entity="x")
    db_session.commit()
    good = verify_chain(db_session)
    assert good["ok"] is True and good["checkpoints"] == {"count": 1, "valid": 1, "last_verified_head_id": ids[-1]}
    # rewrite row 2 and re-hash the whole chain: the plain chain looks intact ...
    db_session.execute(text("UPDATE audit_log SET reason = 'rewritten' WHERE id = :i"), {"i": ids[1]})
    db_session.commit()
    _rehash_everything(db_session)
    out = verify_chain(db_session)
    kinds = {p["kind"] for p in out["problems"]}
    assert not kinds & {"ROW_ALTERED", "LINK_BROKEN"}
    # ... but the signed checkpoint no longer matches, and it bounds where the rewrite happened
    assert out["ok"] is False and kinds == {"CHECKPOINT_MISMATCH"}
    mm = out["problems"][0]
    assert mm["audit_id"] == ids[-1] and mm["range"] == [1, ids[-1]] and mm["checkpoint_id"] == cp.id


def test_editing_the_checkpoint_itself_is_forgery(db_session: Session) -> None:
    from app.services.audit import write_checkpoint

    _five(db_session)
    cp = write_checkpoint(db_session, user_id=6)
    db_session.commit()
    db_session.execute(text("UPDATE audit_log SET reason = 'x' WHERE id = 2"))
    db_session.commit()
    _rehash_everything(db_session)
    fake = dict(db_session.get(AuditLog, cp.id).after)
    fake["head_hash"] = db_session.get(AuditChain, fake["head_id"]).hash  # point it at the rewritten head
    db_session.execute(text("UPDATE audit_log SET after = :a WHERE id = :i"), {"a": json.dumps(fake), "i": cp.id})
    db_session.commit()
    _rehash_everything(db_session)
    out = verify_chain(db_session)
    assert out["ok"] is False and {p["kind"] for p in out["problems"]} == {"CHECKPOINT_FORGED"}


def test_checkpoint_endpoint(client: TestClient, db_session: Session) -> None:
    seed_demo_users(db_session)
    _five(db_session)
    h = login(client, "auditor@medrelay.demo")
    r = client.post("/api/v1/audit/checkpoint", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["head_id"] == 5 and len(body["mac"]) == 64 and body["checkpoint_id"] == 6
    v = client.get("/api/v1/audit/verify", headers=h).json()
    assert v["ok"] is True and v["checkpoints"]["valid"] == 1
    assert client.post("/api/v1/audit/checkpoint", headers=login(client, "officer@medrelay.demo")).status_code == 403
