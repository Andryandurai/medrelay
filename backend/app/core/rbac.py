"""Roles, permissions and FastAPI auth dependencies.

Use in routers:
    user: User = Depends(get_current_user)                 # any logged-in user
    user: User = Depends(require_permission("proposal:approve"))
    scope = facility_scope(user)   # None = sees all facilities; int = own facility only
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decode_token
from app.db.models import User
from app.db.session import get_db

ROLES = ("ADMIN", "OFFICER", "PHARMACIST", "WAREHOUSE", "AUDITOR")

PERMISSIONS: dict[str, set[str]] = {
    "ADMIN": {
        "proposal:approve",
        "proposal:approve_any",
        "proposal:reject",
        "proposal:edit",
        "proposal:create",
        "transfer:dispatch",
        "transfer:receive",
        "procurement:manage",
        "engine:recompute",
        "sim:control",
        "impact:run",
        "audit:read",
        "settings:manage",
        "briefing:read",
        "upload:manage",
        "medicine:edit",
    },
    "OFFICER": {
        "proposal:approve",
        "proposal:reject",
        "proposal:edit",
        "proposal:create",
        "procurement:manage",
        "engine:recompute",
        "briefing:read",
    },
    # Pharmacists and warehouse act only for their OWN facility (checked in services).
    "PHARMACIST": {"proposal:create", "transfer:dispatch", "transfer:receive"},
    "WAREHOUSE": {"transfer:dispatch", "transfer:receive", "briefing:read"},
    "AUDITOR": {"audit:read", "briefing:read"},
}

# Roles that see every facility in full. Others see their own facility in full and
# other facilities only as aggregated shareable stock (availability finder).
NETWORK_ROLES = {"ADMIN", "OFFICER", "AUDITOR", "WAREHOUSE"}

_bearer = HTTPBearer(auto_error=False)


def permissions_for(role: str) -> list[str]:
    return sorted(PERMISSIONS.get(role, set()))


def has_permission(user: User, perm: str) -> bool:
    return perm in PERMISSIONS.get(user.role, set())


def facility_scope(user: User) -> int | None:
    """None -> user may see all facilities; otherwise the only facility id in full view."""
    return None if user.role in NETWORK_ROLES else user.facility_id


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None or not creds.credentials:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    payload = decode_token(creds.credentials)
    if not payload or "sub" not in payload:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    user = db.get(User, int(payload["sub"]))
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown user")
    if user.is_demo and not get_settings().demo_mode:  # a demo token stops working when demo mode is switched off
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Demo accounts are disabled")
    return user


def require_permission(perm: str) -> Callable[..., User]:
    def dep(user: User = Depends(get_current_user)) -> User:
        if not has_permission(user, perm):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {perm}")
        return user

    return dep


def require_roles(*roles: str) -> Callable[..., User]:
    def dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Role not allowed")
        return user

    return dep
