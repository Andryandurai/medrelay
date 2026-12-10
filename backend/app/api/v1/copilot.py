"""AI decision copilot: POST /copilot/ask, GET /copilot/examples.

Any logged-in user (read-only, scoped by RBAC: pharmacists see their own facility in full). Opening it
to every role is safe because every tool applies the caller's own scope and permissions (see
docs/DECISIONS.md and docs/engines/copilot.md). Every question is logged to copilot_log (the only write).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.ratelimit import copilot_limiter
from app.core.rbac import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.engines.copilot import MAX_QUESTION_CHARS, ask, examples

router = APIRouter(prefix="/copilot", tags=["copilot"])


class AskIn(BaseModel):
    """A copilot question and the answer language."""

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    lang: Literal["en", "ta"] = "en"


@router.post("/ask")
def copilot_ask(body: AskIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Answer a question with read-only tools under the caller's scope; every question is logged (429 if too many)."""
    retry, _ = copilot_limiter().acquire(f"user:{user.id}")
    if retry:
        raise HTTPException(429, "Too many questions; try again shortly", headers={"Retry-After": str(retry)})
    out = ask(db, user, body.question, lang=body.lang)
    db.commit()
    return out


@router.get("/examples")
def copilot_examples(lang: str = Query("en", pattern="^(en|ta)$"), user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)) -> dict[str, Any]:
    """Example questions for the copilot, in English or Tamil."""
    return examples(db, user, lang=lang)
