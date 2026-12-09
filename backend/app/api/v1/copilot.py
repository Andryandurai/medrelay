"""AI decision copilot (plan 6.7 / plan 7): POST /copilot/ask, GET /copilot/examples.

Any logged-in user (read-only, scoped by RBAC: pharmacists see their own facility in full). The plan listed
officer/admin; opening it to every role is safe because every tool applies the caller's own scope and
permissions (recorded in docs/DECISIONS.md and docs/depth/copilot.md). Every question is logged to
copilot_log (the only write).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.rbac import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.engines.copilot import MAX_QUESTION_CHARS, ask, examples

router = APIRouter(prefix="/copilot", tags=["copilot"])


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    lang: Literal["en", "ta"] = "en"


@router.post("/ask")
def copilot_ask(body: AskIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    out = ask(db, user, body.question, lang=body.lang)
    db.commit()
    return out


@router.get("/examples")
def copilot_examples(lang: str = Query("en", pattern="^(en|ta)$"), user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)) -> dict[str, Any]:
    return examples(db, user, lang=lang)
