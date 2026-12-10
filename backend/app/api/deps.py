"""Helpers shared by the routers: one mapping from domain errors to HTTP responses."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.errors import DomainError
from app.engines.procurement import ProcurementError

T = TypeVar("T")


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
