"""Medicine catalogue. VED class is editable by authorised roles (audited)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import IdPath
from app.core.rbac import get_current_user, require_permission
from app.db.models import Medicine, User
from app.db.session import get_db
from app.services.audit import write_audit
from app.sim.views import medicine_out

router = APIRouter(prefix="/medicines", tags=["medicines"])


class MedicinePatch(BaseModel):
    """Editable medicine fields: the VED criticality class."""

    ved_class: Literal["V", "E", "D"]


@router.get("")
def list_medicines(_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    """The medicine catalogue."""
    return [medicine_out(m) for m in db.scalars(select(Medicine).order_by(Medicine.id))]


@router.patch("/{medicine_id}")
def patch_medicine(
    medicine_id: IdPath,
    body: MedicinePatch,
    user: User = Depends(require_permission("medicine:edit")),
    db: Session = Depends(get_db),
) -> dict:
    """Change a medicine's VED class (perm medicine:edit; audited; 404 if unknown)."""
    m = db.get(Medicine, medicine_id)
    if m is None:
        raise HTTPException(404, "Medicine not found")
    before = {"ved_class": m.ved_class}
    m.ved_class = body.ved_class
    write_audit(
        db,
        user_id=user.id,
        action="MEDICINE_EDIT",
        entity="medicine",
        entity_id=m.id,
        before=before,
        after={"ved_class": m.ved_class},
    )
    db.commit()
    return medicine_out(m)
