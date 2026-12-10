"""Facts builders ("facts first, words second").

One JSON-able dict per subject (risk / proposal / expiry / suggestion). Every number is stored as
{"value": raw, "unit": unit, "text": formatted} so templates, the UI facts toggle and the numeric
guard all see the same figures. Facts also carry run_id, affected facility ids, drivers
[{key,label,value,tone,...}] and recommended_actions [{type,label,target_id}].
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import (
    Batch,
    ExpiryRisk,
    Facility,
    ForecastMetric,
    Medicine,
    PurchaseSuggestion,
    Route,
    Signal,
    StockoutRisk,
    Surplus,
    TransferProposal,
)
from app.engines.common import facility_label, get_sim_state, medicine_label, on_hand
from app.engines.explain.render import FORMATTERS, VALUE_UNIT_WORDS, plural_en, ved_word
from app.engines.params import LEVEL_ORDER, EngineParams, load_params

SUBJECT_TYPES = ("risk", "proposal", "expiry", "suggestion")
LEVEL_ORDER_WITH_INFO = {**LEVEL_ORDER, "INFO": 4}  # sort key for alerts and briefing items
H_SHORT_DAYS = 7
H_MID_DAYS = 14
EXPIRY_WINDOW_DAYS = 30
SIGNAL_RECENT_DAYS = 7
TREND_NOTABLE_PCT = 10.0
IN_TRANSIT_STATUSES = ("DISPATCHED", "IN_TRANSIT")
EXPIRY_ACTION_WORDS = {
    "NONE": "no action needed",
    "USE_FIRST": "use this batch first",
    "TRANSFER": "transfer it to a facility that needs it",
    "RETURN": "return it to the warehouse",
    "WRITE_OFF": "plan the write-off",
}


class SubjectNotFound(LookupError):
    """Unknown subject (or outside the caller's scope)."""


# ------------------------------------------------------------------ small helpers


def qty(value: Any, unit: str, kind: str = "int") -> dict[str, Any] | None:
    """A number with its unit and formatted text; None stays None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        fv = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(fv):
        return None
    raw: int | float = int(value) if isinstance(value, int) else round(fv, 4)
    return {"value": raw, "unit": unit, "text": FORMATTERS[kind](raw)}


def fac_info(f: Facility | None) -> dict[str, Any] | None:
    """Facility reference stored in facts (id, name, display name, scenario label, ...), or None."""
    if f is None:
        return None
    return {"id": f.id, "name": f.name, "display_name": facility_label(f), "label": f.scenario_label, "type": f.type}


def med_info(m: Medicine | None) -> dict[str, Any] | None:
    """Medicine reference stored in facts (id, name, display name, ...), or None."""
    if m is None:
        return None
    return {
        "id": m.id,
        "name": f"{m.generic_name} {m.strength}",
        "display_name": medicine_label(m),
        "unit": m.unit,
        "ved_class": m.ved_class,
        "cold_chain": bool(m.cold_chain),
        "therapeutic_group": m.therapeutic_group,
    }


def driver(
    key: str,
    label: str,
    q: dict[str, Any] | None,
    unit: str,
    tone: str,
    med_unit: str | None = None,
    raw: str | None = None,
) -> dict[str, Any] | None:
    """Driver chip. `num` = formatted number (or word key), `unit` = how to show it (localised later)."""
    num = raw if raw is not None else (q or {}).get("text")
    if num is None:
        return None
    words = VALUE_UNIT_WORDS["en"]
    if unit in ("days", "minutes", "km"):
        value = f"{num} {words[unit]}"
    elif unit == "med_unit":
        value = f"{num} {plural_en(med_unit or 'unit')}"
    elif unit == "level":
        value = str(num).lower()
    elif unit == "ved":
        value = ved_word(str(num), "en")
    elif unit == "word":
        value = words.get(str(num), str(num))
    else:
        value = str(num)
    d = {"key": key, "label": label, "value": value, "tone": tone, "num": num, "unit": unit}
    if med_unit:
        d["med_unit"] = med_unit
    return d


def action(type_: str, label: str, target_id: Any) -> dict[str, Any]:
    """A recommended action: type, label and target id (as a string)."""
    return {"type": type_, "label": label, "target_id": None if target_id is None else str(target_id)}


def _clean(items: list[Any]) -> list[Any]:
    return [x for x in items if x is not None]


def _signal_facility_ids(s: Signal) -> set[int]:
    ids: set[int] = set()
    det = s.details if isinstance(s.details, dict) else {}
    for key in ("facility_ids", "facilities"):
        for x in det.get(key) or []:
            if isinstance(x, int):
                ids.add(x)
            elif isinstance(x, dict) and isinstance(x.get("id"), int):
                ids.add(x["id"])
    if s.facility_id is not None:
        ids.add(s.facility_id)
    return ids


# ------------------------------------------------------------------ context (batch-loaded lookups)


class FactsContext:
    """Lookups shared by many facts builders (one pipeline step or one request)."""

    def __init__(
        self,
        session: Session,
        run_id: str | None = None,
        sim_date: date | None = None,
        params: EngineParams | None = None,
    ) -> None:
        self.session = session
        state = get_sim_state(session)
        self.run_id = run_id if run_id is not None else state.latest_run_id
        self.sim_date = sim_date or state.current_sim_date
        self.params = params or load_params(session)
        self.facs = {f.id: f for f in session.scalars(select(Facility))}
        self.meds = {m.id: m for m in session.scalars(select(Medicine))}
        self._memo: dict[str, Any] = {}

    def _get(self, key: str, fn: Callable[[], Any]) -> Any:
        if key not in self._memo:
            self._memo[key] = fn()
        return self._memo[key]

    def metrics(self) -> dict[tuple[int, int], ForecastMetric]:
        return self._get(
            "metrics",
            lambda: {
                (x.facility_id, x.medicine_id): x
                for x in self.session.scalars(select(ForecastMetric).where(ForecastMetric.run_id == self.run_id))
            },
        )

    def risks(self) -> dict[tuple[int, int], StockoutRisk]:
        return self._get(
            "risks",
            lambda: {
                (x.facility_id, x.medicine_id): x
                for x in self.session.scalars(select(StockoutRisk).where(StockoutRisk.run_id == self.run_id))
            },
        )

    def recent_signals(self) -> list[Signal]:
        lo = self.sim_date - timedelta(days=SIGNAL_RECENT_DAYS)
        return self._get(
            "signals",
            lambda: list(
                self.session.scalars(
                    select(Signal)
                    .where(Signal.run_id == self.run_id, Signal.date >= lo, Signal.date <= self.sim_date)
                    .order_by(Signal.score.desc(), Signal.id)
                )
            ),
        )

    def surplus_by_med(self) -> dict[int, list[Surplus]]:
        def load() -> dict[int, list[Surplus]]:
            out: dict[int, list[Surplus]] = {}
            for s in self.session.scalars(
                select(Surplus).where(Surplus.run_id == self.run_id, Surplus.shareable_units > 0)
            ):
                out.setdefault(s.medicine_id, []).append(s)
            return out

        return self._get("surplus", load)

    def open_proposals(self) -> list[TransferProposal]:
        return self._get(
            "open_proposals",
            lambda: list(
                self.session.scalars(
                    select(TransferProposal).where(TransferProposal.status == "PROPOSED").order_by(TransferProposal.id)
                )
            ),
        )

    def suggestions(self) -> dict[tuple[int, int], PurchaseSuggestion]:
        return self._get(
            "suggestions",
            lambda: {
                (x.facility_id, x.medicine_id): x
                for x in self.session.scalars(
                    select(PurchaseSuggestion).where(PurchaseSuggestion.run_id == self.run_id)
                )
            },
        )

    def route(self, a: int, b: int) -> Route | None:
        routes = self._get(
            "routes", lambda: {(r.from_facility_id, r.to_facility_id): r for r in self.session.scalars(select(Route))}
        )
        return routes.get((a, b)) or routes.get((b, a))

    def spike_flags(self, facility_id: int, medicine_id: int) -> dict[str, Any]:
        med = self.meds.get(medicine_id)
        group = med.therapeutic_group if med else None
        spike = outbreak = False
        for s in self.recent_signals():
            if s.kind == "SPIKE" and s.facility_id == facility_id and s.medicine_id in (None, medicine_id):
                spike = True
            elif s.kind == "OUTBREAK" and group and s.therapeutic_group == group:
                fids = _signal_facility_ids(s)
                if not fids or facility_id in fids:
                    outbreak = True
        return {"spike": spike, "outbreak": outbreak}

    def best_open_transfer(self, to_facility_id: int, medicine_id: int) -> TransferProposal | None:
        cands = [
            p for p in self.open_proposals() if p.to_facility_id == to_facility_id and p.medicine_id == medicine_id
        ]
        return max(cands, key=lambda p: (p.shortfall_covered_units or 0, p.qty, -p.id), default=None)


def _envelope(ctx: FactsContext, subject_type: str, subject_id: Any, run_id: str | None) -> dict[str, Any]:
    return {
        "subject_type": subject_type,
        "subject_id": str(subject_id),
        "run_id": run_id,
        "sim_date": ctx.sim_date.isoformat(),
        "data": "SIMULATED",
    }


def _transfer_brief(ctx: FactsContext, p: TransferProposal, unit: str) -> dict[str, Any]:
    return {
        "proposal_id": p.id,
        "status": p.status,
        "donor": fac_info(ctx.facs.get(p.from_facility_id)),
        "receiver": fac_info(ctx.facs.get(p.to_facility_id)),
        "qty": qty(p.qty, unit),
        "distance_km": qty(p.distance_km, "km", "dec"),
        "travel_minutes": qty(p.travel_minutes, "minutes"),
    }


# ------------------------------------------------------------------ risk


def risk_facts(ctx: FactsContext, r: StockoutRisk) -> dict[str, Any]:
    """Facts for one stockout risk: stock, cover, demand trend, spike flags, drivers and actions."""
    fac, med = ctx.facs.get(r.facility_id), ctx.meds.get(r.medicine_id)
    unit = med.unit if med else "unit"
    met = ctx.metrics().get((r.facility_id, r.medicine_id))
    flags = ctx.spike_flags(r.facility_id, r.medicine_id)
    trend = float(met.trend_pct) if met and met.trend_pct is not None else None
    seasonal = float(met.seasonal_factor) if met and met.seasonal_factor is not None else None
    values = {
        "on_hand": qty(r.on_hand, unit),
        "incoming": qty(r.incoming_qty or 0, unit),
        "daily_p50": qty(r.daily_p50, f"{unit}/day", "dec"),
        "days_of_cover": qty(r.days_of_cover, "days", "dec"),
        "days_p10": qty(r.days_p10, "days", "dec"),
        "days_p50": qty(r.days_p50, "days", "dec"),
        "days_p90": qty(r.days_p90, "days", "dec"),
        "p_stockout_7d": qty(r.p_stockout_7d, "probability", "pct"),
        "p_stockout_14d": qty(r.p_stockout_14d, "probability", "pct"),
        "p_stockout_30d": qty(r.p_stockout_30d, "probability", "pct"),
        "lead_time": qty(r.lead_time_days, "days", "dec"),
        "horizon_7d": qty(H_SHORT_DAYS, "days"),
        "horizon_14d": qty(H_MID_DAYS, "days"),
        "forecast_horizon": qty(ctx.params.forecast_horizon_days, "days"),
        "trend_pct": qty(trend, "%", "spct"),
        "trend_abs_pct": qty(abs(trend) if trend is not None else None, "%", "ppct"),
        "seasonal_factor": qty(seasonal, "x", "dec2"),
        "seasonal_pct": qty((seasonal - 1) * 100 if seasonal is not None else None, "%", "spct"),
    }
    flags.update(
        stockout_expected=r.days_p50 is not None,
        trend_up=trend is not None and trend >= TREND_NOTABLE_PCT,
        trend_down=trend is not None and trend <= -TREND_NOTABLE_PCT,
        seasonal_high=seasonal is not None and seasonal >= 1 + TREND_NOTABLE_PCT / 100,
        low_confidence=bool(met.low_confidence) if met else False,
        vital=bool(med and med.ved_class == "V"),
    )
    best = ctx.best_open_transfer(r.facility_id, r.medicine_id)
    transfer = _transfer_brief(ctx, best, unit) if best else None
    donors: list[dict[str, Any]] = []
    for s in ctx.surplus_by_med().get(r.medicine_id, []):
        if s.facility_id == r.facility_id:
            continue
        rt = ctx.route(s.facility_id, r.facility_id)
        donors.append(
            {
                "facility": fac_info(ctx.facs.get(s.facility_id)),
                "shareable": qty(s.shareable_units, unit),
                "distance_km": qty(rt.distance_km, "km", "dec") if rt else None,
                "travel_minutes": qty(rt.travel_minutes, "minutes") if rt else None,
                "_sort": rt.travel_minutes if rt else 1e9,
            }
        )
    donors.sort(key=lambda d: (d["_sort"], -(d["shareable"] or {}).get("value", 0)))
    donors = [{k: v for k, v in d.items() if k != "_sort"} for d in donors[:3]]
    sug = ctx.suggestions().get((r.facility_id, r.medicine_id))
    suggestion = (
        {
            "suggestion_id": sug.id,
            "qty": qty(sug.qty, unit),
            "value_inr": qty(sug.value_inr, "INR", "inr"),
            "budget_ok": bool(sug.budget_ok),
        }
        if sug
        else None
    )

    doc, lead = r.days_of_cover, r.lead_time_days
    drivers = _clean(
        [
            driver(
                "days_of_cover",
                "Days of cover",
                values["days_of_cover"],
                "days",
                "risk" if doc is not None and doc < lead else "neutral",
            ),
            driver(
                "p_stockout_7d",
                "Stock-out chance in 7 days",
                values["p_stockout_7d"],
                "pct",
                "risk" if r.p_stockout_7d >= 0.5 else ("neutral" if r.p_stockout_7d >= 0.1 else "good"),
            ),
            driver("days_p50", "Likely stock-out in", values["days_p50"], "days", "risk"),
            driver(
                "lead_time",
                "Replenishment lead time",
                values["lead_time"],
                "days",
                "risk" if doc is not None and lead > doc else "neutral",
            ),
            driver(
                "trend",
                "Demand trend",
                values["trend_pct"],
                "pct",
                "risk" if flags["trend_up"] else ("good" if flags["trend_down"] else "neutral"),
            ),
            driver(
                "seasonal",
                "Seasonal factor",
                values["seasonal_pct"],
                "pct",
                "risk" if flags["seasonal_high"] else "neutral",
            )
            if seasonal is not None and seasonal != 1
            else None,
            driver("spike", "Demand spike", None, "word", "risk", raw="yes")
            if flags["spike"] or flags["outbreak"]
            else None,
            driver("incoming", "Incoming stock", values["incoming"], "med_unit", "good", med_unit=unit)
            if (r.incoming_qty or 0) > 0
            else None,
            driver("transfer", "Proposed transfer", transfer["qty"], "med_unit", "good", med_unit=unit)
            if transfer
            else None,
            driver("donor_surplus", "Shareable nearby", donors[0]["shareable"], "med_unit", "good", med_unit=unit)
            if donors and not transfer
            else None,
            driver("ved", "VED class", None, "ved", "risk" if flags["vital"] else "neutral", raw=med.ved_class)
            if med
            else None,
            driver("low_confidence", "Data confidence", None, "word", "risk", raw="low")
            if flags["low_confidence"]
            else None,
        ]
    )
    actions = []
    if transfer:
        actions.append(action("OPEN_PROPOSAL", "Review the proposed transfer", best.id if best else None))
    elif donors:
        actions.append(action("FIND_STOCK", "Find nearby stock", r.medicine_id))
    if sug:
        actions.append(action("OPEN_PROCUREMENT", "Review the purchase suggestion", sug.id))
    actions.append(action("OPEN_FORECAST", "Open the forecast", f"{r.facility_id}/{r.medicine_id}"))
    affected = [r.facility_id] + ([best.from_facility_id] if best else [])
    return {
        **_envelope(ctx, "risk", r.id, r.run_id),
        "level": r.level,
        "facility": fac_info(fac),
        "medicine": med_info(med),
        "values": values,
        "flags": flags,
        "transfer": transfer,
        "donors": donors,
        "suggestion": suggestion,
        "stockout_date_p50": (ctx.sim_date + timedelta(days=round(r.days_p50))).isoformat()
        if r.days_p50 is not None
        else None,
        "affected_facility_ids": affected,
        "drivers": drivers,
        "recommended_actions": actions,
    }


# ------------------------------------------------------------------ proposal


def proposal_facts(ctx: FactsContext, p: TransferProposal) -> dict[str, Any]:
    """Facts for one transfer proposal: quantity, batch, route, constraint checks, drivers and actions."""
    med = ctx.meds.get(p.medicine_id)
    donor, recv = ctx.facs.get(p.from_facility_id), ctx.facs.get(p.to_facility_id)
    unit = med.unit if med else "unit"
    batch = ctx.session.get(Batch, p.batch_id) if p.batch_id else None
    checks = [c for c in (p.constraint_checks or []) if isinstance(c, dict)]
    failed = [str(c.get("label") or c.get("key")) for c in checks if not c.get("passed")]
    rr = ctx.risks().get((p.to_facility_id, p.medicine_id))
    threshold = float(ctx.params.officer_approval_threshold_inr)
    requires_admin = float(p.value_inr or 0) > threshold
    donor_stock = on_hand(ctx.session, p.from_facility_id, p.medicine_id, as_of=ctx.sim_date)
    values = {
        "qty": qty(p.qty, unit),
        "distance_km": qty(p.distance_km, "km", "dec"),
        "travel_minutes": qty(p.travel_minutes, "minutes"),
        "value_inr": qty(p.value_inr, "INR", "inr"),
        "waste_avoided_inr": qty(p.waste_avoided_inr, "INR", "inr"),
        "shortfall_covered": qty(p.shortfall_covered_units, unit),
        "checks_passed": qty(len(checks) - len(failed), "checks"),
        "checks_total": qty(len(checks), "checks"),
        "approval_threshold_inr": qty(threshold, "INR", "inr"),
        "donor_on_hand": qty(donor_stock, unit),
        "batch_days_to_expiry": qty((batch.expiry_date - ctx.sim_date).days, "days") if batch else None,
        "receiver_on_hand": qty(rr.on_hand, unit) if rr else None,
        "receiver_days_of_cover": qty(rr.days_of_cover, "days", "dec") if rr else None,
        "receiver_days_p50": qty(rr.days_p50, "days", "dec") if rr else None,
        "receiver_p_stockout_7d": qty(rr.p_stockout_7d, "probability", "pct") if rr else None,
        "horizon_7d": qty(H_SHORT_DAYS, "days"),
    }
    flags = {"requires_admin": requires_admin, "all_passed": not failed, "cold_chain": bool(med and med.cold_chain)}
    drivers = _clean(
        [
            driver(
                "receiver_level",
                "Receiver risk",
                None,
                "level",
                "risk" if rr and rr.level in ("CRITICAL", "HIGH") else "neutral",
                raw=rr.level,
            )
            if rr
            else None,
            driver(
                "receiver_cover",
                "Receiver days of cover",
                values["receiver_days_of_cover"],
                "days",
                "risk" if rr and rr.days_of_cover is not None and rr.days_of_cover < rr.lead_time_days else "neutral",
            ),
            driver("transfer", "Quantity", values["qty"], "med_unit", "neutral", med_unit=unit),
            driver("batch_expiry", "Batch expires in", values["batch_days_to_expiry"], "days", "neutral"),
            driver("waste_avoided", "Expiry waste avoided", values["waste_avoided_inr"], "inr", "good")
            if (p.waste_avoided_inr or 0) > 0
            else None,
            driver("travel", "Travel time", values["travel_minutes"], "minutes", "neutral"),
            driver(
                "checks",
                "Safety checks passed",
                None,
                "text",
                "good" if not failed else "risk",
                raw=f"{(values['checks_passed'] or {}).get('text')}/{(values['checks_total'] or {}).get('text')}",
            )
            if checks
            else None,
        ]
    )
    actions = [
        action("OPEN_PROPOSAL", "Review the proposed transfer" if p.status == "PROPOSED" else "Open the transfer", p.id)
    ]
    if rr:
        actions.append(action("OPEN_RISK", "Open the stock-out risk", rr.id))
    return {
        **_envelope(ctx, "proposal", p.id, ctx.run_id),
        "proposal_run_id": p.run_id,
        "status": p.status,
        "solver": p.solver,
        "source": p.source,
        "level": rr.level if rr else None,
        "medicine": med_info(med),
        "facility": fac_info(recv),
        "donor": fac_info(donor),
        "receiver": fac_info(recv),
        "batch": {"lot_no": batch.lot_no, "expiry_date": batch.expiry_date.isoformat()} if batch else None,
        "checks": [
            {"key": c.get("key"), "label": c.get("label"), "passed": bool(c.get("passed")), "detail": c.get("detail")}
            for c in checks
        ],
        "failed_checks": failed,
        "receiver_level": rr.level if rr else None,
        "values": values,
        "flags": flags,
        "affected_facility_ids": [p.from_facility_id, p.to_facility_id],
        "drivers": drivers,
        "recommended_actions": actions,
    }


# ------------------------------------------------------------------ expiry


def expiry_facts(ctx: FactsContext, e: ExpiryRisk) -> dict[str, Any]:
    """Facts for one batch at risk of expiry: days to expiry, units and value at risk, drivers and actions."""
    fac, med = ctx.facs.get(e.facility_id), ctx.meds.get(e.medicine_id)
    unit = med.unit if med else "unit"
    batch = ctx.session.get(Batch, e.batch_id)
    values = {
        "days_to_expiry": qty(e.days_to_expiry, "days"),
        "qty_on_hand": qty(e.qty_on_hand, unit),
        "expected_use": qty(round(e.expected_consumed_before_expiry or 0), unit),
        "units_at_risk": qty(e.units_at_risk, unit),
        "value_at_risk": qty(e.value_at_risk_inr, "INR", "inr"),
        "window_30d": qty(EXPIRY_WINDOW_DAYS, "days"),
    }
    best: dict[str, Any] | None = None
    props = [p for p in ctx.open_proposals() if p.batch_id == e.batch_id and p.from_facility_id == e.facility_id]
    if props:
        p = max(props, key=lambda x: x.qty)
        rr = ctx.risks().get((p.to_facility_id, p.medicine_id))
        best = {
            **_transfer_brief(ctx, p, unit),
            "facility": fac_info(ctx.facs.get(p.to_facility_id)),
            "level": rr.level if rr else None,
        }
    else:
        needs = [
            r
            for (f, m), r in ctx.risks().items()
            if m == e.medicine_id and f != e.facility_id and r.level in ("CRITICAL", "HIGH")
        ]
        cands = []
        for r in needs:
            rt = ctx.route(e.facility_id, r.facility_id)
            cands.append((rt.travel_minutes if rt else 1e9, r, rt))
        if cands:
            _, r, rt = min(cands, key=lambda c: (c[0], -r_score(c[1])))
            best = {
                "proposal_id": None,
                "facility": fac_info(ctx.facs.get(r.facility_id)),
                "level": r.level,
                "travel_minutes": qty(rt.travel_minutes, "minutes") if rt else None,
                "distance_km": qty(rt.distance_km, "km", "dec") if rt else None,
            }
    flags = {"within_window": e.days_to_expiry <= EXPIRY_WINDOW_DAYS, "at_risk": e.units_at_risk > 0}
    drivers = _clean(
        [
            driver(
                "days_to_expiry",
                "Days to expiry",
                values["days_to_expiry"],
                "days",
                "risk" if flags["within_window"] else "neutral",
            ),
            driver(
                "units_at_risk",
                "Units at risk",
                values["units_at_risk"],
                "med_unit",
                "risk" if e.units_at_risk > 0 else "good",
                med_unit=unit,
            ),
            driver(
                "value_at_risk",
                "Value at risk",
                values["value_at_risk"],
                "inr",
                "risk" if e.value_at_risk_inr > 0 else "good",
            ),
            driver(
                "expected_use",
                "Expected use before expiry",
                values["expected_use"],
                "med_unit",
                "neutral",
                med_unit=unit,
            ),
        ]
    )
    actions = []
    if best and best.get("proposal_id") is not None:
        actions.append(action("OPEN_PROPOSAL", "Review the proposed transfer", best["proposal_id"]))
    elif best:
        actions.append(action("FIND_STOCK", "Find nearby stock", e.medicine_id))
    actions.append(action("OPEN_EXPIRY", "Open the expiry details", e.id))
    affected = [e.facility_id] + ([best["facility"]["id"]] if best and best.get("facility") else [])
    return {
        **_envelope(ctx, "expiry", e.id, e.run_id),
        "action": e.action,
        "action_text": EXPIRY_ACTION_WORDS.get(e.action, e.action.lower()),
        "facility": fac_info(fac),
        "medicine": med_info(med),
        "batch": {"lot_no": batch.lot_no if batch else None, "expiry_date": e.expiry_date.isoformat()},
        "values": values,
        "flags": flags,
        "best_receiver": best,
        "affected_facility_ids": affected,
        "drivers": drivers,
        "recommended_actions": actions,
    }


def r_score(r: StockoutRisk) -> float:
    """Sort score of a stockout risk (0 when missing)."""
    return float(r.sort_score or 0.0)


# ------------------------------------------------------------------ suggestion


def suggestion_facts(ctx: FactsContext, s: PurchaseSuggestion) -> dict[str, Any]:
    """Facts for one purchase suggestion: quantities, value, priority, drivers and actions."""
    fac, med = ctx.facs.get(s.facility_id), ctx.meds.get(s.medicine_id)
    unit = med.unit if med else "unit"
    values = {
        "qty": qty(s.qty, unit),
        "packs": qty(s.packs, "packs"),
        "reorder_point": qty(round(s.reorder_point), unit),
        "max_level": qty(round(s.max_level), unit),
        "safety_stock": qty(round(s.safety_stock), unit),
        "position": qty(round(s.projected_position), unit),
        "mean_daily": qty(s.mean_daily, f"{unit}/day", "dec"),
        "lead_time": qty(s.lead_time_days, "days", "dec"),
        "value_inr": qty(s.value_inr, "INR", "inr"),
        "priority": qty(s.priority, "rank"),
        "transfer_covered": qty(s.transfer_covered_qty or 0, unit),
        "review_period": qty(ctx.params.review_period_days, "days"),
        "service_level": qty(ctx.params.service_level, "probability", "pct"),
    }
    below = s.projected_position < s.reorder_point
    flags = {"budget_ok": bool(s.budget_ok), "below_min": below, "status": s.status}
    drivers = _clean(
        [
            driver(
                "position",
                "Projected position",
                values["position"],
                "med_unit",
                "risk" if below else "neutral",
                med_unit=unit,
            ),
            driver(
                "reorder_point", "Reorder level (Min)", values["reorder_point"], "med_unit", "neutral", med_unit=unit
            ),
            driver("safety_stock", "Safety stock", values["safety_stock"], "med_unit", "neutral", med_unit=unit),
            driver("lead_time", "Lead time", values["lead_time"], "days", "neutral"),
            driver(
                "budget", "Budget", None, "word", "good" if s.budget_ok else "risk", raw="ok" if s.budget_ok else "over"
            ),
        ]
    )
    return {
        **_envelope(ctx, "suggestion", s.id, s.run_id),
        "level": s.risk_level,
        "facility": fac_info(fac),
        "medicine": med_info(med),
        "values": values,
        "flags": flags,
        "affected_facility_ids": [s.facility_id],
        "drivers": drivers,
        "recommended_actions": [action("OPEN_PROCUREMENT", "Review the purchase suggestion", s.id)],
    }


# ------------------------------------------------------------------ dispatch

_MODELS: dict[str, Any] = {
    "risk": StockoutRisk,
    "proposal": TransferProposal,
    "expiry": ExpiryRisk,
    "suggestion": PurchaseSuggestion,
}
_BUILDERS: dict[str, Callable[[FactsContext, Any], dict[str, Any]]] = {
    "risk": risk_facts,
    "proposal": proposal_facts,
    "expiry": expiry_facts,
    "suggestion": suggestion_facts,
}


def load_subject(session: Session, subject_type: str, subject_id: Any) -> Any:
    """The row of a subject by type and id; raises SubjectNotFound for an unknown type, a bad or unknown id."""
    model = _MODELS.get(subject_type)
    try:
        pk = int(str(subject_id))
    except ValueError:
        pk = None
    if pk is not None and not 0 < pk < 2**63:  # SQLite INTEGER range: larger ids would raise OverflowError
        pk = None
    row = session.get(model, pk) if model is not None and pk is not None else None
    if row is None:
        raise SubjectNotFound(f"Unknown {subject_type} {subject_id}")
    return row


def subject_facility_ids(subject_type: str, row: Any) -> set[int]:
    """Facilities a subject concerns: donor and receiver for a proposal, otherwise its facility."""
    if subject_type == "proposal":
        return {row.from_facility_id, row.to_facility_id}
    return {row.facility_id}


def build_facts(ctx: FactsContext, subject_type: str, row: Any) -> dict[str, Any]:
    """Facts of one subject, built by its type's builder."""
    return _BUILDERS[subject_type](ctx, row)


# ------------------------------------------------------------------ district KPIs (dashboard + briefing)


def district_kpis(session: Session, run_id: str | None, scope_facility_id: int | None = None) -> dict[str, Any]:
    """KPIs from the latest run; scope_facility_id limits everything to one facility (pharmacist)."""
    rq = select(StockoutRisk.facility_id, StockoutRisk.level).where(StockoutRisk.run_id == run_id)
    eq = select(
        func.coalesce(func.sum(ExpiryRisk.value_at_risk_inr), 0.0), func.coalesce(func.sum(ExpiryRisk.units_at_risk), 0)
    ).where(ExpiryRisk.run_id == run_id, ExpiryRisk.days_to_expiry <= EXPIRY_WINDOW_DAYS)
    pq = select(func.count()).select_from(TransferProposal).where(TransferProposal.status == "PROPOSED")
    tq = select(func.count()).select_from(TransferProposal).where(TransferProposal.status.in_(IN_TRANSIT_STATUSES))
    if scope_facility_id is not None:
        rq = rq.where(StockoutRisk.facility_id == scope_facility_id)
        eq = eq.where(ExpiryRisk.facility_id == scope_facility_id)
        both = or_(
            TransferProposal.from_facility_id == scope_facility_id, TransferProposal.to_facility_id == scope_facility_id
        )
        pq, tq = pq.where(both), tq.where(both)
    rows = session.execute(rq).all()
    value, units = session.execute(eq).one()
    return {
        "facilities_at_risk": len({f for f, lvl in rows if lvl in ("CRITICAL", "HIGH")}),
        "critical_medicines": sum(1 for _, lvl in rows if lvl == "CRITICAL"),
        "high_risks": sum(1 for _, lvl in rows if lvl == "HIGH"),
        "expiry_value_30d_inr": round(float(value or 0.0), 2),
        "units_at_risk_30d": int(units or 0),
        "pending_approvals": int(session.scalar(pq) or 0),
        "in_transit": int(session.scalar(tq) or 0),
    }
