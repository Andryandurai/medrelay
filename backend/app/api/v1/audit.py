"""Audit log (perm audit:read).

GET /audit?entity=&entity_id=&user_id=&limit=200   rows, newest first
GET /audit/verify                                    recompute the tamper-evident hash chain
GET /audit/chain/{audit_id}                          one entry with its canonical payload (verify by hand)
POST /audit/checkpoint                               sign the current chain head (HMAC, auditor action)
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rbac import require_permission
from app.db.models import AuditChain, AuditLog, User
from app.db.session import get_db
from app.services.audit import (
    HASH_ALGORITHM,
    MAC_ALGORITHM,
    canonical_payload,
    chain_hash,
    ensure_chain,
    verify_chain,
    write_checkpoint,
)

router = APIRouter(prefix="/audit", tags=["insights"])


@router.get("")
def list_audit(entity: str | None = None, entity_id: str | None = None, user_id: int | None = Query(None, ge=0, le=2**63 - 1),
               limit: int = Query(200, ge=1, le=1000),
               _user: User = Depends(require_permission("audit:read")),
               db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    q = select(AuditLog, User.name).outerjoin(User, User.id == AuditLog.user_id)
    if entity:
        q = q.where(AuditLog.entity == entity)
    if entity_id:
        q = q.where(AuditLog.entity_id == str(entity_id))
    if user_id is not None:
        q = q.where(AuditLog.user_id == user_id)
    rows = db.execute(q.order_by(AuditLog.ts.desc(), AuditLog.id.desc()).limit(limit)).all()
    return [{
        "id": a.id, "ts": a.ts.isoformat() if a.ts else None,
        "sim_date": a.sim_date.isoformat() if a.sim_date else None, "user_id": a.user_id, "user_name": name,
        "action": a.action, "entity": a.entity, "entity_id": a.entity_id, "before": a.before, "after": a.after,
        "reason": a.reason,
    } for a, name in rows]


@router.get("/verify")
def verify(_user: User = Depends(require_permission("audit:read")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Backfill entries for rows newer than the chain head (idempotent), then recompute every hash."""
    backfilled = ensure_chain(db)
    if backfilled:
        db.commit()
    out = verify_chain(db)
    out["backfilled"] = backfilled
    return out


@router.get("/chain/{audit_id}")
def chain_entry(audit_id: int = Path(..., ge=1, le=2**63 - 1),
                _user: User = Depends(require_permission("audit:read")),
                db: Session = Depends(get_db)) -> dict[str, Any]:
    entry = db.get(AuditChain, audit_id)
    row = db.get(AuditLog, audit_id)
    if entry is None and row is None:
        raise HTTPException(404, f"Unknown audit row {audit_id}")
    payload = canonical_payload(row) if row is not None else None
    recomputed = chain_hash(entry.prev_hash, row) if (row is not None and entry is not None) else None
    return {
        "audit_id": audit_id, "algorithm": HASH_ALGORITHM,
        "prev_hash": entry.prev_hash if entry else None, "hash": entry.hash if entry else None,
        "canonical_payload": payload, "recomputed_hash": recomputed,
        "matches": bool(entry is not None and recomputed == entry.hash),
    }


@router.post("/checkpoint")
def checkpoint(user: User = Depends(require_permission("audit:read")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Sign the current head. A later full rewrite of the chain cannot reproduce this signature."""
    row = write_checkpoint(db, user.id)
    db.commit()
    return {"checkpoint_id": row.id, **(row.after or {}), "algorithm": MAC_ALGORITHM}
