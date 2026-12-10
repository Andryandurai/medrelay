"""Explanation service: the pipeline step, one explanation on request (template, optional guarded LLM
rewrite, cached per facts hash and language) and the district briefing. Re-exported by the package."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import (
    EngineRun,
    ExpiryRisk,
    Explanation,
    PurchaseSuggestion,
    Signal,
    StockoutRisk,
    TransferProposal,
)
from app.engines.explain import llm
from app.engines.explain.facts import (
    EXPIRY_WINDOW_DAYS,
    LEVEL_ORDER_WITH_INFO,
    SIGNAL_RECENT_DAYS,
    SUBJECT_TYPES,
    FactsContext,
    SubjectNotFound,
    _signal_facility_ids,
    build_facts,
    district_kpis,
    expiry_facts,
    load_subject,
    qty,
    risk_facts,
    subject_facility_ids,
)
from app.engines.explain.render import (
    TEMPLATE_VERSION,
    localize_actions,
    localize_drivers,
    norm_lang,
    render,
    render_macro,
    template_context,
)

if TYPE_CHECKING:
    from app.engines.pipeline import PipelineContext

log = logging.getLogger("medrelay.explain")
TOP_RISKS = 30
TOP_EXPIRY = 20
MAX_PROPOSALS = 200
BRIEFING_ITEMS = 5
KEEP_RUNS = 3

# (facts_hash, lang) pairs whose LLM rewrite was tried and rejected in this process: do not re-call.
_LLM_TRIED: set[tuple[str, str]] = set()


def facts_hash(facts: dict[str, Any]) -> str:
    raw = json.dumps(facts, sort_keys=True, default=str, ensure_ascii=False) + "|" + TEMPLATE_VERSION
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _text_col(lang: str) -> str:
    return f"text_{norm_lang(lang)}"


# ------------------------------------------------------------------ pipeline step


def _risk_order(r: StockoutRisk) -> tuple[int, float, int]:
    return (LEVEL_ORDER_WITH_INFO.get(r.level, 9), -float(r.sort_score or 0.0), r.id)


def run_step(ctx: PipelineContext) -> dict[str, Any]:
    """Template explanations for the top CRITICAL/HIGH risks, PROPOSED proposals and top expiry rows."""
    s: Session = ctx.session
    fctx = FactsContext(s, run_id=ctx.run_id, sim_date=ctx.sim_date, params=ctx.params)
    risks = sorted(
        s.scalars(
            select(StockoutRisk).where(StockoutRisk.run_id == ctx.run_id, StockoutRisk.level.in_(("CRITICAL", "HIGH")))
        ),
        key=_risk_order,
    )[:TOP_RISKS]
    props = list(
        s.scalars(
            select(TransferProposal)
            .where(TransferProposal.status == "PROPOSED")
            .order_by(TransferProposal.id)
            .limit(MAX_PROPOSALS)
        )
    )
    expiries = list(
        s.scalars(
            select(ExpiryRisk)
            .where(ExpiryRisk.run_id == ctx.run_id, ExpiryRisk.units_at_risk > 0)
            .order_by(ExpiryRisk.value_at_risk_inr.desc(), ExpiryRisk.id)
            .limit(TOP_EXPIRY)
        )
    )
    counts = {"risk": 0, "proposal": 0, "expiry": 0}
    errors = 0
    for subject_type, rows in (("risk", risks), ("proposal", props), ("expiry", expiries)):
        for row in rows:
            try:
                facts = build_facts(fctx, subject_type, row)
                _, text_en = render(subject_type, facts, "en")
                _, text_ta = render(subject_type, facts, "ta")
            except Exception:  # one bad row must not fail the step
                log.exception("explain %s %s failed", subject_type, row.id)
                errors += 1
                continue
            s.add(
                Explanation(
                    subject_type=subject_type,
                    subject_id=str(row.id),
                    run_id=ctx.run_id,
                    facts=facts,
                    text_en=text_en,
                    text_ta=text_ta,
                    method="TEMPLATE",
                    facts_hash=facts_hash(facts),
                )
            )
            counts[subject_type] += 1
    s.flush()
    _prune(s)
    return {"explained": counts, "errors": errors, "method": "TEMPLATE"}


def _prune(s: Session) -> None:
    keep = list(s.scalars(select(EngineRun.id).order_by(EngineRun.started_at.desc()).limit(KEEP_RUNS)))
    if keep:
        s.execute(delete(Explanation).where(Explanation.run_id.is_not(None), Explanation.run_id.not_in(keep)))


# ------------------------------------------------------------------ on-demand explanation


def _refs(fctx: FactsContext, ids: list[int]) -> list[dict[str, Any]]:
    from app.api.v1.refs import facility_ref  # shared serializer (plain helper module)

    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for fid in ids:
        if fid in seen or fid not in fctx.facs:
            continue
        seen.add(fid)
        ref = facility_ref(fctx.facs[fid])
        if ref is not None:  # always: the facility exists
            out.append(ref)
    return out


def _cached_llm(s: Session, subject_type: str, subject_id: str, fh: str) -> Explanation | None:
    """The cached LLM rewrite row for these exact facts (template texts are always rendered fresh)."""
    return s.scalars(
        select(Explanation)
        .where(
            Explanation.subject_type == subject_type,
            Explanation.subject_id == subject_id,
            Explanation.facts_hash == fh,
            Explanation.method == "LLM",
        )
        .order_by(Explanation.id.desc())
    ).first()


def _text_with_cache(
    s: Session,
    subject_type: str,
    subject_id: str,
    run_id: str | None,
    facts: dict[str, Any],
    lang: str,
    template_text: str,
    allow_llm: bool,
) -> tuple[str, str]:
    """(text, method). The template is always available; an LLM rewrite is used only when enabled,
    accepted by the numeric guard, and cached by facts_hash (method="LLM" rows) so it is not re-requested."""
    if not allow_llm or not llm.llm_enabled():
        return template_text, "TEMPLATE"
    fh = facts_hash(facts)
    col = _text_col(lang)
    row = _cached_llm(s, subject_type, subject_id, fh)
    cached = getattr(row, col) if row is not None else None
    if cached:
        return cached, "LLM"
    if (fh, lang) in _LLM_TRIED:
        return template_text, "TEMPLATE"
    out = llm.rewrite(template_text, facts, lang)
    if not out or out == template_text:
        _LLM_TRIED.add((fh, lang))
        return template_text, "TEMPLATE"
    try:
        if row is None:
            row = Explanation(
                subject_type=subject_type,
                subject_id=subject_id,
                run_id=run_id,
                facts=facts,
                text_en="",
                method="LLM",
                facts_hash=fh,
            )
            s.add(row)
        setattr(row, col, out)
        s.flush()
    except Exception:  # caching is best effort
        log.exception("explanation cache write failed")
        s.rollback()
        _LLM_TRIED.add((fh, lang))
    return out, "LLM"


def get_explanation(
    session: Session,
    subject_type: str,
    subject_id: Any,
    lang: str = "en",
    scope_facility_id: int | None = None,
    allow_llm: bool = True,
) -> dict[str, Any]:
    """ExplanationOut for one subject. Raises SubjectNotFound (unknown or outside the scope)."""
    lang = norm_lang(lang)
    if subject_type not in SUBJECT_TYPES:
        raise SubjectNotFound(f"Unknown subject type {subject_type}")
    row = load_subject(session, subject_type, subject_id)
    if scope_facility_id is not None and scope_facility_id not in subject_facility_ids(subject_type, row):
        raise SubjectNotFound(f"Unknown {subject_type} {subject_id}")
    fctx = FactsContext(session)
    try:
        facts = build_facts(fctx, subject_type, row)
    except Exception:  # never error: fall back to an empty-facts template
        log.exception("facts for %s %s failed", subject_type, subject_id)
        facts = {
            "subject_type": subject_type,
            "subject_id": str(row.id),
            "run_id": fctx.run_id,
            "sim_date": fctx.sim_date.isoformat(),
            "data": "SIMULATED",
            "values": {},
            "drivers": [],
            "recommended_actions": [],
            "affected_facility_ids": sorted(subject_facility_ids(subject_type, row)),
        }
    headline, template_text = render(subject_type, facts, lang)
    text, method = _text_with_cache(
        session, subject_type, str(row.id), facts.get("run_id"), facts, lang, template_text, allow_llm
    )
    return {
        "subject_type": subject_type,
        "subject_id": str(row.id),
        "run_id": facts.get("run_id"),
        "lang": lang,
        "text": text,
        "method": method,
        "headline": headline,
        "drivers": localize_drivers(facts.get("drivers"), lang),
        "affected_facilities": _refs(fctx, list(facts.get("affected_facility_ids") or [])),
        "recommended_actions": localize_actions(facts.get("recommended_actions"), lang),
        "facts": facts,
    }


# ------------------------------------------------------------------ daily briefing

_EXPIRY_HIGH_DAYS = 7


def _briefing_candidates(fctx: FactsContext, scope: int | None) -> list[dict[str, Any]]:
    s, run_id = fctx.session, fctx.run_id
    cands: list[dict[str, Any]] = []
    rq = select(StockoutRisk).where(StockoutRisk.run_id == run_id, StockoutRisk.level.in_(("CRITICAL", "HIGH")))
    if scope is not None:
        rq = rq.where(StockoutRisk.facility_id == scope)
    for r in sorted(s.scalars(rq), key=_risk_order)[:BRIEFING_ITEMS]:
        f = risk_facts(fctx, r)
        tr = f.get("transfer")
        act = (
            {"type": "OPEN_PROPOSAL", "id": str(tr["proposal_id"]), "key": "OPEN_PROPOSAL"}
            if tr
            else {"type": "OPEN_RISK", "id": str(r.id), "key": "OPEN_RISK"}
        )
        cands.append(
            {
                "kind": "risk",
                "severity": r.level,
                "score": float(r.sort_score or 0),
                "facts": f,
                "facility_id": r.facility_id,
                "medicine_id": r.medicine_id,
                "action": act,
            }
        )
    eq = select(ExpiryRisk).where(
        ExpiryRisk.run_id == run_id, ExpiryRisk.units_at_risk > 0, ExpiryRisk.days_to_expiry <= EXPIRY_WINDOW_DAYS
    )
    if scope is not None:
        eq = eq.where(ExpiryRisk.facility_id == scope)
    for e in s.scalars(eq.order_by(ExpiryRisk.value_at_risk_inr.desc(), ExpiryRisk.id).limit(2)):
        f = expiry_facts(fctx, e)
        br = f.get("best_receiver") or {}
        act = (
            {"type": "OPEN_PROPOSAL", "id": str(br["proposal_id"]), "key": "OPEN_PROPOSAL"}
            if br.get("proposal_id") is not None
            else {"type": "OPEN_EXPIRY", "id": str(e.id), "key": "OPEN_EXPIRY"}
        )
        sev = "HIGH" if e.days_to_expiry <= _EXPIRY_HIGH_DAYS else "MEDIUM"
        cands.append(
            {
                "kind": "expiry",
                "severity": sev,
                "score": float(e.value_at_risk_inr or 0),
                "facts": f,
                "facility_id": e.facility_id,
                "medicine_id": e.medicine_id,
                "action": act,
            }
        )
    lo = fctx.sim_date - timedelta(days=SIGNAL_RECENT_DAYS)
    outbreaks = list(
        s.scalars(
            select(Signal)
            .where(Signal.run_id == run_id, Signal.kind == "OUTBREAK", Signal.date >= lo)
            .order_by(Signal.score.desc(), Signal.id)
        )
    )
    seen_groups: set[str] = set()
    for sig in outbreaks:
        fids = sorted(_signal_facility_ids(sig))
        if sig.therapeutic_group in seen_groups or (scope is not None and fids and scope not in fids):
            continue
        seen_groups.add(sig.therapeutic_group or "")
        names = [fctx.facs[i].name for i in fids if i in fctx.facs]
        f = {
            "group": sig.therapeutic_group,
            "facility_names": names[:4],
            "data": "SIMULATED",
            "values": {"n_facilities": qty(len(fids) or 1, "facilities")},
        }
        cands.append(
            {
                "kind": "outbreak",
                "severity": "HIGH",
                "score": float(sig.score or 0),
                "facts": f,
                "facility_id": None,
                "medicine_id": None,
                "action": {"type": "OPEN_RISK", "id": None, "key": "OPEN_RISK"},
            }
        )
    sq = select(PurchaseSuggestion).where(PurchaseSuggestion.run_id == run_id)
    if scope is not None:
        sq = sq.where(PurchaseSuggestion.facility_id == scope)
    sugs = list(s.scalars(sq))
    if sugs:
        unfunded = [x for x in sugs if not x.budget_ok]
        f = {
            "data": "SIMULATED",
            "values": {
                "n_suggestions": qty(len(sugs), "suggestions"),
                "total_value": qty(sum(float(x.value_inr or 0) for x in sugs), "INR", "inr"),
                "n_unfunded": qty(len(unfunded), "suggestions"),
            },
        }
        cands.append(
            {
                "kind": "procurement",
                "severity": "MEDIUM" if unfunded else "LOW",
                "score": float(sum(float(x.value_inr or 0) for x in sugs)),
                "facts": f,
                "facility_id": None,
                "medicine_id": None,
                "action": {"type": "OPEN_PROCUREMENT", "id": None, "key": "OPEN_PROCUREMENT"},
            }
        )
    return cands


def _pick(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Up to 5 items: the top 3 risks and the top outbreak signal first, then the most severe of the rest
    (ties prefer expiry/procurement items for variety); finally sorted by severity."""

    def sev(c: dict[str, Any]) -> int:
        return LEVEL_ORDER_WITH_INFO.get(c["severity"], 9)

    risks = [c for c in cands if c["kind"] == "risk"]
    outbreaks = [c for c in cands if c["kind"] == "outbreak"]
    chosen = risks[:3] + outbreaks[:1]
    rest = risks[3:] + outbreaks[1:] + [c for c in cands if c["kind"] in ("expiry", "procurement")]
    rest.sort(key=lambda c: (sev(c), c["kind"] == "risk", -c["score"]))
    chosen = (chosen + rest)[:BRIEFING_ITEMS]
    order = {id(c): i for i, c in enumerate(cands)}
    return sorted(chosen, key=lambda c: (sev(c), order[id(c)]))


_ACTION_LABELS = {
    "en": {
        "OPEN_PROPOSAL": "Review transfer",
        "OPEN_RISK": "Open risk",
        "OPEN_EXPIRY": "Open expiry",
        "OPEN_PROCUREMENT": "Open procurement",
    },
    "ta": {
        "OPEN_PROPOSAL": "இடமாற்றத்தைப் பார்க்கவும்",
        "OPEN_RISK": "அபாயத்தைத் திறக்கவும்",
        "OPEN_EXPIRY": "காலாவதியைத் திறக்கவும்",
        "OPEN_PROCUREMENT": "கொள்முதலைத் திறக்கவும்",
    },
    "hi": {
        "OPEN_PROPOSAL": "स्थानांतरण देखें",
        "OPEN_RISK": "जोखिम खोलें",
        "OPEN_EXPIRY": "समाप्ति खोलें",
        "OPEN_PROCUREMENT": "खरीद खोलें",
    },
}


def build_briefing(
    session: Session, lang: str = "en", scope_facility_id: int | None = None, allow_llm: bool = True
) -> dict[str, Any]:
    """BriefingOut: top 5 risks and actions for the district from the same facts as explanations."""
    from app.api.v1.refs import facility_ref, medicine_ref

    lang = norm_lang(lang)
    fctx = FactsContext(session)
    out: dict[str, Any] = {
        "sim_date": fctx.sim_date.isoformat(),
        "run_id": fctx.run_id,
        "lang": lang,
        "method": "TEMPLATE",
        "headline": "",
        "items": [],
    }
    if fctx.run_id is None:
        out["headline"] = render_macro("briefing", "empty", template_context({}, lang), lang)
        return out
    k = district_kpis(session, fctx.run_id, scope_facility_id)
    head_facts = {
        "data": "SIMULATED",
        "run_id": fctx.run_id,
        "values": {
            "n_critical": qty(k["critical_medicines"], "risks"),
            "n_high": qty(k["high_risks"], "risks"),
            "n_facilities_at_risk": qty(k["facilities_at_risk"], "facilities"),
            "n_pending": qty(k["pending_approvals"], "proposals"),
            "expiry_value_30d": qty(k["expiry_value_30d_inr"], "INR", "inr"),
            "window_30d": qty(EXPIRY_WINDOW_DAYS, "days"),
        },
    }
    template_head = render_macro("briefing", "headline", template_context(head_facts, lang), lang)
    items = []
    for rank, c in enumerate(_pick(_briefing_candidates(fctx, scope_facility_id)), start=1):
        tc = template_context(c["facts"], lang)
        a = c["action"]
        items.append(
            {
                "rank": rank,
                "severity": c["severity"],
                "title": render_macro("briefing", f"{c['kind']}_title", tc, lang),
                "text": render_macro("briefing", f"{c['kind']}_text", tc, lang),
                "facility": facility_ref(fctx.facs.get(c["facility_id"])) if c["facility_id"] else None,
                "medicine": medicine_ref(fctx.meds.get(c["medicine_id"])) if c["medicine_id"] else None,
                "action": {"type": a["type"], "id": a["id"], "label": _ACTION_LABELS[lang][a["key"]]},
            }
        )
    headline, method = template_head, "TEMPLATE"
    if allow_llm and llm.llm_enabled():
        guard_facts = {"headline": head_facts, "items": [i["text"] for i in items]}
        subject_id = f"{fctx.run_id}:{scope_facility_id or 'all'}"[:40]
        headline, method = _text_with_cache(
            session, "briefing", subject_id, fctx.run_id, guard_facts, lang, template_head, True
        )
    out.update(headline=headline, method=method, items=items)
    return out
