"""Provenance: GET /trace/{subject_type}/{subject_id} — which run, inputs, parameters and steps produced a number.

subject_type: risk | proposal | expiry | suggestion (ids from their lists) | forecast (subject_id "facility_id:medicine_id").
Scope: like the subject itself (pharmacists: own facility only, otherwise 404). For a proposal a pharmacist
sees only their own side's inputs: the other facility's batches, history, forecast and stock are redacted,
as /inventory and /models refuse them.

Parameters: runs do not snapshot EngineParams, so the params in force at the run are reconstructed from the
audit log: if a SETTINGS_UPDATE was written after the run started, the `before` image of the first such
update IS the parameter set the run used; otherwise the current settings are the ones it used.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.formatting import iso
from app.core.rbac import facility_scope, get_current_user
from app.db.models import (
    AuditLog,
    Batch,
    ConsumptionDaily,
    EngineRun,
    ExpiryRisk,
    Explanation,
    Facility,
    ForecastEval,
    ForecastMetric,
    IncomingShipment,
    Medicine,
    ProposalAlternative,
    PurchaseSuggestion,
    StockoutRisk,
    TransferProposal,
    User,
)
from app.db.session import get_db
from app.engines.common import get_sim_state, on_hand
from app.engines.forecast import ADI_CUT, CV2_CUT, FIT_DAYS, STATS_DAYS
from app.engines.params import load_params, params_dict
from app.engines.refs import facility_ref, medicine_ref

router = APIRouter(prefix="/trace", tags=["trust"])

SUBJECT_TYPES = ("risk", "proposal", "expiry", "suggestion", "forecast")
RISK_HORIZONS = (7, 14, 30)

# step -> (what it produced, output table)
STEP_OUTPUTS = {
    "validate": ("data freshness and data-quality flags", None),
    "forecast": ("60-day P10/P50/P90 demand + rolling-origin backtest", "forecasts, forecast_metrics"),
    "risk": ("Monte-Carlo stock-out probabilities and days to stock-out", "stockout_risk"),
    "expiry": ("FEFO consumption projection per batch", "expiry_risk"),
    "surplus": ("shareable units per donor", "surplus"),
    "spikes": ("demand-spike and outbreak signals", "signals"),
    "optimise": ("CP-SAT transfer proposals (greedy fallback)", "transfer_proposals"),
    "procure": ("max-min purchase suggestions after transfers", "purchase_suggestions"),
    "explain": ("facts JSON -> template text", "explanations"),
    "notify": ("alerts", "alerts"),
}
LINEAGE = {
    "forecast": ["validate", "forecast"],
    "risk": ["validate", "forecast", "risk"],
    "expiry": ["validate", "forecast", "expiry"],
    "proposal": ["validate", "forecast", "risk", "expiry", "surplus", "optimise", "explain"],
    "suggestion": ["validate", "forecast", "risk", "surplus", "optimise", "procure"],
}
PARAM_KEYS = {
    "forecast": ["forecast_horizon_days", "backtest_folds", "backtest_horizon_days", "stale_after_days"],
    "risk": [
        "forecast_horizon_days",
        "mc_paths",
        "facility_lead_time_days",
        "facility_lead_time_sd_days",
        "stale_after_days",
    ],
    "expiry": ["forecast_horizon_days", "min_remaining_shelf_days"],
    "proposal": [
        "redistribution_horizon_days",
        "max_transfer_km",
        "min_remaining_shelf_days",
        "max_cold_chain_hours",
        "min_transfer_packs",
        "opt_alpha",
        "opt_beta",
        "opt_gamma",
        "opt_delta",
        "opt_time_limit_s",
        "z",
        "review_period_days",
        "facility_lead_time_days",
        "officer_approval_threshold_inr",
    ],
    "suggestion": [
        "service_level",
        "z",
        "review_period_days",
        "facility_lead_time_days",
        "facility_lead_time_sd_days",
        "default_budget_inr",
    ],
}
EXPLANATION_SUBJECTS = {"risk", "proposal", "expiry", "suggestion"}


def _load(db: Session, subject_type: str, subject_id: str) -> tuple[Any, list[int], list[tuple[int, int]], str | None]:
    """-> (row, facility ids, series [(facility_id, medicine_id)], run_id)."""
    if subject_type == "forecast":
        try:
            fid, mid = (int(x) for x in subject_id.split(":"))
        except ValueError as exc:
            raise HTTPException(404, f"Unknown forecast {subject_id} (expected facility_id:medicine_id)") from exc
        run_id = get_sim_state(db).latest_run_id
        row = db.get(ForecastMetric, (run_id, fid, mid)) if run_id and 0 < fid < 2**63 and 0 < mid < 2**63 else None
        if row is None:
            raise HTTPException(404, f"Unknown forecast {subject_id}")
        return row, [fid], [(fid, mid)], run_id
    model = {
        "risk": StockoutRisk,
        "proposal": TransferProposal,
        "expiry": ExpiryRisk,
        "suggestion": PurchaseSuggestion,
    }[subject_type]
    try:
        pk = int(subject_id)
    except ValueError:
        pk = 0
    rec: Any = db.get(model, pk) if 0 < pk < 2**63 else None
    if rec is None:
        raise HTTPException(404, f"Unknown {subject_type} {subject_id}")
    if subject_type == "proposal":
        series = [(rec.to_facility_id, rec.medicine_id), (rec.from_facility_id, rec.medicine_id)]
        return rec, [rec.from_facility_id, rec.to_facility_id], series, rec.run_id
    return rec, [rec.facility_id], [(rec.facility_id, rec.medicine_id)], rec.run_id


def params_at_run(db: Session, run: EngineRun | None) -> tuple[dict[str, Any], str, list[str]]:
    """(params, source, keys changed since the run)."""
    current = params_dict(load_params(db))
    if run is None or run.started_at is None:
        return current, "current settings (no run)", []
    later = db.scalars(
        select(AuditLog)
        .where(AuditLog.action == "SETTINGS_UPDATE", AuditLog.ts > run.started_at)
        .order_by(AuditLog.ts, AuditLog.id)
        .limit(1)
    ).first()
    if later is None or not isinstance(later.before, dict):
        return current, "current settings (unchanged since the run)", []
    snap = {k: later.before.get(k, v) for k, v in current.items()}
    changed = sorted(k for k in current if snap.get(k) != current.get(k))
    return snap, f"reconstructed from audit row {later.id} (settings changed after the run)", changed


def _metric(db: Session, run_id: str | None, fid: int, mid: int) -> dict[str, Any] | None:
    m = db.get(ForecastMetric, (run_id, fid, mid)) if run_id else None
    if m is None:
        return None
    out = {
        "model": m.model,
        "demand_class": m.demand_class,
        "adi": m.adi,
        "cv2": m.cv2,
        "classification_rule": f"ADI >= {ADI_CUT} -> INTERMITTENT/LUMPY; CV^2 >= {CV2_CUT} -> ERRATIC/LUMPY "
        "(Syntetos-Boylan-Croston)",
        "mean_daily": m.mean_daily,
        "sd_daily": m.sd_daily,
        "trend_pct": m.trend_pct,
        "seasonal_factor": m.seasonal_factor,
        "low_confidence": m.low_confidence,
        "backtest": {
            "mase": m.mase,
            "wape": m.wape,
            "p90_coverage": m.p90_coverage,
            "naive_mase": m.naive_mase,
            "beats_naive": m.beats_naive,
        },
    }
    ev = db.get(ForecastEval, (run_id, fid, mid))
    if ev is not None:
        out["evaluation"] = {
            "selected_model": ev.selected_model,
            "pinball": {"p10": ev.pinball_p10, "p50": ev.pinball_p50, "p90": ev.pinball_p90},
            "crps": ev.crps,
            "coverage": {"p10": ev.coverage_p10, "p50": ev.coverage_p50, "p90": ev.coverage_p90},
            "fva_pct": ev.fva_pct,
            "candidates": ev.candidates,
        }
    return out


def _history(db: Session, fid: int, mid: int, end: date) -> dict[str, Any]:
    start = end - timedelta(days=FIT_DAYS)
    rows = db.execute(
        select(
            ConsumptionDaily.date,
            ConsumptionDaily.qty_issued,
            ConsumptionDaily.unmet_qty,
            ConsumptionDaily.stockout_flag,
        )
        .where(
            ConsumptionDaily.facility_id == fid,
            ConsumptionDaily.medicine_id == mid,
            ConsumptionDaily.date >= start,
            ConsumptionDaily.date < end,
        )
        .order_by(ConsumptionDaily.date)
    ).all()
    issued = [int(r[1]) for r in rows]
    return {
        "window": {
            "from": start.isoformat(),
            "to": (end - timedelta(days=1)).isoformat(),
            "days": FIT_DAYS,
            "stats_window_days": STATS_DAYS,
        },
        "observed_days": len(rows),
        "missing_days": FIT_DAYS - len(rows),
        "zero_days": sum(1 for q in issued if q == 0),
        "total_issued": sum(issued),
        "total_unmet": sum(int(r[2] or 0) for r in rows),
        "stockout_days": sum(1 for r in rows if r[3]),
        "first_date": rows[0][0].isoformat() if rows else None,
        "last_date": rows[-1][0].isoformat() if rows else None,
        "last_14_days": [{"date": r[0].isoformat(), "issued": int(r[1]), "unmet": int(r[2] or 0)} for r in rows[-14:]],
    }


def _batches(db: Session, run_id: str | None, fid: int, mid: int) -> dict[str, Any]:
    snap = (
        db.scalars(
            select(ExpiryRisk)
            .where(ExpiryRisk.run_id == run_id, ExpiryRisk.facility_id == fid, ExpiryRisk.medicine_id == mid)
            .order_by(ExpiryRisk.expiry_date)
        ).all()
        if run_id
        else []
    )
    cur = db.scalars(
        select(Batch)
        .where(Batch.facility_id == fid, Batch.medicine_id == mid, Batch.qty_on_hand > 0)
        .order_by(Batch.expiry_date, Batch.id)
    ).all()
    return {
        "at_run": [
            {
                "batch_id": e.batch_id,
                "expiry_date": e.expiry_date.isoformat(),
                "qty_on_hand": e.qty_on_hand,
                "expected_consumed_before_expiry": e.expected_consumed_before_expiry,
                "units_at_risk": e.units_at_risk,
                "action": e.action,
            }
            for e in snap
        ],
        "current": [
            {
                "batch_id": b.id,
                "lot_no": b.lot_no,
                "expiry_date": b.expiry_date.isoformat(),
                "qty_on_hand": b.qty_on_hand,
            }
            for b in cur
        ],
        "note": "at_run = the expiry step's FEFO snapshot of this run (batches expiring within its 365-day "
        "projection); current = batches now (may have moved since the run)",
    }


def _incoming(db: Session, fid: int, mid: int, sim_date: date, horizon: int) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(IncomingShipment)
        .where(
            IncomingShipment.facility_id == fid,
            IncomingShipment.medicine_id == mid,
            IncomingShipment.status == "PENDING",
            IncomingShipment.expected_date < sim_date + timedelta(days=horizon),
        )
        .order_by(IncomingShipment.expected_date)
    )
    return [
        {"id": s.id, "qty": s.qty, "expected_date": s.expected_date.isoformat(), "source": s.source, "ref_id": s.ref_id}
        for s in rows
    ]


def _stock_check(db: Session, run_id: str | None, fid: int, mid: int, today: date) -> dict[str, Any]:
    """Has the stock moved since the run? (run value is net of APPROVED, not-dispatched transfers, D19)."""
    r = (
        db.scalars(
            select(StockoutRisk).where(
                StockoutRisk.run_id == run_id, StockoutRisk.facility_id == fid, StockoutRisk.medicine_id == mid
            )
        ).first()
        if run_id
        else None
    )
    now = on_hand(db, fid, mid, as_of=today)
    at_run = r.on_hand if r is not None else None
    return {
        "on_hand_at_run": at_run,
        "incoming_at_run": r.incoming_qty if r is not None else None,
        "usable_on_hand_now": now,
        "changed_since_run": None if at_run is None else at_run != now,
    }


def _subject_summary(subject_type: str, row: Any) -> dict[str, Any]:
    if subject_type == "risk":
        return {
            "level": row.level,
            "p_stockout_7d": row.p_stockout_7d,
            "p_stockout_14d": row.p_stockout_14d,
            "p_stockout_30d": row.p_stockout_30d,
            "days_to_stockout": {"p10": row.days_p10, "p50": row.days_p50, "p90": row.days_p90},
            "on_hand": row.on_hand,
            "incoming_qty": row.incoming_qty,
            "daily_p50": row.daily_p50,
            "days_of_cover": row.days_of_cover,
            "lead_time_days": row.lead_time_days,
        }
    if subject_type == "expiry":
        return {
            "batch_id": row.batch_id,
            "expiry_date": row.expiry_date.isoformat(),
            "days_to_expiry": row.days_to_expiry,
            "qty_on_hand": row.qty_on_hand,
            "expected_consumed_before_expiry": row.expected_consumed_before_expiry,
            "units_at_risk": row.units_at_risk,
            "value_at_risk_inr": row.value_at_risk_inr,
            "action": row.action,
        }
    if subject_type == "proposal":
        checks = row.constraint_checks or []
        return {
            "status": row.status,
            "qty": row.qty,
            "batch_id": row.batch_id,
            "solver": row.solver,
            "source": row.source,
            "score": row.score,
            "distance_km": row.distance_km,
            "travel_minutes": row.travel_minutes,
            "shortfall_covered_units": row.shortfall_covered_units,
            "waste_avoided_inr": row.waste_avoided_inr,
            "constraint_checks": {"passed": sum(1 for c in checks if c.get("passed")), "total": len(checks)},
        }
    if subject_type == "suggestion":
        return {
            "qty": row.qty,
            "packs": row.packs,
            "reorder_point": row.reorder_point,
            "max_level": row.max_level,
            "safety_stock": row.safety_stock,
            "projected_position": row.projected_position,
            "mean_daily": row.mean_daily,
            "lead_time_days": row.lead_time_days,
            "value_inr": row.value_inr,
            "priority": row.priority,
            "risk_level": row.risk_level,
            "budget_ok": row.budget_ok,
            "transfer_covered_qty": row.transfer_covered_qty,
        }
    return {"model": row.model, "demand_class": row.demand_class, "mean_daily": row.mean_daily}


def _formula(subject_type: str) -> list[str]:
    return {
        "forecast": [
            "class = f(ADI, CV^2): SMOOTH/ERRATIC -> Holt-Winters weekly; INTERMITTENT/LUMPY -> Croston-SBA or TSB",
            "P10/P90 = P50 + empirical backtest residual quantiles, widened by sqrt(h) past the first window",
        ],
        "risk": [
            "demand paths ~ NegBin(mean P50, var ((P90 - P10) / 2.563)^2), mc_paths paths, seeded per series",
            "stock_t = batches usable at t (FEFO, expiry-aware) + incoming_t - cumulative demand_t",
            "p_stockout(h) = share of paths with stock <= 0 within h days; days P10/P50/P90 over paths",
        ],
        "expiry": [
            "project P50 daily demand; consume batches in expiry order (FEFO)",
            "units_at_risk = qty_on_hand - expected_consumed_before_expiry; value = units x unit cost",
        ],
        "proposal": [
            "min alpha*sum VED*(need - received) + beta*waste + gamma*trip cost + delta*trips (CP-SAT)",
            "s.t. donor keeps safety stock; usable before expiry; cold chain; distance <= max_km; min packs",
        ],
        "suggestion": [
            "safety = z * sd_daily * sqrt(L); min = mean*L + safety; max = mean*(L + review) + safety",
            "order when projected position at today+L < min; qty = max - position, rounded up to packs",
        ],
    }[subject_type]


@router.get("/{subject_type}/{subject_id}")
def trace(
    subject_type: str, subject_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Provenance of one number: the run, inputs, parameters and engine steps behind it (scoped like the subject)."""
    if subject_type not in SUBJECT_TYPES:
        raise HTTPException(404, f"Unknown subject type {subject_type} (expected {', '.join(SUBJECT_TYPES)})")
    row, fac_ids, series, run_id = _load(db, subject_type, subject_id)
    scope = facility_scope(user)
    if scope is not None and scope not in fac_ids:
        raise HTTPException(404, f"Unknown {subject_type} {subject_id}")
    state = get_sim_state(db)
    latest = state.latest_run_id
    run = db.get(EngineRun, run_id) if run_id else None
    metric_run = run_id or latest  # user-created proposals have no run: use the latest run's model inputs
    sim_date = run.sim_date if run is not None else state.current_sim_date
    params, params_source, changed = params_at_run(db, run)
    facs = {f.id: f for f in db.scalars(select(Facility).where(Facility.id.in_(fac_ids)))}
    med = db.get(Medicine, series[0][1])
    horizon = int(params.get("forecast_horizon_days", 60))
    inputs_series: list[dict[str, Any]] = []
    for fid, mid in series:
        role = ("receiver" if fid == series[0][0] else "donor") if subject_type == "proposal" else "subject"
        if scope is not None and fid != scope:  # the other party of a proposal: no cross-facility inventory
            inputs_series.append(
                {
                    "facility": facility_ref(facs.get(fid)),
                    "role": role,
                    "redacted": True,
                    "note": "another facility's stock and history are visible to network roles only",
                }
            )
            continue
        inputs_series.append(
            {
                "facility": facility_ref(facs.get(fid)),
                "role": role,
                "redacted": False,
                "forecast": _metric(db, metric_run, fid, mid),
                "history": _history(db, fid, mid, sim_date),
                "batches": _batches(db, metric_run, fid, mid),
                "incoming_shipments": _incoming(db, fid, mid, sim_date, horizon),
                "last_data_update": iso(facs[fid].last_data_update) if fid in facs else None,
                "rng_stream": f"sha256(SIM_SEED|{sim_date.isoformat()}|risk|{fid}|{mid})"
                if subject_type == "risk"
                else None,
                "stock_check": _stock_check(db, metric_run, fid, mid, state.current_sim_date),
            }
        )
    steps = {s.get("name"): s for s in (run.steps if run is not None else [])}
    lineage = []
    for name in LINEAGE[subject_type]:
        s = steps.get(name, {})
        what, table = STEP_OUTPUTS[name]
        lineage.append(
            {
                "step": name,
                "status": s.get("status", "unknown" if run is not None else "n/a"),
                "ms": s.get("ms"),
                "produced": what,
                "table": table,
                "summary": s.get("summary", {}),
            }
        )
    expl: dict[str, Any] = {"method": None, "llm_enabled": get_settings().llm_enabled}
    if subject_type in EXPLANATION_SUBJECTS:
        methods = set(
            db.scalars(
                select(Explanation.method).where(
                    Explanation.subject_type == subject_type, Explanation.subject_id == str(row.id)
                )
            )
        )
        expl.update(
            method="LLM" if "LLM" in methods else "TEMPLATE",
            stored_methods=sorted(methods),
            rule="template always rendered; an LLM rewrite is used only if every number in it appears in "
            "the facts (numeric guard), cached by facts hash",
        )
    else:
        expl.update(method="NUMERIC", rule="forecasts are shown as numbers and bands, not text")
    extra: dict[str, Any] = {}
    if subject_type == "proposal":
        alts = db.scalars(
            select(ProposalAlternative)
            .where(ProposalAlternative.proposal_id == row.id)
            .order_by(ProposalAlternative.id)
        ).all()
        extra["alternatives_considered"] = [
            {
                "facility_id": a.facility_id,
                "available_units": a.available_units,
                "distance_km": a.distance_km,
                "reason_key": a.reason_key,
                "reason": a.reason,
            }
            if scope is None or a.facility_id == scope
            else {
                "facility_id": None,
                "available_units": None,
                "distance_km": a.distance_km,
                "reason_key": a.reason_key,
                "reason": None,
                "redacted": True,
            }
            for a in alts
        ]
        extra["constraint_checks"] = row.constraint_checks or []
    return {
        "subject": {
            "type": subject_type,
            "id": subject_id,
            "facilities": [facility_ref(facs.get(f)) for f in fac_ids],
            "medicine": medicine_ref(med),
            "values": _subject_summary(subject_type, row),
        },
        "run": None
        if run is None
        else {
            "id": run.id,
            "sim_date": run.sim_date.isoformat(),
            "trigger": run.trigger,
            "status": run.status,
            "engine_version": run.engine_version,
            "started_at": iso(run.started_at),
            "finished_at": iso(run.finished_at),
            "duration_ms": run.duration_ms,
            "is_latest": run.id == latest,
            "steps": [{"name": s.get("name"), "status": s.get("status"), "ms": s.get("ms")} for s in run.steps or []],
        },
        "inputs": {
            "params": {k: params.get(k) for k in PARAM_KEYS.get(subject_type, PARAM_KEYS["forecast"])},
            "params_source": params_source,
            "params_changed_since_run": changed,
            "risk_horizons_days": list(RISK_HORIZONS) if subject_type == "risk" else None,
            "series": inputs_series,
        },
        "lineage": lineage,
        "method": {"formulas": _formula(subject_type)},
        "explanation_method": expl,
        **extra,
    }
