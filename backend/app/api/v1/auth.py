from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rbac import facility_scope, get_current_user, permissions_for
from app.core.security import create_token, verify_password
from app.db.demo_accounts import DEMO_ACCOUNTS, DEMO_PASSWORD
from app.db.models import Facility, User
from app.db.session import get_db

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


def user_out(db: Session, u: User) -> dict:
    fac = db.get(Facility, u.facility_id) if u.facility_id else None
    return {
        "id": u.id, "email": u.email, "name": u.name, "title": u.title, "role": u.role,
        "facility_id": u.facility_id, "facility_name": fac.name if fac else None,
        "facility_label": fac.scenario_label if fac else None,
        "scope": "NETWORK" if facility_scope(u) is None else "FACILITY",
        "permissions": permissions_for(u.role),
    }


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)) -> dict:
    u = db.scalars(select(User).where(User.email == body.email.strip().lower())).first()
    if u is None or not verify_password(body.password, u.password_hash):
        raise HTTPException(401, "Incorrect email or password")
    if u.is_demo and not get_settings().demo_mode:
        raise HTTPException(403, "Demo accounts are disabled")
    return {"access_token": create_token(u.id, u.role), "token_type": "bearer", "user": user_out(db, u)}


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    return user_out(db, user)


@router.get("/demo-accounts")
def demo_accounts(db: Session = Depends(get_db)) -> list[dict]:
    if not get_settings().demo_mode:
        raise HTTPException(404, "Not found")
    out = []
    for acc in DEMO_ACCOUNTS:
        u = db.scalars(select(User).where(User.email == acc["email"])).first()
        fac = db.get(Facility, u.facility_id) if u and u.facility_id else None
        out.append({
            "email": acc["email"], "name": acc["name"], "role": acc["role"], "title": acc["title"],
            "description": acc["description"], "facility_name": fac.name if fac else None,
            "password": DEMO_PASSWORD, "available": u is not None,
        })
    return out
