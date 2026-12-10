"""GET /forecasts/{facility_id}/{medicine_id}: history + forecast + risk + batches (docs/API.md)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import IdPath, run_sim_date, scoped_facility
from app.api.v1.risks import risk_row
from app.core.rbac import get_current_user
from app.db.models import (
    Batch,
    ConsumptionDaily,
    ExpiryRisk,
    Facility,
    Forecast,
    ForecastMetric,
    IncomingShipment,
    Medicine,
    StockoutRisk,
    User,
)
from app.db.session import get_db
from app.engines.common import get_sim_date
from app.engines.pipeline import latest_run_id
from app.engines.refs import facility_ref, medicine_ref

router = APIRouter(prefix="/forecasts", tags=["forecasts"])


def model_out(m: ForecastMetric | None) -> dict[str, Any] | None:
    """The model summary of a series (class, backtest scores), or None before the first run."""
    if m is None:
        return None
    return {
        "name": m.model,
        "demand_class": m.demand_class,
        "adi": m.adi,
        "cv2": m.cv2,
        "mase": m.mase,
        "wape": m.wape,
        "p90_coverage": m.p90_coverage,
        "beats_naive": m.beats_naive,
        "trend_pct": m.trend_pct,
        "seasonal_factor": m.seasonal_factor,
        "low_confidence": m.low_confidence,
    }


@router.get("/{facility_id}/{medicine_id}")
def get_forecast(
    facility_id: IdPath,
    medicine_id: IdPath,
    history_days: int = Query(120, ge=7, le=730),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """History, forecast quantiles, stockout risk and batches of one series (pharmacists: own facility, else 403)."""
    scoped_facility(user, facility_id)
    fac = db.get(Facility, facility_id)
    med = db.get(Medicine, medicine_id)
    if fac is None or med is None:
        raise HTTPException(404, "Facility or medicine not found")
    run_id = latest_run_id(db)
    sim_date = run_sim_date(db, run_id) if run_id else get_sim_date(db)

    cd = ConsumptionDaily
    hist_rows = db.scalars(
        select(cd)
        .where(
            cd.facility_id == facility_id,
            cd.medicine_id == medicine_id,
            cd.date >= sim_date - timedelta(days=history_days),
            cd.date < sim_date,
        )
        .order_by(cd.date)
    )
    history = [
        {
            "date": r.date.isoformat(),
            "qty_issued": r.qty_issued,
            "demand_recorded": int(r.qty_issued or 0) + int(r.unmet_qty or 0),
            "stockout": bool(r.stockout_flag),
        }
        for r in hist_rows
    ]

    forecast: list[dict[str, Any]] = []
    projected: list[dict[str, Any]] = []
    risk: dict[str, Any] | None = None
    metric: ForecastMetric | None = None
    expiry_by_batch: dict[int, ExpiryRisk] = {}
    if run_id is not None:
        forecast = [
            {"date": r.date.isoformat(), "p10": r.p10, "p50": r.p50, "p90": r.p90}
            for r in db.scalars(
                select(Forecast)
                .where(
                    Forecast.run_id == run_id, Forecast.facility_id == facility_id, Forecast.medicine_id == medicine_id
                )
                .order_by(Forecast.date)
            )
        ]
        rk = db.scalars(
            select(StockoutRisk).where(
                StockoutRisk.run_id == run_id,
                StockoutRisk.facility_id == facility_id,
                StockoutRisk.medicine_id == medicine_id,
            )
        ).first()
        if rk is not None:
            risk = risk_row(rk, fac, med, sim_date)
            projected = list(rk.projected_stock or [])
        metric = db.get(ForecastMetric, (run_id, facility_id, medicine_id))
        expiry_by_batch = {
            e.batch_id: e
            for e in db.scalars(
                select(ExpiryRisk).where(
                    ExpiryRisk.run_id == run_id,
                    ExpiryRisk.facility_id == facility_id,
                    ExpiryRisk.medicine_id == medicine_id,
                )
            )
        }

    incoming = [
        {"date": s.expected_date.isoformat(), "qty": s.qty, "source": s.source}
        for s in db.scalars(
            select(IncomingShipment)
            .where(
                IncomingShipment.facility_id == facility_id,
                IncomingShipment.medicine_id == medicine_id,
                IncomingShipment.status == "PENDING",
            )
            .order_by(IncomingShipment.expected_date)
        )
    ]

    batches = []
    for b in db.scalars(
        select(Batch)
        .where(Batch.facility_id == facility_id, Batch.medicine_id == medicine_id, Batch.qty_on_hand > 0)
        .order_by(Batch.expiry_date, Batch.id)
    ):
        e = expiry_by_batch.get(b.id)
        batches.append(
            {
                "id": b.id,
                "lot_no": b.lot_no,
                "expiry_date": b.expiry_date.isoformat(),
                "qty_on_hand": b.qty_on_hand,
                "days_to_expiry": (b.expiry_date - sim_date).days,
                "expected_consumed_before_expiry": e.expected_consumed_before_expiry if e else None,
                "units_at_risk": e.units_at_risk if e else None,
                "action": e.action if e else None,
            }
        )

    return {
        "facility": facility_ref(fac),
        "medicine": medicine_ref(med),
        "run_id": run_id,
        "sim_date": sim_date.isoformat(),
        "history": history,
        "forecast": forecast,
        "projected_stock": projected,
        "incoming": incoming,
        "risk": risk,
        "model": model_out(metric),
        "batches": batches,
    }
