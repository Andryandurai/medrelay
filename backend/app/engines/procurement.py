"""Procurement planning -- pipeline step "procure" (runs AFTER redistribution).

Max-min policy with safety stock, per facility x medicine (the warehouse uses supplier lead times):

    SS  = z * sigma_d * sqrt(L)
    Min = mean_daily * L + SS                      (reorder point)
    Max = mean_daily * (L + review_period) + SS
    projected position at today + L = on_hand + incoming within L (POs, replenishment, approved /
        in-transit transfers in) - approved transfers out + this run's PROPOSED engine transfers in
        - mean demand over L
    suggest when position < Min; qty = Max - position, rounded up to whole packs.

Because this run's proposed transfers count as cover (transfer_covered_qty), only the need that
redistribution cannot meet is purchased. Priority: VED (V, E, D), then ABC (A first), then risk level.
Budget mode fills suggestions in priority order until the budget runs out (budget_ok flag).
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, DomainError, ForbiddenError, NotFoundError
from app.db.models import (
    Batch,
    Facility,
    ForecastMetric,
    IncomingShipment,
    Medicine,
    PurchaseOrder,
    PurchaseSuggestion,
    StockoutRisk,
    TransferProposal,
    User,
)
from app.engines.common import get_sim_date, lead_time_days
from app.engines.params import LEVEL_ORDER, EngineParams, load_params

if TYPE_CHECKING:
    from app.engines.pipeline import PipelineContext

VED_RANK = {"V": 0, "E": 1, "D": 2}
ABC_RANK = {"A": 0, "B": 1, "C": 2}


class ProcurementError(DomainError):
    """A procurement action that conflicts with the current state; `status_code` is the HTTP status."""

    status_code = 409


class ProcurementNotFound(ProcurementError, NotFoundError):
    """A purchase suggestion that does not exist (HTTP 404)."""

    status_code = 404


class ProcurementForbidden(ProcurementError, ForbiddenError):
    """The user lacks the procurement permission (HTTP 403)."""

    status_code = 403


class ProcurementBadRequest(ProcurementError, BadRequestError):
    """An invalid procurement request, for example an empty selection (HTTP 422)."""

    status_code = 422


# ---------------------------------------------------------------- pure policy maths


@dataclass(frozen=True)
class Policy:
    """Max-min policy for one series, in units: safety stock, reorder point, max level, position, order qty."""

    safety_stock: float
    reorder_point: float
    max_level: float
    projected_position: float
    qty: int
    packs: int


def policy(
    *,
    mean_daily: float,
    sd_daily: float,
    lead_days: float,
    review_days: float,
    z: float,
    on_hand: float,
    incoming: float,
    committed_out: float,
    transfer_in: float,
    pack_size: int,
) -> Policy:
    """Max-min quantities for one series. Pure. qty = 0 when no order is needed."""
    mean_daily = max(0.0, float(mean_daily))
    lead_days = max(0.0, float(lead_days))
    ss = float(z) * max(0.0, float(sd_daily)) * math.sqrt(lead_days)
    rop = mean_daily * lead_days + ss
    mx = mean_daily * (lead_days + max(0.0, float(review_days))) + ss
    position = float(on_hand) + float(incoming) - float(committed_out) + float(transfer_in) - mean_daily * lead_days
    qty = packs = 0
    pack = max(1, int(pack_size))
    if position < rop - 1e-9 and mx - position > 1e-9:
        packs = math.ceil((mx - position) / pack - 1e-9)
        qty = packs * pack
    return Policy(round(ss, 2), round(rop, 2), round(mx, 2), round(position, 2), int(qty), int(packs))


def priority_key(ved: str | None, abc: str | None, level: str | None, value: float) -> tuple[int, int, int, float]:
    """Sort key of a suggestion: VED class, ABC class, risk level, then the larger value first."""
    return (VED_RANK.get(ved or "", 3), ABC_RANK.get(abc or "", 3), LEVEL_ORDER.get(level or "", 4), -float(value))


def fill_budget(values_in_priority_order: list[float], budget: float) -> list[bool]:
    """Fund items strictly in priority order until the next item no longer fits."""
    out: list[bool] = []
    left = float(budget)
    stopped = False
    for v in values_in_priority_order:
        ok = not stopped and v <= left + 1e-6
        if ok:
            left -= v
        else:
            stopped = True
        out.append(ok)
    return out


# ---------------------------------------------------------------- pipeline step


def _on_hand_map(session: Session, sim_date: date) -> dict[tuple[int, int], int]:
    q = (
        select(Batch.facility_id, Batch.medicine_id, func.sum(Batch.qty_on_hand))
        .where(Batch.qty_on_hand > 0, Batch.expiry_date > sim_date)
        .group_by(Batch.facility_id, Batch.medicine_id)
    )
    return {(f, m): int(q_ or 0) for f, m, q_ in session.execute(q)}


def run_step(ctx: PipelineContext) -> dict[str, Any]:
    """Pipeline step "procure": purchase suggestions for what redistribution cannot cover.

    Replaces earlier runs' un-ordered suggestions, then applies the max-min policy per facility x medicine
    (safety stock, reorder point, max level; the warehouse uses supplier lead times) to this run's forecast
    metrics and risks, counting PENDING shipments and APPROVED or PROPOSED transfers as incoming stock.
    Writes purchase_suggestions (status SUGGESTED) for human review. Returns the required and the
    budget-funded totals in INR.
    """
    session: Session = ctx.session
    params: EngineParams = ctx.params
    sim_date: date = ctx.sim_date
    run_id: str = ctx.run_id

    # keep the table small: earlier runs' un-ordered suggestions are replaced by this run's
    session.execute(
        delete(PurchaseSuggestion).where(PurchaseSuggestion.run_id != run_id, PurchaseSuggestion.status == "SUGGESTED")
    )
    session.execute(delete(PurchaseSuggestion).where(PurchaseSuggestion.run_id == run_id))

    facs = {f.id: f for f in session.scalars(select(Facility))}
    meds = {m.id: m for m in session.scalars(select(Medicine))}
    metrics = {
        (m.facility_id, m.medicine_id): m
        for m in session.scalars(select(ForecastMetric).where(ForecastMetric.run_id == run_id))
    }
    risks = {
        (r.facility_id, r.medicine_id): r
        for r in session.scalars(select(StockoutRisk).where(StockoutRisk.run_id == run_id))
    }
    on_hand = _on_hand_map(session, sim_date)
    pending = list(session.scalars(select(IncomingShipment).where(IncomingShipment.status == "PENDING")))
    committed_out: dict[tuple[int, int], int] = defaultdict(int)
    for p in session.scalars(select(TransferProposal).where(TransferProposal.status == "APPROVED")):
        committed_out[(p.from_facility_id, p.medicine_id)] += int(p.qty)
    proposed_in: dict[tuple[int, int], int] = defaultdict(int)
    for p in session.scalars(
        select(TransferProposal).where(
            TransferProposal.status == "PROPOSED",
            TransferProposal.source == "ENGINE",
            TransferProposal.run_id == run_id,
        )
    ):
        proposed_in[(p.to_facility_id, p.medicine_id)] += int(p.qty)

    rows: list[tuple[tuple[Any, ...], PurchaseSuggestion]] = []
    covered_total = 0
    for key in sorted(set(metrics) | set(risks)):
        fid, mid = key
        fac, med = facs.get(fid), meds.get(mid)
        if fac is None or med is None:
            continue
        fm, rk = metrics.get(key), risks.get(key)
        if fm is not None:
            mean_d, sd_d = float(fm.mean_daily), float(fm.sd_daily)
        else:
            if rk is None:  # keys come from the union of metrics and risks, so one of them exists
                raise ValueError(f"no forecast metric or risk row for series {key}")
            mean_d = float(rk.daily_p50)
            sd_d = math.sqrt(max(0.0, mean_d))
        if mean_d <= 0:
            continue
        lead = float(lead_time_days(session, fac, mid, params)[0])
        until = sim_date + timedelta(days=math.ceil(lead))
        incoming = sum(
            int(s.qty) for s in pending if s.facility_id == fid and s.medicine_id == mid and s.expected_date <= until
        )
        pol = policy(
            mean_daily=mean_d,
            sd_daily=sd_d,
            lead_days=lead,
            review_days=params.review_period_days,
            z=params.z,
            on_hand=on_hand.get(key, 0),
            incoming=incoming,
            committed_out=committed_out.get(key, 0),
            transfer_in=proposed_in.get(key, 0),
            pack_size=med.pack_size,
        )
        covered_total += proposed_in.get(key, 0)
        if pol.qty <= 0:
            continue
        value = round(pol.qty * float(med.unit_cost_inr), 2)
        level = rk.level if rk is not None else None
        s = PurchaseSuggestion(
            run_id=run_id,
            facility_id=fid,
            medicine_id=mid,
            qty=pol.qty,
            packs=pol.packs,
            reorder_point=pol.reorder_point,
            max_level=pol.max_level,
            safety_stock=pol.safety_stock,
            projected_position=pol.projected_position,
            mean_daily=round(mean_d, 3),
            lead_time_days=round(lead, 2),
            value_inr=value,
            priority=0,
            risk_level=level,
            transfer_covered_qty=int(proposed_in.get(key, 0)),
            budget_ok=True,
            status="SUGGESTED",
        )
        rows.append((priority_key(med.ved_class, med.abc_class, level, value), s))

    rows.sort(key=lambda t: t[0])
    funded = fill_budget([s.value_inr for _, s in rows], params.default_budget_inr)
    for i, ((_, s), ok) in enumerate(zip(rows, funded, strict=True)):
        s.priority = i + 1
        s.budget_ok = ok
        session.add(s)
    session.flush()
    total = sum(s.value_inr for _, s in rows)
    return {
        "suggestions": len(rows),
        "total_required_inr": round(total, 2),
        "funded_inr": round(sum(s.value_inr for (_, s), ok in zip(rows, funded, strict=True) if ok), 2),
        "budget_inr": params.default_budget_inr,
        "transfer_covered_units": int(covered_total),
    }


# ---------------------------------------------------------------- services (used by the router)


def latest_suggestions(
    session: Session, run_id: str | None = None, facility_id: int | None = None
) -> list[PurchaseSuggestion]:
    """Purchase suggestions of a run (default: the latest), optionally of one facility, in priority order."""
    from app.engines.pipeline import latest_run_id

    run_id = run_id or latest_run_id(session)
    if run_id is None:
        return []
    q = select(PurchaseSuggestion).where(PurchaseSuggestion.run_id == run_id)
    if facility_id is not None:
        q = q.where(PurchaseSuggestion.facility_id == facility_id)
    return list(session.scalars(q.order_by(PurchaseSuggestion.priority, PurchaseSuggestion.id)))


def suggestions_with_budget(
    session: Session, budget_inr: float | None = None, *, facility_id: int | None = None, run_id: str | None = None
) -> dict[str, Any]:
    """Re-fill the budget in priority order (does not save). Items already in a PO are funded."""
    params = load_params(session)
    budget = float(params.default_budget_inr if budget_inr is None else budget_inr)
    items = latest_suggestions(session, run_id, facility_id)
    open_items = [s for s in items if s.status == "SUGGESTED"]
    funded = dict(zip([s.id for s in open_items], fill_budget([s.value_inr for s in open_items], budget), strict=True))
    total = sum(s.value_inr for s in open_items)
    funded_inr = sum(s.value_inr for s in open_items if funded.get(s.id))
    return {
        "budget_inr": round(budget, 2),
        "total_required_inr": round(total, 2),
        "funded_inr": round(funded_inr, 2),
        "unfunded_inr": round(total - funded_inr, 2),
        "items": [(s, True if s.status != "SUGGESTED" else bool(funded.get(s.id))) for s in items],
    }


def next_po_number(session: Session, sim_date: date) -> str:
    """The next free purchase-order number of the day: PO-YYYYMMDD-NNN."""
    prefix = f"PO-{sim_date:%Y%m%d}-"
    n = (
        session.scalar(
            select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.po_number.like(prefix + "%"))
        )
        or 0
    )
    while True:
        n += 1
        cand = f"{prefix}{n:03d}"
        if session.scalar(select(PurchaseOrder.id).where(PurchaseOrder.po_number == cand)) is None:
            return cand


def create_po(
    session: Session, user: User | None, suggestion_ids: list[int], budget_inr: float | None = None
) -> PurchaseOrder:
    """DRAFT purchase order from suggestions + incoming shipments (source PO) + audit. Caller commits."""
    from app.core.rbac import has_permission
    from app.services.audit import write_audit

    if user is not None and not has_permission(user, "procurement:manage"):
        raise ProcurementForbidden("Missing permission: procurement:manage")
    ids = sorted({int(i) for i in suggestion_ids or []})
    if not ids:
        raise ProcurementBadRequest("Select at least one suggestion")
    sugg = list(session.scalars(select(PurchaseSuggestion).where(PurchaseSuggestion.id.in_(ids))))
    found = {s.id for s in sugg}
    missing = [i for i in ids if i not in found]
    if missing:
        raise ProcurementNotFound(f"Suggestion(s) not found: {missing}")
    taken = [s.id for s in sugg if s.status != "SUGGESTED"]
    if taken:
        raise ProcurementError(f"Suggestion(s) already in a purchase order: {taken}")
    sugg.sort(key=lambda s: (s.priority, s.id))
    total = round(sum(float(s.value_inr) for s in sugg), 2)
    if budget_inr is not None and total > float(budget_inr) + 1e-6:
        raise ProcurementError(f"Order total INR {total:,.2f} exceeds the budget INR {float(budget_inr):,.2f}")
    sim_date = get_sim_date(session)
    params = load_params(session)
    facs = {f.id: f for f in session.scalars(select(Facility))}
    lines = [
        {
            "facility_id": s.facility_id,
            "medicine_id": s.medicine_id,
            "qty": int(s.qty),
            "packs": int(s.packs),
            "value_inr": float(s.value_inr),
            "suggestion_id": s.id,
        }
        for s in sugg
    ]
    po = PurchaseOrder(
        po_number=next_po_number(session, sim_date),
        status="DRAFT",
        created_by=user.id if user is not None else None,
        created_sim_date=sim_date,
        budget_inr=None if budget_inr is None else float(budget_inr),
        total_inr=total,
        lines=lines,
    )
    session.add(po)
    session.flush()
    for s in sugg:
        s.status = "IN_PO"
        fac = facs.get(s.facility_id)
        lead = float(lead_time_days(session, fac, s.medicine_id, params)[0]) if fac is not None else s.lead_time_days
        session.add(
            IncomingShipment(
                facility_id=s.facility_id,
                medicine_id=s.medicine_id,
                qty=int(s.qty),
                expected_date=sim_date + timedelta(days=math.ceil(lead)),
                source="PO",
                ref_id=po.id,
                status="PENDING",
            )
        )
    write_audit(
        session,
        user_id=user.id if user is not None else None,
        action="po.create",
        entity="purchase_order",
        entity_id=po.id,
        before=None,
        after={
            "po_number": po.po_number,
            "status": po.status,
            "total_inr": total,
            "lines": len(lines),
            "suggestion_ids": ids,
            "budget_inr": po.budget_inr,
        },
    )
    session.flush()
    return po
