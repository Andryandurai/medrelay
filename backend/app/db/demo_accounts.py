"""The six fictional demo accounts. Seeded only when DEMO_MODE=true."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.models import Facility, User

DEMO_PASSWORD = "Demo@12345"  # public demo password; accounts exist only when DEMO_MODE=true  # nosec B105

# facility_ref: "A"/"B"/"C" = Facility.scenario_label; "WAREHOUSE" = the facility of type WAREHOUSE
DEMO_ACCOUNTS: list[dict[str, str | None]] = [
    {
        "email": "admin@medrelay.demo",
        "name": "Dr. Kavya Raman",
        "role": "ADMIN",
        "title": "District Drug Officer",
        "facility_ref": None,
        "description": "Everything: command centre, approvals above threshold, budget, "
        "scenario lab, time machine, impact, users, audit.",
    },
    {
        "email": "officer@medrelay.demo",
        "name": "Arun Prakash",
        "role": "OFFICER",
        "title": "District Supply Officer",
        "facility_ref": None,
        "description": "Creates, edits and approves transfers under the threshold; procurement planner; AI briefing.",
    },
    {
        "email": "pharmacist.a@medrelay.demo",
        "name": "Fathima S.",
        "role": "PHARMACIST",
        "title": "Pharmacist, Facility A (District HQ Hospital)",
        "facility_ref": "A",
        "description": "Own stock and alerts (Medicine X critical); requests transfers; confirms receipt.",
    },
    {
        "email": "pharmacist.b@medrelay.demo",
        "name": "Ravi K.",
        "role": "PHARMACIST",
        "title": "Pharmacist, Facility B (CHC)",
        "facility_ref": "B",
        "description": "Donor side: sees its near-expiry X batch; confirms dispatch; also Y critical.",
    },
    {
        "email": "warehouse@medrelay.demo",
        "name": "Selvi M.",
        "role": "WAREHOUSE",
        "title": "Warehouse Manager",
        "facility_ref": "WAREHOUSE",
        "description": "Warehouse stock, supplier lead times, PO fulfilment, cold-chain van schedule.",
    },
    {
        "email": "auditor@medrelay.demo",
        "name": "N. Iyer",
        "role": "AUDITOR",
        "title": "Auditor (read-only)",
        "facility_ref": None,
        "description": "Read-only everything plus the full audit log.",
    },
]


def _facility_id(session: Session, ref: str | None) -> int | None:
    if ref is None:
        return None
    if ref == "WAREHOUSE":
        f = session.scalars(select(Facility).where(Facility.type == "WAREHOUSE")).first()
    else:
        f = session.scalars(select(Facility).where(Facility.scenario_label == ref)).first()
    return f.id if f else None


def seed_demo_users(session: Session) -> list[User]:
    """Create (or refresh) the six demo users. Call after facilities exist."""
    pw_hash = hash_password(DEMO_PASSWORD)
    users: list[User] = []
    for acc in DEMO_ACCOUNTS:
        email = str(acc["email"])
        u = session.scalars(select(User).where(User.email == email)).first()
        if u is None:
            u = User(email=email, password_hash=pw_hash)
            session.add(u)
        u.name = str(acc["name"])
        u.role = str(acc["role"])
        u.title = str(acc["title"])
        u.facility_id = _facility_id(session, acc["facility_ref"])
        u.is_demo = True
        users.append(u)
    session.flush()
    return users
