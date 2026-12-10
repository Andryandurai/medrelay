"""Scenario lab: toggle simulated disruptions, persist them in sim_state, rerun the pipeline.

Every scenario applies and reverts cleanly (toggle on then off restores the original state).
All affected facilities / medicines / routes are chosen deterministically from the simulated network.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import EngineRun, Facility, IncomingShipment, LeadTime, OutbreakEvent, Supplier
from app.engines.common import get_sim_state
from app.engines.params import load_params
from app.sim import demand, network


@dataclass(frozen=True)
class ScenarioSpec:
    """A scenario-lab disruption: key, display name and description."""

    key: str
    name: str
    description: str


SCENARIOS: dict[str, ScenarioSpec] = {
    s.key: s
    for s in (
        ScenarioSpec(
            "fever_outbreak",
            "Fever outbreak",
            "Fever-group and ORS demand rises by 150 % at three nearby PHCs for 10 days from activation.",
        ),
        ScenarioSpec(
            "supplier_delay",
            "Supplier delay",
            "Riverstone Pharma Supply (simulated) is 14 days late for its anti-infective medicines, "
            "including deliveries already on order.",
        ),
        ScenarioSpec(
            "flood",
            "Flood / road closure",
            "Monsoon flooding closes two roads in Kingfisher Bend block and triples travel time "
            "between the District HQ Hospital and Kingfisher Bend CHC.",
        ),
        ScenarioSpec(
            "cold_chain_failure",
            "Cold-chain failure",
            "The fridge at Peacock Ridge CHC fails: no cold-chain storage or cold-chain transfers there.",
        ),
        ScenarioSpec(
            "data_gap",
            "Data gap",
            "Lily Creek PHC stops reporting: its stock data is 5 days old while the scenario is active.",
        ),
    )
}

OUTBREAK_CENTRE = "PHC-03"  # Marigold Fields PHC + its 2 nearest PHCs
DELAY_SUPPLIER = "Riverstone Pharma Supply (simulated)"
DELAY_DAYS = 14.0
FLOOD_CLOSED = (("CHC-01", "PHC-07"), ("DH-01", "PHC-08"))
FLOOD_SLOW = (("DH-01", "CHC-01"),)
FLOOD_FACTOR = 3.0
COLD_CHAIN_FACILITY = "CHC-02"
DATA_GAP_FACILITY = "PHC-05"
DATA_GAP_DAYS = 5


def _fac(session: Session, code: str) -> Facility | None:
    return session.scalars(select(Facility).where(Facility.code == code)).first()


def data_gap_facility_id(session: Session) -> int | None:
    """Id of the facility the data-gap scenario silences (None if the network lacks it)."""
    f = _fac(session, DATA_GAP_FACILITY)
    return f.id if f else None


def list_scenarios(session: Session) -> list[dict[str, Any]]:
    """Every scenario with its name, description and whether it is active."""
    active = set(get_sim_state(session).active_scenarios or [])
    return [
        {"key": s.key, "name": s.name, "description": s.description, "active": s.key in active}
        for s in SCENARIOS.values()
    ]


def _pairs(session: Session, pairs: tuple[tuple[str, str], ...]) -> set[tuple[int, int]]:
    ids = {f.code: f.id for f in session.scalars(select(Facility))}
    out: set[tuple[int, int]] = set()
    for a, b in pairs:
        if a in ids and b in ids:
            out.add((ids[a], ids[b]))
            out.add((ids[b], ids[a]))
    return out


def refresh_routes(session: Session, active: set[str]) -> None:
    """Recompute route travel time, availability and cold-chain flag for the active scenarios."""
    params = load_params(session)
    flooded = "flood" in active
    network.refresh_route_state(
        session,
        params,
        flooded_closed=_pairs(session, FLOOD_CLOSED) if flooded else set(),
        flooded_slow=_pairs(session, FLOOD_SLOW) if flooded else set(),
        slow_factor=FLOOD_FACTOR,
    )


def outbreak_cluster(session: Session) -> list[Facility]:
    """The outbreak scenario's PHCs: the centre PHC and its 2 nearest PHCs."""
    phcs = list(session.scalars(select(Facility).where(Facility.type == "PHC").order_by(Facility.id)))
    centre = next((f for f in phcs if f.code == OUTBREAK_CENTRE), phcs[0] if phcs else None)
    if centre is None:
        return []
    return [centre, *network.nearest(phcs, centre, 2)]


def _apply(session: Session, key: str, on: bool) -> dict[str, Any]:
    state = get_sim_state(session)
    today = state.current_sim_date
    if key == "fever_outbreak":
        if on:
            cluster = outbreak_cluster(session)
            session.add(
                OutbreakEvent(
                    start_date=today,
                    end_date=today + timedelta(days=9),
                    facility_ids=[f.id for f in cluster],
                    therapeutic_group="fever",
                    multiplier=demand.OUTBREAK_MULTIPLIER,
                    source="SCENARIO",
                )
            )
            return {"facilities": [f.code for f in cluster]}
        rows = list(
            session.scalars(
                select(OutbreakEvent).where(OutbreakEvent.source == "SCENARIO", OutbreakEvent.end_date >= today)
            )
        )
        for ob in rows:
            if ob.start_date >= today:
                session.delete(ob)
            else:
                ob.end_date = today - timedelta(days=1)  # the outbreak ended yesterday
        return {"events_closed": len(rows)}
    if key == "supplier_delay":
        sup = session.scalars(select(Supplier).where(Supplier.name == DELAY_SUPPLIER)).first()
        n = 0
        if sup is not None:
            for lt in session.scalars(select(LeadTime).where(LeadTime.supplier_id == sup.id)):
                lt.delay_days = (
                    (lt.delay_days or 0.0) + DELAY_DAYS if on else max(0.0, (lt.delay_days or 0.0) - DELAY_DAYS)
                )
                n += 1
        # deliveries already on order from this supplier slip too (and come back when it recovers)
        shifted = 0
        if sup is not None:
            shift = timedelta(days=int(DELAY_DAYS))
            for sh in session.scalars(
                select(IncomingShipment).where(
                    IncomingShipment.status == "PENDING",
                    IncomingShipment.source == "PO",
                    IncomingShipment.supplier_id == sup.id,
                )
            ):
                sh.expected_date = sh.expected_date + shift if on else max(today, sh.expected_date - shift)
                shifted += 1
        return {"lead_times": n, "pending_deliveries_shifted": shifted}
    if key == "cold_chain_failure":
        f = _fac(session, COLD_CHAIN_FACILITY)
        if f is not None:
            spec = network.SPEC_BY_CODE.get(f.code)
            f.fridge_online = not on
            # revert to the designed storage (not blindly True)
            f.has_cold_chain = False if on else bool(spec.cold_chain if spec is not None else True)
        return {"facility": COLD_CHAIN_FACILITY}
    if key == "data_gap":
        f = _fac(session, DATA_GAP_FACILITY)
        if f is not None:
            f.last_data_update = today - timedelta(days=DATA_GAP_DAYS) if on else today
        return {"facility": DATA_GAP_FACILITY}
    return {}  # flood: handled by refresh_routes


def set_scenario(session: Session, key: str, active: bool, *, rerun: bool = True) -> EngineRun | None:
    """Apply / revert one scenario, persist sim_state.active_scenarios, rerun the pipeline."""
    if key not in SCENARIOS:
        raise KeyError(key)
    state = get_sim_state(session)
    current = list(state.active_scenarios or [])
    changed = (key in current) != active
    if changed:
        _apply(session, key, active)
        current = [k for k in current if k != key] + ([key] if active else [])
        state.active_scenarios = [k for k in SCENARIOS if k in current]  # stable order
        session.flush()
        refresh_routes(session, set(state.active_scenarios))
        session.commit()
    if not rerun:
        return None
    from app.engines.pipeline import run_pipeline

    if not changed and state.latest_run_id:
        run = session.get(EngineRun, state.latest_run_id)
        if run is not None:
            return run
    return run_pipeline(session, trigger="scenario")
