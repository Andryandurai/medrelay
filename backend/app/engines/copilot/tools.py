"""Read-only copilot tools over the latest engine run, scoped by the caller's RBAC.

Every tool takes a ToolContext (session + user + scope) and returns a JSON-safe dict. Tools never write
to the database. Pharmacists (facility_scope != None) see their own facility in full; asking about
another facility returns {"denied": "scope"} instead of data, and other facilities appear only as
shareable stock in nearest_availability (no on-hand figures), like the availability finder.
No tool output contains user names, emails or user ids (safe to show to an LLM).
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.rbac import facility_scope, has_permission
from app.db.models import (
    Batch,
    ExpiryRisk,
    Facility,
    Medicine,
    Route,
    StockoutRisk,
    Surplus,
    TransferProposal,
    User,
)
from app.engines.common import get_sim_date
from app.engines.explain import SubjectNotFound, build_briefing, get_explanation
from app.engines.explain.render import fmt_inr, fmt_int, fmt_pct, level_word, unit_word, ved_word
from app.engines.params import LEVEL_ORDER
from app.engines.pipeline import latest_run_id

LEVELS = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
OPEN_STATUSES = ("PROPOSED", "APPROVED", "DISPATCHED", "IN_TRANSIT")
DEFAULT_LIMIT = 8


@dataclass
class ToolContext:
    """Per-question state of the read-only tools: session, user (RBAC scope), language and the calls made."""

    session: Session
    user: User | None
    lang: str = "en"
    calls: list[dict[str, Any]] = field(default_factory=list)
    outputs: list[dict[str, Any]] = field(default_factory=list)
    facs: dict[int, Facility] = field(default_factory=dict)
    meds: dict[int, Medicine] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.facs:
            self.facs = {f.id: f for f in self.session.scalars(select(Facility))}
        if not self.meds:
            self.meds = {m.id: m for m in self.session.scalars(select(Medicine))}
        self.run_id = latest_run_id(self.session)
        self.sim_date: date = get_sim_date(self.session)

    @property
    def scope(self) -> int | None:
        return facility_scope(self.user) if self.user is not None else None

    def fac(self, fid: int | None) -> dict[str, Any] | None:
        f = self.facs.get(fid) if fid is not None else None
        return {"id": f.id, "name": f.name, "label": f.scenario_label, "type": f.type} if f else None

    def med(self, mid: int | None) -> dict[str, Any] | None:
        m = self.meds.get(mid) if mid is not None else None
        if m is None:
            return None
        return {
            "id": m.id,
            "name": f"{m.generic_name} {m.strength}",
            "label": m.scenario_label,
            "unit": m.unit,
            "ved_class": m.ved_class,
            "cold_chain": m.cold_chain,
        }

    def units(self, mid: int | None, n: float | int | None = 2) -> str:
        m = self.meds.get(mid) if mid is not None else None
        return unit_word(m.unit if m else "unit", self.lang, n)


def _pin(ctx: ToolContext, facility_id: int | None) -> tuple[int | None, bool]:
    """(effective facility filter, denied). Scoped users are pinned to their own facility."""
    scope = ctx.scope
    if scope is None:
        return facility_id, False
    if facility_id is not None and facility_id != scope:
        return scope, True
    return scope, False


def _denied(kind: str, **extra: Any) -> dict[str, Any]:
    return {"denied": kind, "items": [], "total": 0, **extra}


# ------------------------------------------------------------------ tools


def search_medicine(
    ctx: ToolContext,
    query: str | None = None,
    medicine_ids: list[int] | None = None,
    cold_chain: bool | None = None,
    ved_class: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Catalogue lookup (not facility-sensitive): by resolved ids, by text, or by flags."""
    rows = sorted(ctx.meds.values(), key=lambda m: m.id)
    if medicine_ids:
        rows = [m for m in rows if m.id in set(medicine_ids)]
    elif query:
        from app.engines.copilot.nlu import Catalogue, parse

        cat = Catalogue.from_rows(
            [],
            [
                {
                    "id": m.id,
                    "code": m.code,
                    "generic_name": m.generic_name,
                    "strength": m.strength,
                    "dosage_form": m.dosage_form,
                    "unit": m.unit,
                    "label": m.scenario_label,
                }
                for m in rows
            ],
        )
        p = parse(query, cat)
        ids = {i for mm in p.medicines + p.ambiguous for i in mm.ids}
        q = query.casefold()
        rows = [
            m
            for m in rows
            if m.id in ids
            or q in m.generic_name.casefold()
            or q == m.code.casefold()
            or q == (m.therapeutic_group or "").casefold()
        ]
    if cold_chain is not None:
        rows = [m for m in rows if bool(m.cold_chain) == cold_chain]
    if ved_class:
        rows = [m for m in rows if m.ved_class == ved_class.upper()]
    items = [
        {
            "medicine": ctx.med(m.id),
            "code": m.code,
            "strength": m.strength,
            "dosage_form": m.dosage_form,
            "ved_class": m.ved_class,
            "ved": ved_word(m.ved_class, ctx.lang),
            "cold_chain": bool(m.cold_chain),
            "therapeutic_group": m.therapeutic_group,
            "nlem_section": m.nlem_section,
            "level": m.level,
        }
        for m in rows[:limit]
    ]
    return {"items": items, "total": len(rows)}


def _level_filter(level: str | None) -> list[str] | None:
    if not level:
        return None
    lv = level.upper()
    if lv == "HIGH":  # "high risk" in everyday language includes the critical ones
        return ["CRITICAL", "HIGH"]
    return [lv] if lv in LEVELS else None


def get_risk(
    ctx: ToolContext,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    level: str | None = None,
    horizon_days: int | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Monte-Carlo stockout risk rows of the latest run (sorted by VED-weighted urgency)."""
    fid, denied = _pin(ctx, facility_id)
    if denied:
        return _denied("scope", requested_facility=ctx.fac(facility_id))
    if ctx.run_id is None:
        return {"items": [], "total": 0, "counts": {}}
    q = select(StockoutRisk).where(StockoutRisk.run_id == ctx.run_id)
    if fid is not None:
        q = q.where(StockoutRisk.facility_id == fid)
    if medicine_id is not None:
        q = q.where(StockoutRisk.medicine_id == medicine_id)
    rows = list(ctx.session.scalars(q))
    counts = {lv: sum(1 for r in rows if r.level == lv) for lv in LEVELS}
    levels = _level_filter(level)
    window = None
    if levels is not None:
        rows = [r for r in rows if r.level in levels]
    elif horizon_days is not None:
        window = 7 if horizon_days <= 7 else 14 if horizon_days <= 14 else 30
        attr = {7: "p_stockout_7d", 14: "p_stockout_14d", 30: "p_stockout_30d"}[window]
        rows = [r for r in rows if float(getattr(r, attr)) >= 0.5]
    elif fid is None or medicine_id is None:
        rows = [r for r in rows if r.level in ("CRITICAL", "HIGH")]  # lists: actionable rows by default
    rows.sort(key=lambda r: (LEVEL_ORDER.get(r.level, 9), -float(r.sort_score or 0), r.id))
    items = []
    for r in rows[:limit]:
        dp50 = None if r.days_p50 is None else int(round(r.days_p50))
        items.append(
            {
                "risk_id": r.id,
                "facility": ctx.fac(r.facility_id),
                "medicine": ctx.med(r.medicine_id),
                "level": r.level,
                "level_word": level_word(r.level, ctx.lang),
                "on_hand": int(r.on_hand),
                "incoming_qty": int(r.incoming_qty or 0),
                "daily_p50": round(float(r.daily_p50), 1),
                "days_of_cover": None if r.days_of_cover is None else round(float(r.days_of_cover), 1),
                "p_stockout_7d_pct": fmt_pct(r.p_stockout_7d),
                "p_stockout_14d_pct": fmt_pct(r.p_stockout_14d),
                "p_stockout_30d_pct": fmt_pct(r.p_stockout_30d),
                "days_p50": dp50,
                "stockout_date_p50": None if dp50 is None else (ctx.sim_date + timedelta(days=dp50)).isoformat(),
                "unit_word": ctx.units(r.medicine_id, r.on_hand),
            }
        )
    return {
        "items": items,
        "total": len(rows),
        "counts": counts,
        "window_days": window,
        "query": {"facility": ctx.fac(fid), "medicine": ctx.med(medicine_id)},
        "levels": levels,
        "sim_date": ctx.sim_date.isoformat(),
        "windows": [7, 14, 30],
        "threshold": "50%",
    }


def list_proposals(
    ctx: ToolContext,
    status: list[str] | str | None = None,
    medicine_id: int | None = None,
    facility_id: int | None = None,
    from_facility_id: int | None = None,
    to_facility_id: int | None = None,
    proposal_id: int | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Transfer proposals (no user names). Scoped users see only proposals touching their facility."""
    scope = ctx.scope
    asked = [x for x in (facility_id, from_facility_id, to_facility_id) if x is not None]
    if scope is not None and asked and scope not in asked:
        return _denied("scope", requested_facility=ctx.fac(asked[0]))
    statuses = [status] if isinstance(status, str) else list(status or OPEN_STATUSES)
    if proposal_id is not None:
        q = select(TransferProposal).where(TransferProposal.id == proposal_id)
    else:
        q = select(TransferProposal).where(TransferProposal.status.in_([s.upper() for s in statuses]))
    if medicine_id is not None:
        q = q.where(TransferProposal.medicine_id == medicine_id)
    if facility_id is not None:
        q = q.where(
            or_(TransferProposal.from_facility_id == facility_id, TransferProposal.to_facility_id == facility_id)
        )
    if from_facility_id is not None:
        q = q.where(TransferProposal.from_facility_id == from_facility_id)
    if to_facility_id is not None:
        q = q.where(TransferProposal.to_facility_id == to_facility_id)
    if scope is not None:
        q = q.where(or_(TransferProposal.from_facility_id == scope, TransferProposal.to_facility_id == scope))
    rows = list(ctx.session.scalars(q.order_by(TransferProposal.id)))
    levels: dict[tuple[int, int], str] = {}
    if ctx.run_id is not None and rows:
        for f, m, lv in ctx.session.execute(
            select(StockoutRisk.facility_id, StockoutRisk.medicine_id, StockoutRisk.level).where(
                StockoutRisk.run_id == ctx.run_id
            )
        ):
            levels[(f, m)] = lv
    rows.sort(
        key=lambda p: (
            OPEN_STATUSES.index(p.status) if p.status in OPEN_STATUSES else 9,
            LEVEL_ORDER.get(levels.get((p.to_facility_id, p.medicine_id), ""), 9),
            -float(p.score or 0),
            p.id,
        )
    )
    items = [
        {
            "proposal_id": p.id,
            "medicine": ctx.med(p.medicine_id),
            "from_facility": ctx.fac(p.from_facility_id),
            "to_facility": ctx.fac(p.to_facility_id),
            "qty": int(p.qty),
            "unit_word": ctx.units(p.medicine_id, p.qty),
            "status": p.status,
            "receiver_level": levels.get((p.to_facility_id, p.medicine_id)),
            "distance_km": round(float(p.distance_km or 0), 1),
            "travel_minutes": int(round(p.travel_minutes or 0)),
            "all_checks_passed": all(bool(c.get("passed")) for c in (p.constraint_checks or [])),
            "solver": p.solver,
            "shortfall_covered_units": int(p.shortfall_covered_units or 0),
            "waste_avoided_inr": fmt_inr(p.waste_avoided_inr or 0),
        }
        for p in rows[:limit]
    ]
    return {
        "items": items,
        "total": len(rows),
        "statuses": statuses,
        "query": {
            "medicine": ctx.med(medicine_id),
            "facilities": [ctx.fac(x) for x in (facility_id, from_facility_id, to_facility_id) if x],
        },
    }


def nearest_availability(
    ctx: ToolContext, medicine_id: int, near_facility_id: int | None = None, limit: int = 5
) -> dict[str, Any]:
    """Facilities holding shareable stock of a medicine, nearest first (to the requesting facility)."""
    if medicine_id not in ctx.meds:
        return {"items": [], "total": 0, "error": "unknown medicine"}
    near, denied = _pin(ctx, near_facility_id)
    if denied:
        return _denied("scope", requested_facility=ctx.fac(near_facility_id))
    s = ctx.session
    on_hand: dict[int, int] = defaultdict(int)
    earliest: dict[int, str] = {}
    for b in s.scalars(
        select(Batch)
        .where(Batch.medicine_id == medicine_id, Batch.qty_on_hand > 0, Batch.expiry_date > ctx.sim_date)
        .order_by(Batch.expiry_date)
    ):
        on_hand[b.facility_id] += b.qty_on_hand
        earliest.setdefault(b.facility_id, b.expiry_date.isoformat())
    share: dict[int, int] = defaultdict(int)
    if ctx.run_id:
        for sp in s.scalars(select(Surplus).where(Surplus.run_id == ctx.run_id, Surplus.medicine_id == medicine_id)):
            share[sp.facility_id] += int(sp.shareable_units)
    routes = (
        {r.from_facility_id: r for r in s.scalars(select(Route).where(Route.to_facility_id == near))}
        if near is not None
        else {}
    )
    rows: list[dict[str, Any]] = []
    for fid, units in share.items():
        f = ctx.facs.get(fid)
        if units <= 0 or f is None or fid == near or f.type == "WAREHOUSE":
            continue
        r = routes.get(fid)
        row = {
            "facility": ctx.fac(fid),
            "shareable_units": int(units),
            "distance_km": round(float(r.distance_km), 1) if r else None,
            "travel_minutes": int(round(r.travel_minutes)) if r else None,
            "route_available": bool(r.available) if r else None,
            "cold_chain_ok": bool(r.cold_chain_ok) if r else None,
            "earliest_expiry": earliest.get(fid),
        }
        if ctx.scope is None:
            row["on_hand"] = int(on_hand.get(fid, 0))
        rows.append(row)
    if near is not None:
        rows.sort(
            key=lambda x: (
                x["route_available"] is False,
                x["travel_minutes"] if x["travel_minutes"] is not None else 1e9,
                x["facility"]["id"],
            )
        )
    else:
        rows.sort(key=lambda x: (-x["shareable_units"], x["facility"]["id"]))
    return {
        "items": rows[:limit],
        "total": len(rows),
        "medicine": ctx.med(medicine_id),
        "near_facility": ctx.fac(near),
        "total_shareable": int(sum(x["shareable_units"] for x in rows)),
        "unit_word": ctx.units(medicine_id),
    }


def expiry_at_risk(
    ctx: ToolContext,
    facility_id: int | None = None,
    horizon_days: int | None = None,
    medicine_id: int | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """FEFO expiry projection: batches with units expected to expire unused within the horizon."""
    fid, denied = _pin(ctx, facility_id)
    if denied:
        return _denied("scope", requested_facility=ctx.fac(facility_id))
    horizon = int(horizon_days or 30)
    if ctx.run_id is None:
        return {"items": [], "total": 0, "horizon_days": horizon, "units_at_risk": 0, "value_at_risk": fmt_inr(0)}
    q = select(ExpiryRisk).where(
        ExpiryRisk.run_id == ctx.run_id, ExpiryRisk.units_at_risk > 0, ExpiryRisk.days_to_expiry <= horizon
    )
    if fid is not None:
        q = q.where(ExpiryRisk.facility_id == fid)
    if medicine_id is not None:
        q = q.where(ExpiryRisk.medicine_id == medicine_id)
    rows = list(ctx.session.scalars(q.order_by(ExpiryRisk.value_at_risk_inr.desc(), ExpiryRisk.id)))
    items = [
        {
            "expiry_id": r.id,
            "facility": ctx.fac(r.facility_id),
            "medicine": ctx.med(r.medicine_id),
            "expiry_date": r.expiry_date.isoformat(),
            "days_to_expiry": int(r.days_to_expiry),
            "units_at_risk": int(r.units_at_risk),
            "unit_word": ctx.units(r.medicine_id, r.units_at_risk),
            "value_at_risk": fmt_inr(r.value_at_risk_inr),
            "action": r.action,
        }
        for r in rows[:limit]
    ]
    return {
        "items": items,
        "total": len(rows),
        "horizon_days": horizon,
        "query": {"facility": ctx.fac(fid), "medicine": ctx.med(medicine_id)},
        "units_at_risk": int(sum(r.units_at_risk for r in rows)),
        "value_at_risk": fmt_inr(sum(float(r.value_at_risk_inr) for r in rows)),
    }


def explain(ctx: ToolContext, subject_type: str, subject_id: int | str) -> dict[str, Any]:
    """Template explanation (facts -> words) of a risk / proposal / expiry row, within the caller's scope."""
    try:
        out = get_explanation(
            ctx.session, subject_type, subject_id, lang=ctx.lang, scope_facility_id=ctx.scope, allow_llm=False
        )
    except SubjectNotFound:
        return {"found": False, "subject_type": subject_type, "items": [], "total": 0}
    return {
        "found": True,
        "subject_type": subject_type,
        "subject_id": out["subject_id"],
        "headline": out["headline"],
        "text": out["text"],
        "drivers": [
            {"label": d.get("label"), "value": d.get("value_text") or d.get("value")} for d in out.get("drivers") or []
        ][:6],
        "actions": [a.get("label") or a.get("text") for a in out.get("recommended_actions") or []][:4],
        "facts": out.get("facts"),
        "items": [1],
        "total": 1,
    }


def procurement_summary(
    ctx: ToolContext, budget_inr: float | None = None, facility_id: int | None = None, limit: int = 5
) -> dict[str, Any]:
    """Max-min purchase suggestions re-filled against a budget (V -> E -> D, then ABC). Read-only."""
    from app.engines import procurement as proc

    fid, denied = _pin(ctx, facility_id)
    if denied:
        return _denied("scope", requested_facility=ctx.fac(facility_id))
    res = proc.suggestions_with_budget(ctx.session, budget_inr, facility_id=fid)
    pairs = res["items"]
    open_pairs = [(s, ok) for s, ok in pairs if s.status == "SUGGESTED"]
    unfunded = [s for s, ok in open_pairs if not ok]
    items = [
        {
            "suggestion_id": s.id,
            "facility": ctx.fac(s.facility_id),
            "medicine": ctx.med(s.medicine_id),
            "qty": int(s.qty),
            "unit_word": ctx.units(s.medicine_id, s.qty),
            "packs": int(s.packs),
            "value": fmt_inr(s.value_inr),
            "priority": int(s.priority),
            "risk_level": s.risk_level,
            "budget_ok": bool(ok),
        }
        for s, ok in open_pairs[:limit]
    ]
    return {
        "items": items,
        "total": len(open_pairs),
        "budget": fmt_inr(res["budget_inr"]),
        "total_required": fmt_inr(res["total_required_inr"]),
        "funded": fmt_inr(res["funded_inr"]),
        "unfunded": fmt_inr(res["unfunded_inr"]),
        "n_unfunded": len(unfunded),
        "query": {"facility": ctx.fac(fid)},
        "n_funded": len(open_pairs) - len(unfunded),
    }


def district_briefing(ctx: ToolContext) -> dict[str, Any]:
    """Top-5 briefing (same facts as explanations). Needs briefing:read (pharmacists get a facility summary)."""
    if ctx.user is not None and not has_permission(ctx.user, "briefing:read"):
        return _denied("permission")
    out = build_briefing(ctx.session, lang=ctx.lang, scope_facility_id=ctx.scope, allow_llm=False)
    items = [
        {
            "rank": i["rank"],
            "severity": i["severity"],
            "title": i["title"],
            "text": i["text"],
            "facility": i.get("facility"),
            "medicine": i.get("medicine"),
            "action": i.get("action"),
        }
        for i in out.get("items") or []
    ]
    return {"headline": out.get("headline"), "items": items, "total": len(items), "sim_date": out.get("sim_date")}


TOOLS: dict[str, Callable[..., dict[str, Any]]] = {
    "search_medicine": search_medicine,
    "get_risk": get_risk,
    "list_proposals": list_proposals,
    "nearest_availability": nearest_availability,
    "expiry_at_risk": expiry_at_risk,
    "explain": explain,
    "procurement_summary": procurement_summary,
    "district_briefing": district_briefing,
}


def call(ctx: ToolContext, name: str, **args: Any) -> dict[str, Any]:
    """Run a tool, record {name, args, n_results, ms} and keep its output for the numeric guard."""
    fn = TOOLS[name]
    clean = {k: v for k, v in args.items() if v is not None}
    t0 = time.perf_counter()
    try:
        out = fn(ctx, **clean)
    except TypeError as exc:  # bad arguments (LLM path): report, never crash
        out = {"error": f"bad arguments: {exc}", "items": [], "total": 0}
    ms = round((time.perf_counter() - t0) * 1000, 1)
    ctx.calls.append(
        {
            "name": name,
            "args": clean,
            "n_results": int(out.get("total", len(out.get("items", [])))),
            "ms": ms,
            **({"denied": out["denied"]} if out.get("denied") else {}),
        }
    )
    ctx.outputs.append({"tool": name, "args": clean, "output": out})
    return out


# JSON-schema declarations for the optional LLM function-calling path (same tools, same scope).
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "search_medicine",
        "description": "Look up medicines in the catalogue by name, code or label.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    },
    {
        "name": "get_risk",
        "description": "Stock-out risk rows (latest engine run), optionally filtered.",
        "parameters": {
            "type": "object",
            "properties": {
                "facility_id": {"type": "integer"},
                "medicine_id": {"type": "integer"},
                "level": {"type": "string", "enum": list(LEVELS)},
                "horizon_days": {"type": "integer"},
            },
        },
    },
    {
        "name": "list_proposals",
        "description": "Transfer proposals between facilities.",
        "parameters": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "medicine_id": {"type": "integer"},
                "facility_id": {"type": "integer"},
                "from_facility_id": {"type": "integer"},
                "to_facility_id": {"type": "integer"},
            },
        },
    },
    {
        "name": "nearest_availability",
        "description": "Facilities with shareable stock of a medicine, nearest first.",
        "parameters": {
            "type": "object",
            "properties": {"medicine_id": {"type": "integer"}, "near_facility_id": {"type": "integer"}},
            "required": ["medicine_id"],
        },
    },
    {
        "name": "expiry_at_risk",
        "description": "Batches expected to expire unused within a horizon (days).",
        "parameters": {
            "type": "object",
            "properties": {
                "facility_id": {"type": "integer"},
                "horizon_days": {"type": "integer"},
                "medicine_id": {"type": "integer"},
            },
        },
    },
    {
        "name": "explain",
        "description": "Why a risk, proposal or expiry row exists (template explanation).",
        "parameters": {
            "type": "object",
            "properties": {
                "subject_type": {"type": "string", "enum": ["risk", "proposal", "expiry"]},
                "subject_id": {"type": "integer"},
            },
            "required": ["subject_type", "subject_id"],
        },
    },
    {
        "name": "procurement_summary",
        "description": "Purchase suggestions funded within a budget (INR).",
        "parameters": {"type": "object", "properties": {"budget_inr": {"type": "number"}}},
    },
    {
        "name": "district_briefing",
        "description": "Top-5 priorities for the district today.",
        "parameters": {"type": "object", "properties": {}},
    },
]

__all__ = ["TOOLS", "TOOL_SCHEMAS", "ToolContext", "call", "fmt_int"]
