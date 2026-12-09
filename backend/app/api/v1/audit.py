"""Audit log: GET /audit?entity=&entity_id=&user_id=&limit=200 (perm audit:read)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rbac import require_permission
from app.db.models import AuditLog, User
from app.db.session import get_db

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
