"""Shared serializers for FacilityRef / MedicineRef (docs/API.md).

Used by the routers, the services, the simulator views and the engines, so it lives below the HTTP layer.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Facility, Medicine
from app.engines.common import medicine_label


def facility_ref(f: Facility | None) -> dict[str, Any] | None:
    """The short facility reference used in API bodies (id, code, name, scenario label)."""
    if f is None:
        return None
    return {"id": f.id, "code": f.code, "name": f.name, "label": f.scenario_label}


def facility_ref_geo(f: Facility | None) -> dict[str, Any] | None:
    """facility_ref plus the coordinates, for maps."""
    d = facility_ref(f)
    if d is not None and f is not None:
        d.update(lat=f.lat, lon=f.lon)
    return d


def medicine_ref(m: Medicine | None) -> dict[str, Any] | None:
    """The short medicine reference used in API bodies."""
    if m is None:
        return None
    return {
        "id": m.id,
        "code": m.code,
        "name": f"{m.generic_name} {m.strength}",
        "display_name": medicine_label(m),
        "label": m.scenario_label,
        "ved_class": m.ved_class,
        "cold_chain": m.cold_chain,
        "unit": m.unit,
    }


def load_refs(session: Session) -> tuple[dict[int, Facility], dict[int, Medicine]]:
    """Batch-load all facilities and medicines (small tables) for list endpoints."""
    facs = {f.id: f for f in session.scalars(select(Facility))}
    meds = {m.id: m for m in session.scalars(select(Medicine))}
    return facs, meds
