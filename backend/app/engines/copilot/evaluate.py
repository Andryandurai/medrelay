"""Evaluation of the copilot NLU on a labelled question set: intent accuracy and entity micro P/R/F1.

A case is {"q": question, "lang": "en"|"ta", "intent": expected intent, "ent": {type: value or [values]}}.
Entities are compared as (type, value) pairs using codes (facility / medicine codes, not database ids):
    facility, medicine, medicine_ambiguous ("CODE1|CODE2" sorted), level, horizon_days, budget_inr, status,
    proposal_id / risk_id / expiry_id.
Micro-averaged over all pairs: P = TP / (TP + FP), R = TP / (TP + FN), F1 = 2PR / (P + R).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from app.engines.copilot.nlu import Catalogue, parse


def gold_pairs(ent: dict[str, Any]) -> set[tuple[str, str]]:
    """The (slot, value) pairs of a labelled case's expected entities, normalised for comparison."""
    out: set[tuple[str, str]] = set()
    for k, v in (ent or {}).items():
        vals = v if isinstance(v, list | tuple) else [v]
        for x in vals:
            if k == "budget_inr":
                x = int(float(x))
            out.add((k, str(x)))
    return out


def evaluate(cat: Catalogue, cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Score the parser on labelled cases: intent accuracy (top-1, top-2) and entity precision / recall."""
    tp = fp = fn = 0
    correct = top2 = 0
    per_lang: dict[str, Counter[str]] = defaultdict(Counter)
    per_type: dict[str, Counter[str]] = defaultdict(Counter)
    confusion: Counter[tuple[str, str]] = Counter()
    failures: list[dict[str, Any]] = []
    for c in cases:
        p = parse(c["q"], cat, c.get("lang", "en"))
        pred = p.entity_pairs(cat)
        gold = gold_pairs(c.get("ent", {}))
        ok_intent = p.intent == c["intent"]
        correct += ok_intent
        ranked = [k for k, v in sorted(p.scores.items(), key=lambda kv: -kv[1]) if v > 0 and k != p.intent]
        top2 += ok_intent or (bool(ranked) and ranked[0] == c["intent"])
        lang = c.get("lang", "en")
        per_lang[lang]["n"] += 1
        per_lang[lang]["intent_ok"] += ok_intent
        tp_c, fp_c, fn_c = len(pred & gold), len(pred - gold), len(gold - pred)
        tp, fp, fn = tp + tp_c, fp + fp_c, fn + fn_c
        per_lang[lang]["tp"] += tp_c
        per_lang[lang]["fp"] += fp_c
        per_lang[lang]["fn"] += fn_c
        for t, _ in pred & gold:
            per_type[t]["tp"] += 1
        for t, _ in pred - gold:
            per_type[t]["fp"] += 1
        for t, _ in gold - pred:
            per_type[t]["fn"] += 1
        if not ok_intent:
            confusion[(c["intent"], p.intent)] += 1
        if not ok_intent or fp_c or fn_c:
            failures.append(
                {
                    "q": c["q"],
                    "lang": lang,
                    "expected": c["intent"],
                    "got": p.intent,
                    "missing": sorted(gold - pred),
                    "extra": sorted(pred - gold),
                }
            )

    def prf(t: int, f_p: int, f_n: int) -> dict[str, float]:
        prec = t / (t + f_p) if t + f_p else 1.0
        rec = t / (t + f_n) if t + f_n else 1.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        return {"precision": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3)}

    n = len(cases)
    return {
        "n": n,
        "intent_accuracy": round(correct / n, 3) if n else 0.0,
        "intent_top2_accuracy": round(top2 / n, 3) if n else 0.0,
        "entity": {**prf(tp, fp, fn), "tp": tp, "fp": fp, "fn": fn},
        "by_lang": {
            lang: {"n": c["n"], "intent_accuracy": round(c["intent_ok"] / c["n"], 3), **prf(c["tp"], c["fp"], c["fn"])}
            for lang, c in sorted(per_lang.items())
        },
        "by_entity_type": {
            t: prf(c["tp"], c["fp"], c["fn"]) | {"support": c["tp"] + c["fn"]} for t, c in sorted(per_type.items())
        },
        "confusion": [{"expected": e, "got": g, "count": k} for (e, g), k in confusion.most_common()],
        "failures": failures,
    }


# Primary read-only tool expected for each intent (end-to-end routing check).
INTENT_TOOL = {
    "availability": "nearest_availability",
    "risk": "get_risk",
    "proposals": "list_proposals",
    "expiry": "expiry_at_risk",
    "procurement": "procurement_summary",
    "briefing": "district_briefing",
    "explain": "explain",
    "search_medicine": "search_medicine",
}
_FAC_ARGS = ("facility_id", "near_facility_id", "from_facility_id", "to_facility_id")


def evaluate_end_to_end(session: Any, user: Any, cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Run the full copilot (rules path) on each case and check tool routing and argument grounding.

    routing:   the expected tool for the GOLD intent was called (a clarifying question counts as correct when
               the gold marks the medicine as ambiguous; clinical questions must call no tool at all).
    grounding: every gold facility / medicine appears as an id in some tool call's arguments (cases answered
               with a clarifying question fetch no data by design and are not counted).
    guard:     the numeric guard accepted the final text.
    """
    from app.engines import copilot  # local import: avoids a cycle at package import

    cat = Catalogue.from_session(session)
    fac_ids = {f["code"]: fid for fid, f in cat.facilities.items()}
    med_ids = {m["code"]: mid for mid, m in cat.medicines.items()}
    routed = grounded = guard_ok = n_route = n_ground = 0
    misses: list[dict[str, Any]] = []
    for c in cases:
        out = copilot.ask(session, user, c["q"], lang=c.get("lang", "en"), log_question=False, allow_llm=False)
        names = [t["name"] for t in out["tools_used"]]
        guard_ok += bool(out["guard"]["ok"])
        ent = c.get("ent", {})
        if c["intent"] == "clinical":
            ok = names == []
        elif c["intent"] in INTENT_TOOL:
            ok = INTENT_TOOL[c["intent"]] in names or (
                "medicine_ambiguous" in ent and bool(out["entities"]["ambiguous"])
            )
        else:
            ok = True
        n_route += 1
        routed += ok
        args = [t["args"] for t in out["tools_used"]]
        used_f = {a.get(k) for a in args for k in _FAC_ARGS}
        used_m = {a.get("medicine_id") for a in args} | {i for a in args for i in a.get("medicine_ids", [])}
        want_f = {fac_ids[x] for x in _as_list(ent.get("facility"))}
        want_m = {med_ids[x] for x in _as_list(ent.get("medicine"))}
        clarified = bool(out["entities"]["ambiguous"]) and "medicine_ambiguous" in ent
        if c["intent"] != "clinical" and not clarified and (want_f or want_m):
            n_ground += 1
            g = want_f <= used_f and want_m <= used_m
            grounded += g
        else:
            g = True
        if not ok or not g:
            misses.append({"q": c["q"], "intent": c["intent"], "tools": names, "routed": ok, "grounded": g})
    return {
        "n": len(cases),
        "routing_accuracy": round(routed / n_route, 3) if n_route else 1.0,
        "grounding_accuracy": round(grounded / n_ground, 3) if n_ground else 1.0,
        "n_grounding": n_ground,
        "guard_ok": guard_ok,
        "misses": misses,
    }


def _as_list(v: Any) -> list[Any]:
    if v is None:
        return []
    return list(v) if isinstance(v, list | tuple) else [v]
