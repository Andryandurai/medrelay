"""Audit log writer with a tamper-evident hash chain. Every state-changing action calls write_audit().

Hash chain (one audit_chain row per audit_log row, in id order):

    payload_i = canonical JSON of the audited fields of row i
                (id, ts, sim_date, user_id, action, entity, entity_id, before, after, reason)
    hash_i    = SHA-256( prev_hash_i || payload_i )     prev_hash_i = hash_{i-1};  prev_hash_1 = 64 zeros

Canonical JSON = sorted keys, no whitespace, UTF-8, ISO dates; `before`/`after` are normalised exactly as
the JSON column stores them, so the hash computed at write time equals the one recomputed from the DB.
Changing any audited field, deleting a row, or deleting / re-ordering a chain entry breaks the chain at
that id (verify_chain).

Checkpoints narrow the "rewrite everything" gap: an auditor action stores (head_id, head_hash) signed with
HMAC-SHA256 under a key derived from JWT_SECRET (an environment secret, never in the DB). Someone with DB
access who rewrites a row AND recomputes every later hash cannot produce a valid MAC for the new head, so
verify reports CHECKPOINT_MISMATCH (or CHECKPOINT_FORGED if the checkpoint row itself was edited) - but only
while the checkpoint row is still there: the same attacker can delete the checkpoint rows (or truncate the
tail) and re-hash, and the in-DB check then passes. The checkpoint response is therefore a RECEIPT to keep
outside the system; verify_chain(receipt=...) checks it (RECEIPT_MISMATCH / RECEIPT_FORGED), which no
DB-only rewrite, deletion or truncation can pass.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.formatting import iso
from app.db.models import AuditChain, AuditLog, utcnow
from app.engines.common import get_sim_date

GENESIS = "0" * 64
HASH_ALGORITHM = "sha256(prev_hash || canonical_json(row))"
CHECKPOINT_ACTION = "audit.checkpoint"
MAC_ALGORITHM = "HMAC-SHA256(key = SHA-256('medrelay-audit-checkpoint|' + JWT_SECRET), 'head_id|head_hash')"


# ------------------------------------------------------------------ canonical form + hashing


def _json_norm(v: Any) -> Any:
    """What the JSON column gives back after a round trip (int keys -> str, tuples -> lists)."""
    return None if v is None else json.loads(json.dumps(v))


def canonical_payload(row: AuditLog) -> str:
    obj = {
        "id": row.id,
        "ts": iso(row.ts),
        "sim_date": iso(row.sim_date),
        "user_id": row.user_id,
        "action": row.action,
        "entity": row.entity,
        "entity_id": row.entity_id,
        "before": _json_norm(row.before),
        "after": _json_norm(row.after),
        "reason": row.reason,
    }
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def chain_hash(prev_hash: str, row: AuditLog) -> str:
    return hashlib.sha256((prev_hash + canonical_payload(row)).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ chain maintenance


def chain_head(session: Session) -> tuple[int, str]:
    """(audit_id, hash) of the last chain entry; (0, GENESIS) for an empty chain."""
    row = session.execute(
        select(AuditChain.audit_id, AuditChain.hash).order_by(AuditChain.audit_id.desc()).limit(1)
    ).first()
    return (int(row[0]), str(row[1])) if row else (0, GENESIS)


def ensure_chain(session: Session) -> int:
    """Append chain entries for audit rows newer than the chain head (in id order). Returns rows chained.

    Covers rows written before the chain existed and rows bulk-inserted without write_audit. Rows OLDER
    than the head that lack an entry are never silently chained: verify_chain reports them.
    """
    head_id, head_hash = chain_head(session)
    rows = list(session.scalars(select(AuditLog).where(AuditLog.id > head_id).order_by(AuditLog.id)))
    for r in rows:
        h = chain_hash(head_hash, r)
        session.add(AuditChain(audit_id=r.id, prev_hash=head_hash, hash=h))
        head_hash = h
    if rows:
        session.flush()
    return len(rows)


def write_audit(
    session: Session,
    *,
    user_id: int | None,
    action: str,
    entity: str,
    entity_id: str | int | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    reason: str | None = None,
) -> AuditLog:
    row = AuditLog(
        ts=utcnow(),
        sim_date=get_sim_date(session),
        user_id=user_id,
        action=action,
        entity=entity,
        entity_id=None if entity_id is None else str(entity_id),
        before=before,
        after=after,
        reason=reason,
    )
    session.add(row)
    session.flush()
    ensure_chain(session)  # chains this row (and any unchained rows between the old head and it)
    return row


# ------------------------------------------------------------------ signed checkpoints


def _mac_key() -> bytes:
    from app.core.config import get_settings

    return hashlib.sha256(("medrelay-audit-checkpoint|" + get_settings().jwt_secret).encode("utf-8")).digest()


def checkpoint_mac(head_id: int, head_hash: str) -> str:
    return hmac.new(_mac_key(), f"{int(head_id)}|{head_hash}".encode(), hashlib.sha256).hexdigest()


def write_checkpoint(session: Session, user_id: int | None) -> AuditLog:
    """Sign the current chain head and store the signature as an (itself chained) audit row."""
    ensure_chain(session)
    head_id, head_hash = chain_head(session)
    return write_audit(
        session,
        user_id=user_id,
        action=CHECKPOINT_ACTION,
        entity="audit_chain",
        entity_id=head_id,
        after={"head_id": head_id, "head_hash": head_hash, "mac": checkpoint_mac(head_id, head_hash)},
        reason="Signed audit-chain checkpoint",
    )


def _check_checkpoints(
    rows: dict[int, AuditLog], stored: dict[int, str]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    problems: list[dict[str, Any]] = []
    cps = [r for r in rows.values() if r.action == CHECKPOINT_ACTION]
    valid = 0
    last_good = 0
    for r in sorted(cps, key=lambda x: x.id):
        a = r.after if isinstance(r.after, dict) else {}
        try:
            hid, hh, mac = int(a.get("head_id", -1)), str(a.get("head_hash", "")), str(a.get("mac", ""))
        except (TypeError, ValueError):
            hid, hh, mac = -1, "", ""
        if not hmac.compare_digest(mac, checkpoint_mac(hid, hh)):
            problems.append(
                {
                    "audit_id": r.id,
                    "kind": "CHECKPOINT_FORGED",
                    "detail": "checkpoint signature is invalid (the checkpoint row was edited)",
                }
            )
            continue
        if hid == 0:
            valid += 1
            continue
        if stored.get(hid) != hh:
            problems.append(
                {
                    "audit_id": hid,
                    "kind": "CHECKPOINT_MISMATCH",
                    "detail": f"chain up to id {hid} differs from signed checkpoint row {r.id}: "
                    f"history in ids {last_good + 1}..{hid} was rewritten",
                    "range": [last_good + 1, hid],
                    "checkpoint_id": r.id,
                }
            )
            continue
        valid += 1
        last_good = max(last_good, hid)
    return problems, {"count": len(cps), "valid": valid, "last_verified_head_id": last_good or None}


# ------------------------------------------------------------------ verification


def check_receipt(stored: dict[int, str], receipt: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """An externally kept checkpoint {head_id, head_hash, mac}: genuine (MAC) and still matching the chain?"""
    try:
        hid, hh, mac = int(receipt["head_id"]), str(receipt["head_hash"]), str(receipt["mac"])
    except (KeyError, TypeError, ValueError):
        return (
            [{"audit_id": 0, "kind": "RECEIPT_FORGED", "detail": "receipt needs head_id, head_hash and mac"}],
            {"head_id": None, "signature_valid": False, "matches_chain": False},
        )
    sig_ok = hmac.compare_digest(mac, checkpoint_mac(hid, hh))
    matches = sig_ok and (stored.get(hid) == hh or (hid == 0 and hh == GENESIS))  # 0: taken on an empty chain
    problems: list[dict[str, Any]] = []
    if not sig_ok:
        problems.append(
            {
                "audit_id": hid,
                "kind": "RECEIPT_FORGED",
                "detail": "the receipt's signature is invalid (it was not issued by this server)",
            }
        )
    elif not matches:
        problems.append(
            {
                "audit_id": hid,
                "kind": "RECEIPT_MISMATCH",
                "detail": f"the chain up to id {hid} is no longer the one signed in the receipt: history "
                "at or before that id was rewritten, deleted or truncated",
                "range": [1, hid],
            }
        )
    return problems, {"head_id": hid, "signature_valid": sig_ok, "matches_chain": matches}


def verify_chain(session: Session, *, max_problems: int = 50, receipt: dict[str, Any] | None = None) -> dict[str, Any]:
    """Recompute the whole chain. ok=False at the first id whose row, link or entry does not match.

    Problem kinds: ROW_ALTERED (stored hash != recomputed), LINK_BROKEN (prev_hash != previous hash:
    an entry was deleted, inserted or re-ordered), ROW_DELETED (chain entry without its audit row),
    UNCHAINED_ROW (audit row older than the head without a chain entry), CHECKPOINT_MISMATCH (a signed
    checkpoint no longer matches the chain: history was rewritten and re-hashed), CHECKPOINT_FORGED,
    and with an external `receipt` RECEIPT_MISMATCH / RECEIPT_FORGED.
    """
    t0 = time.perf_counter()
    verified_at = utcnow()
    chain = list(
        session.execute(
            select(AuditChain.audit_id, AuditChain.prev_hash, AuditChain.hash).order_by(AuditChain.audit_id)
        ).all()
    )
    rows = {r.id: r for r in session.scalars(select(AuditLog).order_by(AuditLog.id))}
    problems: list[dict[str, Any]] = []
    expected_prev = GENESIS
    chained: set[int] = set()
    for audit_id, prev_hash, stored in chain:
        chained.add(audit_id)
        row = rows.get(audit_id)
        if prev_hash != expected_prev:
            problems.append(
                {
                    "audit_id": audit_id,
                    "kind": "LINK_BROKEN",
                    "detail": "prev_hash does not equal the previous entry's hash",
                }
            )
        if row is None:
            problems.append(
                {
                    "audit_id": audit_id,
                    "kind": "ROW_DELETED",
                    "detail": "chain entry exists but the audit row is missing",
                }
            )
        elif chain_hash(prev_hash, row) != stored:
            problems.append(
                {"audit_id": audit_id, "kind": "ROW_ALTERED", "detail": "recomputed hash differs from the stored hash"}
            )
        expected_prev = stored
    head_id = chain[-1][0] if chain else 0
    unchained_tail = 0
    for rid in rows:
        if rid in chained:
            continue
        if rid < head_id:
            problems.append(
                {
                    "audit_id": rid,
                    "kind": "UNCHAINED_ROW",
                    "detail": "audit row older than the chain head has no chain entry",
                }
            )
        else:
            unchained_tail += 1
    stored_hashes = {a: h for a, _p, h in chain}
    cp_problems, cp_info = _check_checkpoints(rows, stored_hashes)
    problems.extend(cp_problems)
    receipt_info: dict[str, Any] | None = None
    if receipt is not None:
        rc_problems, receipt_info = check_receipt(stored_hashes, receipt)
        problems.extend(rc_problems)
    problems.sort(key=lambda p: (p["audit_id"], p["kind"]))
    return {
        "ok": not problems,
        "checked": len(chain),
        "audit_rows": len(rows),
        "unchained_tail": unchained_tail,
        "first_bad_id": problems[0]["audit_id"] if problems else None,
        "first_bad_kind": problems[0]["kind"] if problems else None,
        "problems": problems[:max_problems],
        "problems_total": len(problems),
        "head_id": head_id or None,
        "head_hash": chain[-1][2] if chain else GENESIS,
        "algorithm": HASH_ALGORITHM,
        "genesis": GENESIS,
        "checkpoints": cp_info,
        "checkpoint_algorithm": MAC_ALGORITHM,
        "receipt": receipt_info,
        "verified_at": verified_at.isoformat() + "Z",
        "duration_ms": round((time.perf_counter() - t0) * 1000, 2),
    }
