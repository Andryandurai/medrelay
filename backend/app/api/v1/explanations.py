"""Explanations: GET /explanations/{subject_type}/{subject_id}?lang=en|ta|hi."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.rbac import facility_scope, get_current_user
from app.db.models import User
from app.db.session import get_db
from app.engines.explain import SubjectNotFound, get_explanation

router = APIRouter(prefix="/explanations", tags=["insights"])


@router.get("/{subject_type}/{subject_id}")
def explanation(
    subject_type: str,
    subject_id: str,
    lang: str = Query("en", pattern="^(en|ta|hi)$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Plain-language explanation of a risk, proposal, expiry or suggestion (404 if unknown or out of scope)."""
    try:
        out = get_explanation(db, subject_type, subject_id, lang=lang, scope_facility_id=facility_scope(user))
    except SubjectNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    db.commit()
    return out
