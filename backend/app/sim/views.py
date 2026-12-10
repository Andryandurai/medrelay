"""Serializers for the simulation routers (facilities, inventory, availability, sim state)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Batch, ConsumptionDaily, ExpiryRisk, Facility, Medicine, SimState, StockoutRisk
from app.engines.common import get_sim_state, lead_time_days
from app.engines.params import load_params
from app.engines.refs import facility_ref, load_refs, medicine_ref

LEVELS = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
IDLE_DAYS = 30


def freshness(f: Facility, today: date, stale_after: int) -> tuple[int | None, str]:
    """Days since the facility's last data update and its status (STALE when never updated or too old)."""
    if f.last_data_update is None:
        return None, "STALE"
    days = (today - f.last_data_update).days
    return days, ("STALE" if days > stale_after else "OK")


def facility_summaries(session: Session, facility_ids: list[int] | None = None) -> list[dict[str, Any]]:
    """Per-facility summary rows: latest-run risk counts per level, value at risk (INR), freshness."""
    state = get_sim_state(session)
    params = load_params(session)
    run_id = state.latest_run_id
    counts: dict[int, dict[str, int]] = defaultdict(lambda: dict.fromkeys(LEVELS, 0))
    var: dict[int, float] = defaultdict(float)
    if run_id:
        for fid, lvl, n in session.execute(
            select(StockoutRisk.facility_id, StockoutRisk.level, func.count())
            .where(StockoutRisk.run_id == run_id)
            .group_by(StockoutRisk.facility_id, StockoutRisk.level)
        ):
            if lvl in LEVELS:
                counts[int(fid)][lvl] = int(n)
        for fid, v in session.execute(
            select(ExpiryRisk.facility_id, func.coalesce(func.sum(ExpiryRisk.value_at_risk_inr), 0.0))
            .where(ExpiryRisk.run_id == run_id)
            .group_by(ExpiryRisk.facility_id)
        ):
            var[int(fid)] = float(v or 0.0)
    q = select(Facility).order_by(Facility.id)
    if facility_ids is not None:
        q = q.where(Facility.id.in_(facility_ids))
    out = []
    for f in session.scalars(q):
        fd, fs = freshness(f, state.current_sim_date, params.stale_after_days)
        rc = dict(counts[f.id])
        worst = next((lvl for lvl in LEVELS if rc[lvl] > 0), None) if run_id else None
        d = facility_ref(f) or {}
        d.update(
            type=f.type,
            block=f.block,
            lat=f.lat,
            lon=f.lon,
            has_cold_chain=f.has_cold_chain,
            fridge_online=f.fridge_online,
            last_data_update=f.last_data_update.isoformat() if f.last_data_update else None,
            freshness_days=fd,
            freshness=fs,
            risk_counts=rc,
            worst_level=worst,
            value_at_risk_inr=round(var.get(f.id, 0.0), 2),
            storage_capacity=f.storage_capacity,
        )
        out.append(d)
    return out


def inventory_rows(
    session: Session, facility_id: int | None = None, medicine_id: int | None = None
) -> list[dict[str, Any]]:
    """Inventory rows per facility x medicine: on hand, expiry, cover, lead time, risk level, idle flag."""
    state = get_sim_state(session)
    today = state.current_sim_date
    params = load_params(session)
    facs, meds = load_refs(session)
    bq = select(Batch).where(Batch.qty_on_hand > 0)
    if facility_id is not None:
        bq = bq.where(Batch.facility_id == facility_id)
    if medicine_id is not None:
        bq = bq.where(Batch.medicine_id == medicine_id)
    batches: dict[tuple[int, int], list[Batch]] = defaultdict(list)
    for b in session.scalars(bq.order_by(Batch.expiry_date, Batch.id)):
        batches[(b.facility_id, b.medicine_id)].append(b)
    risks: dict[tuple[int, int], StockoutRisk] = {}
    if state.latest_run_id:
        rq = select(StockoutRisk).where(StockoutRisk.run_id == state.latest_run_id)
        if facility_id is not None:
            rq = rq.where(StockoutRisk.facility_id == facility_id)
        if medicine_id is not None:
            rq = rq.where(StockoutRisk.medicine_id == medicine_id)
        risks = {(r.facility_id, r.medicine_id): r for r in session.scalars(rq)}
    since = today - timedelta(days=IDLE_DAYS)
    cq = select(
        ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id, func.sum(ConsumptionDaily.qty_issued)
    ).where(ConsumptionDaily.date >= since)
    if facility_id is not None:
        cq = cq.where(ConsumptionDaily.facility_id == facility_id)
    if medicine_id is not None:
        cq = cq.where(ConsumptionDaily.medicine_id == medicine_id)
    issued = {
        (int(f), int(m)): int(s or 0)
        for f, m, s in session.execute(cq.group_by(ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id))
    }
    keys = sorted(set(batches) | set(risks), key=lambda k: (k[0], k[1]))
    out = []
    for fid, mid in keys:
        f, m = facs.get(fid), meds.get(mid)
        if f is None or m is None:
            continue
        bl = batches.get((fid, mid), [])
        on_hand = sum(b.qty_on_hand for b in bl)
        r = risks.get((fid, mid))
        lt = r.lead_time_days if r is not None else lead_time_days(session, f, mid, params)[0]
        out.append(
            {
                "facility": facility_ref(f),
                "medicine": medicine_ref(m),
                "on_hand": on_hand,
                "batches": [
                    {
                        "id": b.id,
                        "lot_no": b.lot_no,
                        "expiry_date": b.expiry_date.isoformat(),
                        "qty_on_hand": b.qty_on_hand,
                        "days_to_expiry": (b.expiry_date - today).days,
                    }
                    for b in bl
                ],
                "daily_p50": round(r.daily_p50, 3) if r is not None else None,
                "days_of_cover": round(r.days_of_cover, 1) if r is not None and r.days_of_cover is not None else None,
                "lead_time_days": round(float(lt), 1),
                "risk_level": r.level if r is not None else None,
                "idle": bool(f.type != "WAREHOUSE" and on_hand > 0 and issued.get((fid, mid), 0) == 0),
            }
        )
    return out


def sim_state_out(session: Session, state: SimState | None = None) -> dict[str, Any]:
    """The simulation state as the API returns it: date, seed, scenarios, latest run, demo and LLM flags."""
    from app.sim.scenarios import list_scenarios

    st = state or get_sim_state(session)
    cfg = get_settings()
    return {
        "current_sim_date": st.current_sim_date.isoformat(),
        "seed": st.seed,
        "scenario0_loaded": bool(st.scenario0_loaded),
        "active_scenarios": list(st.active_scenarios or []),
        "latest_run_id": st.latest_run_id,
        "demo_mode": cfg.demo_mode,
        "llm_enabled": cfg.llm_enabled,
        "scenarios": list_scenarios(session),
    }


def medicine_out(m: Medicine) -> dict[str, Any]:
    """A medicine as returned by the API."""
    d = medicine_ref(m) or {}
    d.update(
        generic_name=m.generic_name,
        strength=m.strength,
        dosage_form=m.dosage_form,
        nlem_section=m.nlem_section,
        level=m.level,
        abc_class=m.abc_class,
        unit_cost_inr=m.unit_cost_inr,
        pack_size=m.pack_size,
        min_remaining_shelf_days=m.min_remaining_shelf_days,
        therapeutic_group=m.therapeutic_group,
    )
    return d
