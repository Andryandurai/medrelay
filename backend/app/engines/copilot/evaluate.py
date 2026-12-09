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
    out: set[tuple[str, str]] = set()
    for k, v in (ent or {}).items():
        vals = v if isinstance(v, list | tuple) else [v]
        for x in vals:
            if k == "budget_inr":
                x = int(float(x))
            out.add((k, str(x)))
    return out


def evaluate(cat: Catalogue, cases: list[dict[str, Any]]) -> dict[str, Any]:
    tp = fp = fn = 0
    correct = 0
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
            failures.append({"q": c["q"], "lang": lang, "expected": c["intent"], "got": p.intent,
                             "missing": sorted(gold - pred), "extra": sorted(pred - gold)})

    def prf(t: int, f_p: int, f_n: int) -> dict[str, float]:
        prec = t / (t + f_p) if t + f_p else 1.0
        rec = t / (t + f_n) if t + f_n else 1.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        return {"precision": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3)}

    n = len(cases)
    return {
        "n": n, "intent_accuracy": round(correct / n, 3) if n else 0.0,
        "entity": {**prf(tp, fp, fn), "tp": tp, "fp": fp, "fn": fn},
        "by_lang": {lang: {"n": c["n"], "intent_accuracy": round(c["intent_ok"] / c["n"], 3),
                           **prf(c["tp"], c["fp"], c["fn"])} for lang, c in sorted(per_lang.items())},
        "by_entity_type": {t: prf(c["tp"], c["fp"], c["fn"]) | {"support": c["tp"] + c["fn"]}
                           for t, c in sorted(per_type.items())},
        "confusion": [{"expected": e, "got": g, "count": k} for (e, g), k in confusion.most_common()],
        "failures": failures,
    }
