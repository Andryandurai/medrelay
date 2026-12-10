"""Helpers shared by the routers: domain-error mapping, facility scope, proposal visibility and run serializers."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Annotated, TypeVar

from fastapi import HTTPException, Path, Query
from sqlalchemy.orm import Session

from app.core.errors import DomainError
from app.core.rbac import facility_scope
from app.db.models import EngineRun, TransferProposal, User
from app.engines.common import get_sim_date
from app.engines.procurement import ProcurementError
from app.services.transfers import visible_to

T = TypeVar("T")

# Ids are SQLite INTEGERs: anything above 2**63 - 1 would overflow in the driver (500), so it is a 422 here.
MAX_ID = 2**63 - 1
IdPath = Annotated[int, Path(ge=1, le=MAX_ID)]
IdQuery = Annotated[int, Query(ge=1, le=MAX_ID)]
OptIdQuery = Annotated[int | None, Query(ge=1, le=MAX_ID)]
MAX_QTY = 1_000_000  # units in one request: far above any facility's stock
MAX_REASON = 500  # characters of a free-text reason (it is stored and chained into the audit log)


def http_error(exc: DomainError | ProcurementError) -> HTTPException:
    """The HTTP error for a domain error: its `status_code` becomes the status and its message the `detail`."""
    return HTTPException(exc.status_code, str(exc))


def run_service(db: Session, fn: Callable[[], T]) -> T:
    """Run a state-changing service call: commit on success; on a DomainError roll back and raise its HTTP error."""
    try:
        out = fn()
    except DomainError as exc:
        db.rollback()
        raise http_error(exc) from exc
    db.commit()
    return out


def run_sim_date(db: Session, run_id: str | None) -> date:
    """The simulated 'today' of a run (falls back to the current sim date)."""
    run = db.get(EngineRun, run_id) if run_id else None
    return run.sim_date if run is not None else get_sim_date(db)


def scoped_facility(user: User, facility_id: int | None) -> int | None:
    """Effective facility filter: pharmacists are pinned to their own facility (403 for another one)."""
    scope = facility_scope(user)
    if scope is None:
        return facility_id
    if facility_id is not None and facility_id != scope:
        raise HTTPException(403, "You can only view your own facility")
    return scope


def get_visible(db: Session, proposal_id: int, user: User) -> TransferProposal:
    """The proposal if the caller may see it; 404 otherwise, so an out-of-scope proposal is not revealed."""
    p = db.get(TransferProposal, proposal_id)
    if p is None or not visible_to(user, p):
        raise HTTPException(404, f"Proposal {proposal_id} not found")
    return p


def parse_status(status: str | None) -> list[str] | None:
    """A comma-separated status filter as upper-case names (None when empty)."""
    if not status:
        return None
    return [s.strip().upper() for s in status.split(",") if s.strip()]


def run_out(r: EngineRun) -> dict:
    """One engine run as returned by /engine/runs and the simulation endpoints."""
    return {
        "id": r.id,
        "sim_date": r.sim_date.isoformat(),
        "trigger": r.trigger,
        "status": r.status,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        "duration_ms": r.duration_ms,
        "engine_version": r.engine_version,
        "steps": r.steps or [],
    }
