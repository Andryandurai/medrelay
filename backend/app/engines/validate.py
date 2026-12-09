"""Pipeline step "validate": data freshness per facility + simple data-quality flags (plan 4.1).

Outputs (no table of its own):
  ctx.cache["stale_facilities"]  set of facility ids whose data is older than params.stale_after_days
  ctx.cache["freshness_days"]    {facility_id: days since last data update (None = never)}
  ctx.cache["data_quality"]      dict of counters (also returned as the step summary)
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import Batch, ConsumptionDaily, Facility, StockLedger
from app.engines.params import EngineParams


def freshness(session: Session, sim_date: date, params: EngineParams) -> tuple[dict[int, int | None], set[int]]:
    """(days since last data per facility, stale facility ids).

    The last data day is Facility.last_data_update, or the latest consumption row when it is unset.
    A facility with no data at all counts as stale.
    """
    last_rows = dict(
        session.execute(
            select(ConsumptionDaily.facility_id, func.max(ConsumptionDaily.date))
            .where(ConsumptionDaily.date <= sim_date)
            .group_by(ConsumptionDaily.facility_id)
        ).all()
    )
    days: dict[int, int | None] = {}
    stale: set[int] = set()
    for f in session.scalars(select(Facility)):
        last = f.last_data_update or last_rows.get(f.id)
        if last is None:
            days[f.id] = None
            stale.add(f.id)
            continue
        d = (sim_date - last).days
        days[f.id] = d
        if d > params.stale_after_days:
            stale.add(f.id)
    return days, stale


def quality_flags(session: Session, sim_date: date) -> dict[str, int]:
    def count(stmt: Any) -> int:
        return int(session.scalar(stmt) or 0)

    cd = ConsumptionDaily
    return {
        "negative_stock_batches": count(select(func.count()).select_from(Batch).where(Batch.qty_on_hand < 0)),
        "expired_batches_with_stock": count(
            select(func.count()).select_from(Batch).where(Batch.qty_on_hand > 0, Batch.expiry_date <= sim_date)
        ),
        "future_dated_batches": count(select(func.count()).select_from(Batch).where(Batch.received_on > sim_date)),
        "future_dated_consumption_rows": count(select(func.count()).select_from(cd).where(cd.date > sim_date)),
        "negative_consumption_rows": count(
            select(func.count()).select_from(cd).where(or_(cd.qty_issued < 0, cd.unmet_qty < 0))
        ),
        "future_dated_ledger_rows": count(
            select(func.count()).select_from(StockLedger).where(StockLedger.sim_date > sim_date)
        ),
    }


def run_step(ctx: Any) -> dict[str, Any]:
    days, stale = freshness(ctx.session, ctx.sim_date, ctx.params)
    flags = quality_flags(ctx.session, ctx.sim_date)
    ctx.cache["stale_facilities"] = stale
    ctx.cache["freshness_days"] = days
    ctx.cache["data_quality"] = flags
    return {
        "facilities": len(days),
        "stale_facilities": len(stale),
        "stale_facility_ids": sorted(stale),
        "stale_after_days": ctx.params.stale_after_days,
        **flags,
        "issues": sum(v for k, v in flags.items() if k != "expired_batches_with_stock"),
    }
