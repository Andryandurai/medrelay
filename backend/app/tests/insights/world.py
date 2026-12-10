"""Fixture rows for the insights tests (inserted directly; other engines are not needed)."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy.orm import Session

from app.db.demo_accounts import seed_demo_users
from app.db.models import (
    AuditLog,
    Batch,
    EngineRun,
    ExpiryRisk,
    Facility,
    ForecastMetric,
    Medicine,
    PurchaseSuggestion,
    Route,
    Signal,
    SimState,
    StockoutRisk,
    Surplus,
    TransferProposal,
)
from app.engines.params import EngineParams

SIM = date(2026, 6, 1)
RUN = "R20260601-test01"


def _risk(fid: int, mid: int, level: str, score: float, **kw: Any) -> StockoutRisk:
    base = dict(
        run_id=RUN,
        facility_id=fid,
        medicine_id=mid,
        on_hand=120,
        incoming_qty=0,
        daily_p50=12.5,
        days_of_cover=9.6,
        lead_time_days=7.0,
        p_stockout_7d=0.42,
        p_stockout_14d=0.71,
        p_stockout_30d=0.93,
        days_p10=6.0,
        days_p50=9.4,
        days_p90=13.2,
        level=level,
        sort_score=score,
        projected_stock=[],
    )
    base.update(kw)
    return StockoutRisk(**base)


def build_world(s: Session) -> dict[str, Any]:
    wh = Facility(
        code="WH",
        name="Kovilur District Warehouse",
        type="WAREHOUSE",
        lat=10.0,
        lon=78.0,
        has_cold_chain=True,
        last_data_update=SIM,
    )
    a = Facility(
        code="DHH",
        name="Kovilur District Hospital",
        type="DISTRICT_HOSPITAL",
        scenario_label="A",
        lat=10.1,
        lon=78.1,
        has_cold_chain=True,
        last_data_update=SIM,
    )
    b = Facility(
        code="CHC1", name="Pudhur CHC", type="CHC", scenario_label="B", lat=10.2, lon=78.2, last_data_update=SIM
    )
    c = Facility(
        code="PHC1",
        name="Malaipatti PHC",
        type="PHC",
        scenario_label="C",
        lat=10.3,
        lon=78.3,
        last_data_update=SIM - timedelta(days=5),
    )  # stale -> DATA_GAP alert
    s.add_all([wh, a, b, c])
    s.flush()
    x = Medicine(
        code="M-AMOX",
        generic_name="Amoxicillin",
        strength="500 mg",
        dosage_form="capsule",
        unit="capsule",
        nlem_section="Anti-infective",
        level="P,S,T",
        ved_class="V",
        abc_class="A",
        unit_cost_inr=2.5,
        pack_size=10,
        therapeutic_group="fever",
        scenario_label="X",
    )
    y = Medicine(
        code="M-ORS",
        generic_name="ORS",
        strength="20.5 g",
        dosage_form="powder",
        unit="sachet",
        nlem_section="GI",
        level="P",
        ved_class="E",
        abc_class="B",
        unit_cost_inr=6.0,
        pack_size=20,
        therapeutic_group="diarrhoea",
    )
    s.add_all([x, y])
    s.flush()
    seed_demo_users(s)
    s.add(SimState(id=1, current_sim_date=SIM, seed=42, active_scenarios=[], scenario0_loaded=True, latest_run_id=RUN))
    s.add(
        EngineRun(
            id=RUN,
            sim_date=SIM,
            trigger="seed",
            status="OK",
            engine_version="1.0.0",
            duration_ms=1234,
            steps=[
                {
                    "name": "risk",
                    "status": "ok",
                    "ms": 10,
                    "summary": {"levels": {"CRITICAL": 2, "HIGH": 1}},
                    "error": None,
                }
            ],
        )
    )
    s.add_all(
        [
            Route(
                from_facility_id=b.id,
                to_facility_id=a.id,
                distance_km=18.4,
                base_travel_minutes=37,
                travel_minutes=37,
                cold_chain_ok=True,
                cost_per_trip_inr=450.0,
            ),
            Route(
                from_facility_id=wh.id,
                to_facility_id=c.id,
                distance_km=31.0,
                base_travel_minutes=62,
                travel_minutes=62,
                cold_chain_ok=True,
                cost_per_trip_inr=700.0,
            ),
        ]
    )
    batch = Batch(
        medicine_id=x.id,
        facility_id=b.id,
        lot_no="LOT-B17",
        expiry_date=SIM + timedelta(days=21),
        qty_on_hand=900,
        received_on=SIM - timedelta(days=200),
    )
    s.add(batch)
    s.flush()
    risks = [
        _risk(
            a.id,
            x.id,
            "CRITICAL",
            95.0,
            on_hand=40,
            days_of_cover=3.2,
            p_stockout_7d=0.88,
            days_p50=3.5,
            days_p10=2.1,
            days_p90=5.0,
            incoming_qty=100,
        ),
        _risk(c.id, y.id, "CRITICAL", 80.0, days_p50=None, days_p10=None, days_p90=None),  # None days_p50
        _risk(b.id, y.id, "HIGH", 50.0),
        _risk(
            wh.id,
            x.id,
            "LOW",
            1.0,
            on_hand=5000,
            days_of_cover=None,
            p_stockout_7d=0.0,
            p_stockout_14d=0.0,
            p_stockout_30d=0.0,
            days_p10=None,
            days_p50=None,
            days_p90=None,
        ),
    ]
    s.add_all(risks)
    s.add(
        ForecastMetric(
            run_id=RUN,
            facility_id=a.id,
            medicine_id=x.id,
            demand_class="SMOOTH",
            adi=1.0,
            cv2=0.2,
            model="ETS",
            mean_daily=12.5,
            sd_daily=3.0,
            trend_pct=38.4,
            seasonal_factor=1.25,
        )
    )
    s.add(
        Surplus(
            run_id=RUN, facility_id=b.id, medicine_id=x.id, batch_id=batch.id, shareable_units=600, reason="NEAR_EXPIRY"
        )
    )
    s.add(
        Signal(
            run_id=RUN,
            kind="OUTBREAK",
            therapeutic_group="fever",
            date=SIM - timedelta(days=1),
            score=4.2,
            details={"facility_ids": [a.id, b.id], "n_facilities": 2},
        )
    )
    exp = [
        ExpiryRisk(
            run_id=RUN,
            batch_id=batch.id,
            facility_id=b.id,
            medicine_id=x.id,
            expiry_date=batch.expiry_date,
            days_to_expiry=21,
            qty_on_hand=900,
            expected_consumed_before_expiry=310.4,
            units_at_risk=590,
            value_at_risk_inr=1475.0,
            action="TRANSFER",
        ),
        ExpiryRisk(
            run_id=RUN,
            batch_id=batch.id,
            facility_id=c.id,
            medicine_id=y.id,
            expiry_date=SIM + timedelta(days=60),
            days_to_expiry=60,
            qty_on_hand=100,
            expected_consumed_before_expiry=20.0,
            units_at_risk=80,
            value_at_risk_inr=480.0,
            action="USE_FIRST",
        ),
    ]
    s.add_all(exp)
    checks = [
        {"key": "donor_safety", "label": "Donor stays above safety stock", "passed": True, "detail": "ok"},
        {"key": "shelf_life", "label": "Enough shelf life", "passed": True, "detail": "21 days left"},
    ]
    p1 = TransferProposal(
        run_id=RUN,
        medicine_id=x.id,
        batch_id=batch.id,
        from_facility_id=b.id,
        to_facility_id=a.id,
        qty=300,
        status="PROPOSED",
        score=9.0,
        value_inr=750.0,
        waste_avoided_inr=520.0,
        shortfall_covered_units=260,
        distance_km=18.4,
        travel_minutes=37,
        constraint_checks=checks,
        solver="CP-SAT",
        source="ENGINE",
        created_sim_date=SIM,
    )
    p2 = TransferProposal(
        run_id=RUN,
        medicine_id=y.id,
        from_facility_id=wh.id,
        to_facility_id=c.id,
        qty=200,
        status="PROPOSED",
        value_inr=1200.0,
        distance_km=31.0,
        travel_minutes=62,
        constraint_checks=[],
        solver="GREEDY",
        source="ENGINE",
        created_sim_date=SIM,
    )
    p3 = TransferProposal(
        run_id=RUN,
        medicine_id=y.id,
        from_facility_id=wh.id,
        to_facility_id=b.id,
        qty=50,
        status="IN_TRANSIT",
        value_inr=300.0,
        created_sim_date=SIM - timedelta(days=1),
    )
    s.add_all([p1, p2, p3])
    s.add_all(
        [
            PurchaseSuggestion(
                run_id=RUN,
                facility_id=c.id,
                medicine_id=y.id,
                qty=400,
                packs=20,
                reorder_point=180.4,
                max_level=520.0,
                safety_stock=60.2,
                projected_position=95.0,
                mean_daily=8.1,
                lead_time_days=14.0,
                value_inr=2400.0,
                priority=1,
                risk_level="CRITICAL",
                budget_ok=True,
            ),
            PurchaseSuggestion(
                run_id=RUN,
                facility_id=b.id,
                medicine_id=y.id,
                qty=100,
                packs=5,
                reorder_point=90.0,
                max_level=200.0,
                safety_stock=30.0,
                projected_position=80.0,
                mean_daily=4.0,
                lead_time_days=14.0,
                value_inr=600.0,
                priority=2,
                budget_ok=False,
            ),
        ]
    )
    s.add(
        AuditLog(
            sim_date=SIM, user_id=1, action="PROPOSAL_APPROVE", entity="transfer_proposal", entity_id="9", reason=None
        )
    )
    s.add(AuditLog(sim_date=SIM, user_id=None, action="ENGINE_RECOMPUTE", entity="engine_run", entity_id=RUN))
    s.commit()
    return {
        "fac": {"WH": wh.id, "A": a.id, "B": b.id, "C": c.id},
        "med": {"X": x.id, "Y": y.id},
        "risks": [r.id for r in risks],
        "proposals": [p1.id, p2.id],
        "in_transit": p3.id,
        "expiry": [e.id for e in exp],
        "batch": batch.id,
    }


def ctx_for(s: Session) -> SimpleNamespace:
    """Minimal PipelineContext stand-in for run_step tests."""
    return SimpleNamespace(session=s, run_id=RUN, sim_date=SIM, params=EngineParams(), trigger="test", cache={})
