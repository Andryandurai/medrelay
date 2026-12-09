from __future__ import annotations

from dataclasses import fields
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.rbac import get_current_user, require_permission
from app.db.models import AppSetting, User
from app.db.session import get_db
from app.engines.params import EngineParams, load_params, params_dict
from app.services.audit import write_audit

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("")
def get_params(_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"params": params_dict(load_params(db)), "defaults": params_dict(EngineParams())}


@router.put("")
def put_params(body: dict[str, Any], user: User = Depends(require_permission("settings:manage")),
               db: Session = Depends(get_db)) -> dict[str, Any]:
    valid = {f.name for f in fields(EngineParams)}
    unknown = [k for k in body if k not in valid]
    if unknown:
        raise HTTPException(422, f"Unknown settings: {', '.join(unknown)}")
    before = params_dict(load_params(db))
    for k, v in body.items():
        row = db.get(AppSetting, k)
        if row is None:
            db.add(AppSetting(key=k, value=v))
        else:
            row.value = v
    db.flush()
    after = params_dict(load_params(db))
    write_audit(db, user_id=user.id, action="SETTINGS_UPDATE", entity="settings", before=before, after=after)
    db.commit()
    return {"params": after, "defaults": params_dict(EngineParams())}
