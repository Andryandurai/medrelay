"""Audit log writer with a tamper-evident hash chain. Every state-changing action calls write_audit().

Hash chain (one audit_chain row per audit_log row, in id order):

    payload_i = canonical JSON of the audited fields of row i
                (id, ts, sim_date, user_id, action, entity, entity_id, before, after, reason)
    hash_i    = SHA-256( prev_hash_i || payload_i )     prev_hash_i = hash_{i-1};  prev_hash_1 = 64 zeros

Canonical JSON = sorted keys, no whitespace, UTF-8, ISO dates; `before`/`after` are normalised exactly as
the JSON column stores them, so the hash computed at write time equals the one recomputed from the DB.
Changing any audited field, deleting a row, or deleting / re-ordering a chain entry breaks the chain at
that id (verify_chain). Limit: an attacker with DB write access who rewrites a row AND recomputes every
later hash is detected only against a head hash recorded elsewhere (verify returns head_hash for that).
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditChain, AuditLog, utcnow
from app.engines.common import get_sim_date

GENESIS = "0" * 64
HASH_ALGORITHM = "sha256(prev_hash || canonical_json(row))"
AUDITED_FIELDS = ("id", "ts", "sim_date", "user_id", "action", "entity", "entity_id", "before", "after", "reason")


# ------------------------------------------------------------------ canonical form + hashing


def _iso(v: date | datetime | None) -> str | None:
    return None if v is None else v.isoformat()


def _json_norm(v: Any) -> Any:
    """What the JSON column gives back after a round trip (int keys -> str, tuples -> lists)."""
    return None if v is None else json.loads(json.dumps(v))


def canonical_payload(row: AuditLog) -> str:
    obj = {
        "id": row.id, "ts": _iso(row.ts), "sim_date": _iso(row.sim_date), "user_id": row.user_id,
        "action": row.action, "entity": row.entity, "entity_id": row.entity_id,
        "before": _json_norm(row.before), "after": _json_norm(row.after), "reason": row.reason,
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


# ------------------------------------------------------------------ verification


def verify_chain(session: Session, *, max_problems: int = 50) -> dict[str, Any]:
    """Recompute the whole chain. ok=False at the first id whose row, link or entry does not match.

    Problem kinds: ROW_ALTERED (stored hash != recomputed), LINK_BROKEN (prev_hash != previous hash:
    an entry was deleted, inserted or re-ordered), ROW_DELETED (chain entry without its audit row),
    UNCHAINED_ROW (audit row older than the head without a chain entry).
    """
    t0 = time.perf_counter()
    verified_at = utcnow()
    chain = list(session.execute(
        select(AuditChain.audit_id, AuditChain.prev_hash, AuditChain.hash).order_by(AuditChain.audit_id)).all())
    rows = {r.id: r for r in session.scalars(select(AuditLog).order_by(AuditLog.id))}
    problems: list[dict[str, Any]] = []
    expected_prev = GENESIS
    chained: set[int] = set()
    for audit_id, prev_hash, stored in chain:
        chained.add(audit_id)
        row = rows.get(audit_id)
        if prev_hash != expected_prev:
            problems.append({"audit_id": audit_id, "kind": "LINK_BROKEN",
                             "detail": "prev_hash does not equal the previous entry's hash"})
        if row is None:
            problems.append({"audit_id": audit_id, "kind": "ROW_DELETED",
                             "detail": "chain entry exists but the audit row is missing"})
        elif chain_hash(prev_hash, row) != stored:
            problems.append({"audit_id": audit_id, "kind": "ROW_ALTERED",
                             "detail": "recomputed hash differs from the stored hash"})
        expected_prev = stored
    head_id = chain[-1][0] if chain else 0
    unchained_tail = 0
    for rid in rows:
        if rid in chained:
            continue
        if rid < head_id:
            problems.append({"audit_id": rid, "kind": "UNCHAINED_ROW",
                             "detail": "audit row older than the chain head has no chain entry"})
        else:
            unchained_tail += 1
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
        "verified_at": verified_at.isoformat() + "Z",
        "duration_ms": round((time.perf_counter() - t0) * 1000, 2),
    }
