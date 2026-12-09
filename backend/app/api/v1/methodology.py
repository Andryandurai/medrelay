"""Live "How it works": GET /methodology (any logged-in user).

Every engine section carries the technique, its formulas as text, the assumptions, how it is validated, and
LIVE numbers read from the latest engine run (step summaries + output tables). Nothing here is hard-coded
except the method descriptions and references (plan Section 16).
"""

from __future__ import annotations

import statistics
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rbac import get_current_user
from app.db.models import (
    AuditChain,
    AuditLog,
    Batch,
    ConsumptionDaily,
    EngineRun,
    ExpiryRisk,
    Explanation,
    Facility,
    ForecastEval,
    ForecastMetric,
    Medicine,
    PurchaseSuggestion,
    Route,
    StockLedger,
    StockoutRisk,
    TransferProposal,
    UploadBatch,
    User,
)
from app.db.session import get_db
from app.engines.common import get_sim_state
from app.engines.params import load_params

router = APIRouter(prefix="/methodology", tags=["trust"])

REFERENCES = [
    {"group": "Methods", "items": [
        {"title": "Hyndman & Athanasopoulos, Forecasting: Principles and Practice (3rd ed.)", "url": "https://otexts.com/fpp3/"},
        {"title": "Nixtla statsforecast: intermittent demand (Croston, TSB, ADIDA)", "url": "https://nixtlaverse.nixtla.io/"},
        {"title": "Google OR-Tools CP-SAT", "url": "https://developers.google.com/optimization/cp/cp_solver"},
        {"title": "Google OR-Tools minimum cost flows", "url": "https://developers.google.com/optimization/flow/mincostflow"},
    ]},
    {"group": "Supply-chain practice", "items": [
        {"title": "USAID | DELIVER: The Logistics Handbook (max-min inventory control, ch. 4)", "url": "https://pdf.usaid.gov/"},
        {"title": "WHO TRS 1025 Annex 7: good storage and distribution practices for medical products (2020)", "url": "https://www.who.int/"},
        {"title": "ABC and VED analysis of a tertiary institute pharmacy store (PGIMER)", "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC3021698/"},
    ]},
    {"group": "Essential medicines lists", "items": [
        {"title": "National List of Essential Medicines 2022 (India), CDSCO", "url": "https://cdsco.gov.in/"},
        {"title": "WHO Model Lists of Essential Medicines (24th list, 2025)", "url": "https://www.who.int/"},
    ]},
    {"group": "Indian medicine supply chains", "items": [
        {"title": "UNDP: Electronic Vaccine Intelligence Network (eVIN)", "url": "https://www.undp.org/"},
        {"title": "eVIN evaluation, PLOS ONE (2020)", "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC7643996/"},
        {"title": "Tamil Nadu Medical Services Corporation", "url": "https://tnmsc.tn.gov.in/"},
    ]},
    {"group": "AI for medicine supply (research)", "items": [
        {"title": "Improving Access to Essential Medicines via Decision-Aware Machine Learning (Sierra Leone)",
         "url": "https://arxiv.org/abs/2607.20542"},
    ]},
]


def _count(db: Session, model: Any, *where: Any) -> int:
    q = select(func.count()).select_from(model)
    for w in where:
        q = q.where(w)
    return int(db.scalar(q) or 0)


def _r(x: float | None, nd: int = 4) -> float | None:
    return None if x is None else round(float(x), nd)


def _mean(vals: list[float | None]) -> float | None:
    v = [float(x) for x in vals if x is not None]
    return round(statistics.fmean(v), 4) if v else None


def _median(vals: list[float | None]) -> float | None:
    v = [float(x) for x in vals if x is not None]
    return round(statistics.median(v), 4) if v else None


def _data_volumes(db: Session) -> dict[str, Any]:
    fac_types = dict(db.execute(select(Facility.type, func.count()).group_by(Facility.type)).all())
    ved = dict(db.execute(select(Medicine.ved_class, func.count()).group_by(Medicine.ved_class)).all())
    c_min, c_max = db.execute(select(func.min(ConsumptionDaily.date), func.max(ConsumptionDaily.date))).one()
    return {
        "facilities": sum(fac_types.values()), "facilities_by_type": fac_types,
        "medicines": sum(ved.values()), "medicines_by_ved": ved,
        "cold_chain_medicines": _count(db, Medicine, Medicine.cold_chain.is_(True)),
        "routes": _count(db, Route), "batches": _count(db, Batch),
        "batches_with_stock": _count(db, Batch, Batch.qty_on_hand > 0),
        "units_on_hand": int(db.scalar(select(func.coalesce(func.sum(Batch.qty_on_hand), 0))) or 0),
        "ledger_rows": _count(db, StockLedger), "consumption_rows": _count(db, ConsumptionDaily),
        "consumption_from": c_min.isoformat() if c_min else None, "consumption_to": c_max.isoformat() if c_max else None,
        "consumption_days": (c_max - c_min).days + 1 if c_min and c_max else 0,
    }


def _steps(run: EngineRun | None) -> dict[str, dict[str, Any]]:
    return {s["name"]: s for s in (run.steps if run is not None else [])
            if isinstance(s, dict) and isinstance(s.get("name"), str)}


def _forecasting(db: Session, run_id: str | None, step: dict[str, Any], params: Any) -> dict[str, Any]:
    rows = db.scalars(select(ForecastMetric).where(ForecastMetric.run_id == run_id)).all() if run_id else []
    cross: dict[str, dict[str, int]] = {}
    for m in rows:
        cross.setdefault(m.demand_class, {}).setdefault(m.model, 0)
        cross[m.demand_class][m.model] += 1
    scored = [m for m in rows if m.mase is not None]
    live: dict[str, Any] = {
        "series": len(rows), "class_by_model": cross,
        "median_mase": _median([m.mase for m in scored]), "median_naive_mase": _median([m.naive_mase for m in scored]),
        "median_wape": _median([m.wape for m in scored]),
        "share_beating_naive": _r(sum(1 for m in scored if m.beats_naive) / len(scored)) if scored else None,
        "mean_p90_coverage": _mean([m.p90_coverage for m in scored]), "p90_coverage_target": 0.9,
        "low_confidence_series": sum(1 for m in rows if m.low_confidence),
        "fit_ms": (step.get("summary") or {}).get("fit_ms"), "horizon_days": params.forecast_horizon_days,
        "backtest": {"folds": params.backtest_folds, "horizon_days": params.backtest_horizon_days},
    }
    # Only scalar columns: loading whole rows would decode every row's large `details` / `candidates` JSON.
    evals = db.execute(select(ForecastEval.pinball_p10, ForecastEval.pinball_p50, ForecastEval.pinball_p90,
                              ForecastEval.crps, ForecastEval.coverage_p10, ForecastEval.coverage_p50,
                              ForecastEval.coverage_p90, ForecastEval.fva_pct)
                       .where(ForecastEval.run_id == run_id)).all() if run_id else []
    if evals:
        live["probabilistic_evaluation"] = {
            "series": len(evals), "mean_pinball": {"p10": _mean([e.pinball_p10 for e in evals]),
                                                   "p50": _mean([e.pinball_p50 for e in evals]),
                                                   "p90": _mean([e.pinball_p90 for e in evals])},
            "mean_crps": _mean([e.crps for e in evals]),
            "mean_coverage": {"p10": _mean([e.coverage_p10 for e in evals]), "p50": _mean([e.coverage_p50 for e in evals]),
                              "p90": _mean([e.coverage_p90 for e in evals])},
            "median_fva_pct": _median([e.fva_pct for e in evals]),
        }
    return {
        "key": "forecasting", "name": "Demand forecasting",
        "technique": "Syntetos-Boylan demand classification (ADI / CV^2) -> Holt-Winters (weekly) for smooth/erratic "
                     "series, Croston-SBA or TSB for intermittent/lumpy ones; quantile bands from backtest residuals",
        "formulas": [
            "ADI = days / non-zero days;  CV^2 = (sd / mean of non-zero demand)^2;  cut-offs ADI 1.32, CV^2 0.49",
            "Croston-SBA: z_t = z + a(y - z), p_t = p + a(q - p) on demand events; forecast = (1 - a/2) z / p",
            "TSB: probability updated every day: pi_t = pi + b(1[y>0] - pi); forecast = pi * z",
            "MASE = MAE / MAE(seasonal-naive, in-sample);  WAPE = sum|e| / sum y",
            "P10/P90 = P50 + empirical residual quantiles of the rolling-origin backtest, widened by sqrt(h)",
        ],
        "assumptions": ["Scenario and seasonal multipliers reach the model only through history (no look-ahead)",
                        "smoothing parameters picked per series from a small grid by one-step SSE (decision D17)",
                        "warehouse demand = aggregate of facility demand"],
        "validation": ["rolling-origin backtest per series (folds x horizon above)", "share of series beating seasonal-naive",
                       "P90 coverage (ideal 0.90)"],
        "live": live,
    }


def _risk(db: Session, run_id: str | None, step: dict[str, Any], params: Any) -> dict[str, Any]:
    levels = dict(db.execute(select(StockoutRisk.level, func.count()).where(StockoutRisk.run_id == run_id)
                             .group_by(StockoutRisk.level)).all()) if run_id else {}
    summ = step.get("summary") or {}
    return {
        "key": "risk", "name": "Stock-out risk (Monte Carlo)",
        "technique": "Monte-Carlo simulation of daily demand paths against FEFO, expiry-aware stock plus confirmed "
                     "incoming shipments",
        "formulas": [
            "demand_t ~ NegBin(mean = P50_t, var = ((P90_t - P10_t) / (2 * 1.2816))^2), Poisson when var <= mean; "
            "sampled by inverse CDF from a seeded stream per series",
            "stock_t = usable batches (expiry > t) + incoming_t - cumulative demand_t",
            "p_stockout(h) = (paths with stock <= 0 by day h) / paths, h in {7, 14, 30}",
            "CRITICAL if p(<=7d) >= 0.5 or on hand + incoming within lead time < P50 demand over lead time; "
            "HIGH if p(<=14d) >= 0.5; MEDIUM if p(<=30d) >= 0.5",
        ],
        "assumptions": ["paths are independent across series (no shared shocks)", "lead time = warehouse lead time "
                        "+ supplier delay (decision D29)", "APPROVED-but-not-dispatched transfers are already gone (D19)"],
        "validation": ["monotonicity: p7 <= p14 <= p30 (tested)", "time machine shows predictions coming true"],
        "live": {"series": sum(levels.values()), "levels": levels, "paths": summ.get("paths", params.mc_paths),
                 "horizon_days": summ.get("horizon_days", params.forecast_horizon_days),
                 "horizons_days": [7, 14, 30], "elapsed_ms": step.get("ms")},
    }


def _expiry(db: Session, run_id: str | None, step: dict[str, Any]) -> dict[str, Any]:
    acts = dict(db.execute(select(ExpiryRisk.action, func.count()).where(ExpiryRisk.run_id == run_id)
                           .group_by(ExpiryRisk.action)).all()) if run_id else {}
    units, value = db.execute(select(func.coalesce(func.sum(ExpiryRisk.units_at_risk), 0),
                                     func.coalesce(func.sum(ExpiryRisk.value_at_risk_inr), 0.0))
                              .where(ExpiryRisk.run_id == run_id)).one() if run_id else (0, 0.0)
    summ = step.get("summary") or {}
    return {
        "key": "expiry", "name": "Expiry intelligence (FEFO projection)",
        "technique": "Project P50 demand forward and consume batches first-expiry-first-out",
        "formulas": ["expected_consumed_before_expiry(b) = demand left for b after earlier-expiring batches, up to expiry",
                     "units_at_risk = qty_on_hand - expected_consumed;  value = units x unit cost",
                     "action: WRITE_OFF > TRANSFER > USE_FIRST > RETURN (> 90 days left) > NONE (D18)"],
        "assumptions": ["P50 demand (not P10) drives the projection", "beyond the forecast horizon the last 28 forecast "
                        "days' mean is used"],
        "validation": ["Scenario 0 numbers", "property tests"],
        "live": {"batches": sum(acts.values()), "actions": acts, "units_at_risk": int(units),
                 "value_at_risk_inr": round(float(value), 2), "projection_days": summ.get("projection_days")},
    }


def _optimisation(db: Session, run_id: str | None, step: dict[str, Any], params: Any) -> dict[str, Any]:
    summ = step.get("summary") or {}
    gb = summ.get("greedy_baseline") or {}
    live: dict[str, Any] = {k: summ.get(k) for k in ("medicines_solved", "proposals", "solvers", "units", "value_inr",
                                                       "waste_avoided_inr", "shortfall_covered_units", "superseded")}
    live["elapsed_ms"] = step.get("ms")
    if gb:
        live["cp_sat_vs_greedy"] = gb
        go, co = gb.get("greedy_objective"), gb.get("cpsat_objective")
        if go and co is not None and go > 0:
            live["objective_improvement_pct"] = round(100.0 * (go - co) / go, 2)
    if run_id:
        live["proposals_by_status"] = dict(db.execute(select(TransferProposal.status, func.count())
                                                      .where(TransferProposal.run_id == run_id)
                                                      .group_by(TransferProposal.status)).all())
    return {
        "key": "optimisation", "name": "Redistribution optimiser (OR-Tools CP-SAT)",
        "technique": "Per-medicine integer program over donor batches x receivers, greedy fallback",
        "formulas": [
            "min alpha*sum_j VED_j*(need_j - sum x) + beta*sum_b waste_b(x) + gamma*sum trip_cost*y + delta*sum y",
            "need_j = max(0, P90 demand over H + safety_j - on_hand_j - incoming_j)",
            "sum_j x[b,j] <= shareable_b;  sum_b x[b,j] <= need_j + buffer;  x <= P50_j * usable days on arrival",
            "cold chain -> route cold_chain_ok and transit <= max hours;  distance <= max_km;  x >= min packs * y",
        ],
        "parameters": {"alpha": params.opt_alpha, "beta": params.opt_beta, "gamma": params.opt_gamma,
                       "delta": params.opt_delta, "horizon_days": params.redistribution_horizon_days,
                       "max_km": params.max_transfer_km, "time_limit_s": params.opt_time_limit_s},
        "assumptions": ["donors never go below their own safety stock", "CRITICAL/HIGH facilities never donate",
                        "transit days = max(1, ceil(minutes / 1440)) (D21)"],
        "validation": ["constraint checklist stored on every proposal and re-checked at approval/dispatch",
                       "greedy baseline solved on the same data each run (numbers above)"],
        "live": live,
    }


def _procurement(db: Session, run_id: str | None, step: dict[str, Any], params: Any) -> dict[str, Any]:
    summ = step.get("summary") or {}
    funded = _count(db, PurchaseSuggestion, PurchaseSuggestion.run_id == run_id,
                    PurchaseSuggestion.budget_ok.is_(True)) if run_id else 0
    return {
        "key": "procurement", "name": "Procurement (max-min with safety stock)",
        "technique": "USAID max-min inventory control run AFTER redistribution, VED/ABC budget priority",
        "formulas": [f"safety = z * sd_d * sqrt(L)   (z = {params.z:.2f} for {100 * params.service_level:.0f}% service)",
                     "min = mean_d * L + safety;  max = mean_d * (L + review) + safety",
                     "order if projected position(today + L) < min;  qty = max - position, rounded up to packs",
                     "budget: fund V -> E -> D, then ABC, stop at the first item that does not fit (D22)"],
        "assumptions": ["demand sd from the last 90 days", "transfer-covered need is not purchased"],
        "validation": ["purchase quantity falls when transfers cover the need (test)"],
        "live": {**{k: summ.get(k) for k in ("suggestions", "total_required_inr", "funded_inr", "budget_inr",
                                              "transfer_covered_units")}, "funded_items": funded,
                 "review_period_days": params.review_period_days, "z": params.z},
    }


def _signals(step: dict[str, Any]) -> dict[str, Any]:
    summ = step.get("summary") or {}
    return {
        "key": "signals", "name": "Demand spikes and outbreak signal",
        "technique": "Per-series spike rule + spatial clustering of spiking facilities",
        "formulas": ["spike: issues > P90 two days running, or z > 3 that also beats the trailing 28-day max (D20)",
                     "outbreak: >= 3 facilities within 15 km of the cluster centroid spiking on fever/diarrhoea "
                     "medicines in the same 5-day window"],
        "assumptions": ["minimum excess max(3 units, 50% of mean) to cut false alarms"],
        "validation": ["precision and recall against the simulator's ground-truth outbreak events"],
        "live": {k: summ.get(k) for k in ("spikes", "outbreaks", "precision", "recall", "n_events", "n_signals",
                                          "eval_days")},
    }


def _explanations(db: Session, step: dict[str, Any]) -> dict[str, Any]:
    by_method = dict(db.execute(select(Explanation.method, func.count()).group_by(Explanation.method)).all())
    summ = step.get("summary") or {}
    return {
        "key": "explanations", "name": "Explanations (facts first, words second)",
        "technique": "Facts JSON -> Jinja2 template (EN/TA/HI); optional Gemini rewrite behind a numeric guard",
        "formulas": ["guard: every number in the LLM text must appear in the facts JSON, else the template is used",
                     "cache key: sha256(facts JSON + template version)"],
        "assumptions": ["no clinical advice or substitution; works with no API key"],
        "validation": ["guard test with a fabricated number", "facts toggle in the UI"],
        "live": {"explained_this_run": summ.get("explained"), "step_method": summ.get("method"),
                 "stored_by_method": by_method, "llm_enabled": get_settings().llm_enabled},
    }


def _impact() -> dict[str, Any]:
    from app.sim import impact

    cache = getattr(impact, "_CACHE", {}) or {}
    latest = list(cache.values())[-1] if cache else None
    live: dict[str, Any] = {"cached": latest is not None}
    if latest is not None:
        live.update(days=latest.get("days"), label=latest.get("label"),
                    policies=[{"key": p.get("key"), "kpis": p.get("kpis")} for p in latest.get("policies", [])])
    return {
        "key": "impact", "name": "Impact simulator (counterfactual replay)",
        "technique": "Replay N simulated days under Reactive, Static max-min and MedRelay with identical seeded demand",
        "formulas": ["service level = 1 - unmet units / demand units", "same demand draws for all policies (common "
                     "random numbers), so differences come from the policy"],
        "assumptions": ["simulated outcome on simulated data", "MedRelay transfer horizon 7 days (D28)"],
        "validation": ["identical seeds give identical totals (tested)"],
        "live": live,
    }


def _governance(db: Session) -> dict[str, Any]:
    head = db.execute(select(AuditChain.audit_id, AuditChain.hash).order_by(AuditChain.audit_id.desc()).limit(1)).first()
    uploads = dict(db.execute(select(UploadBatch.status, func.count()).group_by(UploadBatch.status)).all())
    return {
        "key": "governance", "name": "Governance and provenance",
        "technique": "Hash-chained audit log, validated CSV ingestion, per-number provenance (/trace)",
        "formulas": ["hash_i = SHA-256(hash_{i-1} || canonical JSON of audit row i), hash_0 = 64 zeros",
                     "checkpoint = HMAC-SHA256(key from JWT_SECRET, head_id | head_hash), stored as a chained audit row "
                     "and returned as a receipt to keep outside the system",
                     "stock count variance v = counted - book(count date, incl. earlier counts posted since); "
                     "posted today as ADJUSTMENT rows"],
        "assumptions": ["a full rewrite of the chain by someone with DB access is caught by a signed checkpoint "
                        "receipt kept outside the database (GET /audit/verify?head_id&head_hash&mac), as long as "
                        "JWT_SECRET is not also compromised; checkpoint rows inside the database can be deleted by "
                        "that same attacker, so on their own they only catch a rewrite that leaves them in place"],
        "validation": ["tamper tests: any edited field, deleted row or chain entry breaks verification at that id",
                       "uploads keep sum(ledger) == on-hand per batch (tested)"],
        "live": {"audit_rows": _count(db, AuditLog), "chain_entries": _count(db, AuditChain),
                 "chain_head_id": head[0] if head else None, "chain_head_hash": head[1] if head else None,
                 "signed_checkpoints": _count(db, AuditLog, AuditLog.action == "audit.checkpoint"),
                 "uploads_by_status": uploads, "users": _count(db, User)},
    }


@router.get("")
def methodology(_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    state = get_sim_state(db)
    run = db.get(EngineRun, state.latest_run_id) if state.latest_run_id else None
    run_id = run.id if run is not None else None
    steps = _steps(run)
    params = load_params(db)
    return {
        "sim_date": state.current_sim_date.isoformat(),
        "label": "Simulated data: every number below is computed from the latest engine run",
        "run": None if run is None else {
            "id": run.id, "sim_date": run.sim_date.isoformat(), "trigger": run.trigger, "status": run.status,
            "engine_version": run.engine_version, "duration_ms": run.duration_ms,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "steps": [{"name": s.get("name"), "status": s.get("status"), "ms": s.get("ms")} for s in run.steps or []],
        },
        "data": _data_volumes(db),
        "engines": [
            _forecasting(db, run_id, steps.get("forecast", {}), params),
            _risk(db, run_id, steps.get("risk", {}), params),
            _expiry(db, run_id, steps.get("expiry", {})),
            _optimisation(db, run_id, steps.get("optimise", {}), params),
            _procurement(db, run_id, steps.get("procure", {}), params),
            _signals(steps.get("spikes", {})),
            _explanations(db, steps.get("explain", {})),
            _impact(),
            _governance(db),
        ],
        "references": REFERENCES,
        "references_source": "plan Section 16 (checked 9 Dec 2026)",
    }
