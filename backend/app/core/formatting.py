"""Small formatting helpers shared by the routers and services."""

from __future__ import annotations

from datetime import date, datetime


def iso(v: date | datetime | None) -> str | None:
    """ISO 8601 text of a date or datetime; None stays None."""
    return None if v is None else v.isoformat()
