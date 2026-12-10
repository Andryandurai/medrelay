"""Daily AI briefing: GET /briefing?lang=en|ta|hi (perm briefing:read)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.rbac import facility_scope, require_permission
from app.db.models import User
from app.db.session import get_db
from app.engines.explain import build_briefing

router = APIRouter(prefix="/briefing", tags=["insights"])


@router.get("")
def briefing(lang: str = Query("en", pattern="^(en|ta|hi)$"),
             user: User = Depends(require_permission("briefing:read")),
             db: Session = Depends(get_db)) -> dict[str, Any]:
    """Today's briefing in English, Tamil or Hindi: top risks and actions (perm briefing:read; facility-scoped)."""
    out = build_briefing(db, lang=lang, scope_facility_id=facility_scope(user))
    db.commit()
    return out
