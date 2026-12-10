"""Simulated district network: 13 fictional facilities, routes and vehicles.

Everything here is SIMULATED. Names are invented (flowers, birds, rivers) in the fictional
"Kaveri Valley District (simulated)"; coordinates lie in a ~60 x 50 km box of central Tamil Nadu
so the map looks plausible, but no facility corresponds to a real one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.db.models import Facility, Route, Vehicle
from app.engines.geo import haversine_km
from app.engines.params import EngineParams

DISTRICT_NAME = "Kaveri Valley District (simulated)"


@dataclass(frozen=True)
class FacilitySpec:
    """One simulated facility: code, fictional name, type, block, coordinates, cold chain and capacity."""

    code: str
    name: str
    type: str
    label: str | None
    block: str
    lat: float
    lon: float
    cold_chain: bool
    capacity: int
    size: float  # demand size multiplier vs. the facility-type base rate (simulated assumption)


FACILITY_SPECS: tuple[FacilitySpec, ...] = (
    FacilitySpec(
        "WH-01",
        "Kaveri Valley District Drug Warehouse",
        "WAREHOUSE",
        None,
        "Jasmine Hill",
        11.120,
        78.975,
        True,
        250_000,
        0.0,
    ),
    FacilitySpec(
        "DH-01",
        "Jasmine Hill District HQ Hospital",
        "DISTRICT_HOSPITAL",
        "A",
        "Jasmine Hill",
        11.150,
        79.020,
        True,
        60_000,
        1.0,
    ),
    FacilitySpec(
        "CHC-01",
        "Kingfisher Bend Community Health Centre",
        "CHC",
        "B",
        "Kingfisher Bend",
        11.250,
        79.100,
        True,
        25_000,
        1.0,
    ),
    FacilitySpec(
        "CHC-02",
        "Peacock Ridge Community Health Centre",
        "CHC",
        None,
        "Peacock Ridge",
        11.320,
        78.840,
        True,
        25_000,
        1.15,
    ),
    FacilitySpec(
        "CHC-03",
        "Silver Stream Community Health Centre",
        "CHC",
        None,
        "Silver Stream",
        10.970,
        78.800,
        True,
        25_000,
        0.9,
    ),
    FacilitySpec(
        "PHC-01", "Lotus Pond Primary Health Centre", "PHC", "C", "Kingfisher Bend", 11.060, 79.120, False, 8_000, 1.0
    ),
    FacilitySpec(
        "PHC-02", "Mynah Grove Primary Health Centre", "PHC", None, "Jasmine Hill", 11.190, 78.930, True, 8_000, 1.1
    ),
    FacilitySpec(
        "PHC-03",
        "Marigold Fields Primary Health Centre",
        "PHC",
        None,
        "Peacock Ridge",
        11.360,
        78.950,
        False,
        8_000,
        0.75,
    ),
    FacilitySpec(
        "PHC-04",
        "Hornbill Ford Primary Health Centre",
        "PHC",
        None,
        "Silver Stream",
        10.930,
        78.920,
        False,
        8_000,
        0.85,
    ),
    FacilitySpec(
        "PHC-05", "Lily Creek Primary Health Centre", "PHC", None, "Peacock Ridge", 11.280, 78.760, False, 8_000, 0.6
    ),
    FacilitySpec(
        "PHC-06",
        "Sunbird Meadow Primary Health Centre",
        "PHC",
        None,
        "Silver Stream",
        11.020,
        78.740,
        False,
        8_000,
        0.7,
    ),
    FacilitySpec(
        "PHC-07",
        "Hibiscus Lane Primary Health Centre",
        "PHC",
        None,
        "Kingfisher Bend",
        11.300,
        79.220,
        True,
        8_000,
        1.25,
    ),
    FacilitySpec(
        "PHC-08", "Heron Banks Primary Health Centre", "PHC", None, "Jasmine Hill", 10.950, 79.200, False, 8_000, 0.95
    ),
)

SPEC_BY_CODE: dict[str, FacilitySpec] = {s.code: s for s in FACILITY_SPECS}

# (code, base facility code, cold chain, capacity in units)
VEHICLE_SPECS: tuple[tuple[str, str, bool, int], ...] = (
    ("VAN-CC-01", "WH-01", True, 3_000),
    ("VAN-CC-02", "DH-01", True, 2_000),
    ("VAN-01", "WH-01", False, 8_000),
    ("VAN-02", "DH-01", False, 6_000),
)


def facility_cold_chain_ok(f: Facility) -> bool:
    """True when the facility has cold-chain storage and its fridge is online."""
    return bool(f.has_cold_chain and f.fridge_online)


def route_cold_chain_ok(receiver: Facility | None, available: bool, minutes: float, params: EngineParams) -> bool:
    """A cold-chain transfer is possible on this (directed) route: the road is open, the trip fits the
    cold-box limit and the RECEIVING facility has working cold-chain storage. The sender's own fridge is
    not required, so stock can still be evacuated from a facility whose fridge failed."""
    return bool(
        receiver is not None
        and facility_cold_chain_ok(receiver)
        and available
        and minutes <= params.max_cold_chain_hours * 60
    )


def route_metrics(a: Facility, b: Facility, params: EngineParams) -> tuple[float, float, float]:
    """(road distance km, travel minutes, cost per trip INR) between two facilities."""
    km = haversine_km(a.lat, a.lon, b.lat, b.lon) * params.road_factor
    minutes = km / params.avg_speed_kmh * 60.0
    cost = 300.0 + 18.0 * km  # simulated: fixed van cost + fuel/driver per km
    return round(km, 1), round(minutes, 1), round(cost, 0)


def build_network(session: Session, today: date, params: EngineParams) -> dict[str, Facility]:
    """Insert facilities, routes for every ordered pair, and vehicles. Returns facilities by code."""
    facs: dict[str, Facility] = {}
    for spec in FACILITY_SPECS:
        f = Facility(
            code=spec.code,
            name=spec.name,
            type=spec.type,
            scenario_label=spec.label,
            block=spec.block,
            lat=spec.lat,
            lon=spec.lon,
            has_cold_chain=spec.cold_chain,
            storage_capacity=spec.capacity,
            last_data_update=today,
            fridge_online=True,
        )
        session.add(f)
        facs[spec.code] = f
    session.flush()

    rows = []
    for a in facs.values():
        for b in facs.values():
            if a.id == b.id:
                continue
            km, minutes, cost = route_metrics(a, b, params)
            cc_ok = route_cold_chain_ok(b, True, minutes, params)
            rows.append(
                {
                    "from_facility_id": a.id,
                    "to_facility_id": b.id,
                    "distance_km": km,
                    "base_travel_minutes": minutes,
                    "travel_minutes": minutes,
                    "cold_chain_ok": cc_ok,
                    "cost_per_trip_inr": cost,
                    "available": True,
                }
            )
    session.execute(insert(Route), rows)

    session.execute(
        insert(Vehicle),
        [
            {"code": code, "base_facility_id": facs[base].id, "cold_chain": cc, "capacity_units": cap}
            for code, base, cc, cap in VEHICLE_SPECS
        ],
    )
    session.flush()
    return facs


def refresh_route_state(
    session: Session,
    params: EngineParams,
    *,
    flooded_closed: set[tuple[int, int]] | None = None,
    flooded_slow: set[tuple[int, int]] | None = None,
    slow_factor: float = 3.0,
) -> None:
    """Recompute route travel time / availability / cold-chain flag from base values + scenario state."""
    closed = flooded_closed or set()
    slow = flooded_slow or set()
    facs = {f.id: f for f in session.scalars(select(Facility))}
    for r in session.scalars(select(Route)):
        key = (r.from_facility_id, r.to_facility_id)
        r.available = key not in closed
        r.travel_minutes = round(r.base_travel_minutes * (slow_factor if key in slow else 1.0), 1)
        r.cold_chain_ok = route_cold_chain_ok(facs.get(r.to_facility_id), r.available, r.travel_minutes, params)
    session.flush()


def nearest(facs: list[Facility], origin: Facility, k: int) -> list[Facility]:
    """The k facilities nearest to origin (straight-line distance, then code)."""
    others = [f for f in facs if f.id != origin.id]
    others.sort(key=lambda f: (haversine_km(origin.lat, origin.lon, f.lat, f.lon), f.code))
    return others[:k]
