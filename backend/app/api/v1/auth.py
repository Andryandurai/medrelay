"""Sign-in and identity: POST /auth/login, GET /auth/me, GET /auth/demo-accounts.

Login is rate-limited per client IP and per email and returns a JWT. Demo accounts sign in only when
DEMO_MODE=true, and the demo-account list is 404 otherwise.
"""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.ratelimit import client_ip, login_limiter
from app.core.rbac import facility_scope, get_current_user, permissions_for
from app.core.security import create_token, verify_password, verify_password_or_dummy
from app.db.demo_accounts import DEMO_ACCOUNTS, DEMO_PASSWORD
from app.db.models import Facility, User
from app.db.session import get_db

router = APIRouter(prefix="/auth", tags=["auth"])

LOGIN_FAILED = "Incorrect email or password"  # same text for an unknown email and a wrong password
TOO_MANY = "Too many failed sign-in attempts. Try again later."


class LoginIn(BaseModel):
    """Sign-in request body."""

    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)


def user_out(db: Session, u: User) -> dict:
    """The signed-in user as returned by /auth/login and /auth/me (never the password hash)."""
    fac = db.get(Facility, u.facility_id) if u.facility_id else None
    return {
        "id": u.id,
        "email": u.email,
        "name": u.name,
        "title": u.title,
        "role": u.role,
        "facility_id": u.facility_id,
        "facility_name": fac.name if fac else None,
        "facility_label": fac.scenario_label if fac else None,
        "scope": "NETWORK" if facility_scope(u) is None else "FACILITY",
        "permissions": permissions_for(u.role),
    }


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)) -> dict:
    """Sign in. Brute-force protection: after LOGIN_MAX_FAILURES failed attempts from one client IP or for one
    email within LOGIN_WINDOW_SECONDS, attempts get 429 with Retry-After (the password is then not checked).
    Exception: in DEMO_MODE a demo account with its published password still signs in, so the one-click demo
    login cannot be locked out by someone else's failures (there is no secret to guess there)."""
    st = get_settings()
    email = body.email.strip().lower()
    keys = (f"ip:{client_ip(request)}", f"email:{email}")
    limiter = login_limiter()
    u = db.scalars(select(User).where(User.email == email)).first()
    # Check and count in one step, BEFORE the slow password check: parallel requests cannot all pass the check.
    retry, stamp = limiter.acquire(*keys)
    if retry:
        public_demo = u is not None and u.is_demo and st.demo_mode
        # The published password is compared first (constant time, bytes: any characters), so blocked guesses
        # cost no argon2 work (64 MiB each); only that password goes on to the real check.
        published = hmac.compare_digest(body.password.encode(), DEMO_PASSWORD.encode())
        if not (public_demo and published and u is not None and verify_password(body.password, u.password_hash)):
            raise HTTPException(429, TOO_MANY, headers={"Retry-After": str(retry)})
    elif not verify_password_or_dummy(body.password, u.password_hash if u else None):
        raise HTTPException(401, LOGIN_FAILED)  # the attempt counted by acquire() stays: a failure
    elif stamp is not None:
        limiter.undo(stamp, *keys)  # right password: the attempt was not a failure
    if u is None:  # not reachable: both checks above pass only for an existing user (narrows the type)
        raise HTTPException(401, LOGIN_FAILED)
    if u.is_demo and not st.demo_mode:
        raise HTTPException(403, "Demo accounts are disabled")
    limiter.reset(keys[1])  # a successful sign-in clears that account's failures (not the IP's)
    token = create_token(u.id, u.role)
    return {"access_token": token, "token_type": "bearer", "user": user_out(db, u)}  # OAuth2 token type, not a password  # nosec B105


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    """The signed-in user with role, permissions and facility."""
    return user_out(db, user)


@router.get("/demo-accounts")
def demo_accounts(db: Session = Depends(get_db)) -> list[dict]:
    """The demo accounts for the sign-in cards (404 unless DEMO_MODE=true)."""
    if not get_settings().demo_mode:
        raise HTTPException(404, "Not found")
    out = []
    for acc in DEMO_ACCOUNTS:
        u = db.scalars(select(User).where(User.email == acc["email"])).first()
        fac = db.get(Facility, u.facility_id) if u and u.facility_id else None
        out.append(
            {
                "email": acc["email"],
                "name": acc["name"],
                "role": acc["role"],
                "title": acc["title"],
                "description": acc["description"],
                "facility_name": fac.name if fac else None,
                "password": DEMO_PASSWORD,
                "available": u is not None,
            }
        )
    return out
