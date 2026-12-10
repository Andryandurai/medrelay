"""Simulation controls: state, time machine, scenario lab, reset demo."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import run_out
from app.core.config import get_settings
from app.core.exclusive import exclusive_sim_write
from app.core.rbac import get_current_user, require_permission
from app.db.models import User
from app.db.session import SessionLocal, get_db, reset_database
from app.engines.common import get_sim_state
from app.services.audit import write_audit
from app.sim import clock, scenarios
from app.sim.views import sim_state_out

router = APIRouter(prefix="/sim", tags=["sim"])


@router.get("/state")
def state(_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    """The simulated date, the scenario switches and the demo mode."""
    return sim_state_out(db)


@router.post("/advance")
def advance(
    days: int = Query(1, ge=1, le=30),
    user: User = Depends(require_permission("sim:control")),
    db: Session = Depends(get_db),
) -> dict:
    """Advance the simulated clock by 1 to 30 days and rerun the engines (perm sim:control)."""
    with exclusive_sim_write():
        before = get_sim_state(db).current_sim_date.isoformat()
        res = clock.advance(db, days, user.id)
        write_audit(
            db,
            user_id=user.id,
            action="SIM_ADVANCE",
            entity="sim_state",
            entity_id=1,
            before={"current_sim_date": before},
            after={
                "current_sim_date": res["state"].current_sim_date.isoformat(),
                "days": days,
                "run_id": res["run"].id,
            },
        )
        db.commit()
        return {"state": sim_state_out(db, res["state"]), "run": run_out(res["run"]), "events": res["events"]}


@router.post("/scenarios/{key}")
def toggle_scenario(
    key: str,
    active: bool = True,
    user: User = Depends(require_permission("sim:control")),
    db: Session = Depends(get_db),
) -> dict:
    """Switch a scenario on or off and rerun the engines (perm sim:control; 404 for an unknown scenario)."""
    with exclusive_sim_write():
        if key not in scenarios.SCENARIOS:
            raise HTTPException(404, f"Unknown scenario: {key}")
        before = list(get_sim_state(db).active_scenarios or [])
        run = scenarios.set_scenario(db, key, active)
        after = list(get_sim_state(db).active_scenarios or [])
        write_audit(
            db,
            user_id=user.id,
            action="SCENARIO_ON" if active else "SCENARIO_OFF",
            entity="scenario",
            entity_id=key,
            before={"active_scenarios": before},
            after={"active_scenarios": after},
        )
        db.commit()
        return {"state": sim_state_out(db), "run": run_out(run) if run is not None else None}


@router.post("/reset")
def reset(user: User = Depends(require_permission("sim:control")), db: Session = Depends(get_db)) -> dict:
    """Restore the working database from the seed (perm sim:control; demo mode only, else 404; 409 without a seed)."""
    if not get_settings().demo_mode:  # a reset erases the audit chain: never outside the demo
        raise HTTPException(404, "Not found")
    with exclusive_sim_write():
        user_id = user.id
        db.close()  # release our connection so the SQLite file can be replaced (Windows)
        if not reset_database():
            raise HTTPException(
                409, "No seed database found: build it with python -m app.db.seed_demo --out data/seed.db"
            )
        s = SessionLocal()
        try:
            write_audit(
                s,
                user_id=user_id,
                action="SIM_RESET",
                entity="sim_state",
                entity_id=1,
                reason="Reset demo to the Scenario 0 seed",
            )
            s.commit()
            return sim_state_out(s)
        finally:
            s.close()
