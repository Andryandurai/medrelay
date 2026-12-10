"""Copilot service: answer one question (rules planner, numeric guard, optional LLM rewrite, CopilotLog row)
and the suggested questions per role. Re-exported by the package."""

from __future__ import annotations

import logging
import time
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import CopilotLog, User
from app.engines.copilot import llm as copilot_llm
from app.engines.copilot import tools
from app.engines.copilot.answer import answer, phrase
from app.engines.copilot.nlu import Catalogue, parse
from app.engines.explain import numeric_guard

log = logging.getLogger("medrelay.copilot")
MAX_QUESTION_CHARS = 500


def _norm_lang(lang: str | None) -> str:
    return "ta" if (lang or "").lower().startswith("ta") else "en"


def ask(
    session: Session,
    user: User | None,
    question: str,
    lang: str = "en",
    log_question: bool = True,
    allow_llm: bool = True,
) -> dict[str, Any]:
    """Answer one question for this user: rules planner, numeric guard, optional guarded LLM rewrite, and a
    CopilotLog row. Returns the CopilotAnswer dict (docs/engines/copilot.md).
    """
    t0 = time.perf_counter()
    lang = _norm_lang(lang)
    question = (question or "").strip()[:MAX_QUESTION_CHARS]
    cat = Catalogue.from_session(session)
    p = parse(question, cat, lang)
    ctx = tools.ToolContext(session, user, lang)
    a = answer(ctx, p, cat)
    text = a.text()
    method = "RULES"
    verdict = numeric_guard.check(text, copilot_llm.guard_facts(ctx))
    if not verdict.ok:  # a template bug: never show an unsupported number
        log.error("copilot rules text failed the numeric guard (%s) for intent %s", verdict.unknown, p.intent)
        text = phrase(lang, "help")
        verdict = numeric_guard.check(text, {})
    llm_info: dict[str, Any] = {"attempted": False}
    if allow_llm and copilot_llm.llm_enabled() and p.intent not in ("clinical", "help"):
        llm_text, llm_info = copilot_llm.guarded_answer(ctx, p, cat, question, lang)
        if llm_text:
            text, method = llm_text, "LLM"
            verdict = numeric_guard.check(text, copilot_llm.guard_facts(ctx))
    out = {
        "question": question,
        "lang": lang,
        "intent": p.intent,
        "confidence": p.confidence,
        "alternatives": [
            {"intent": k, "score": round(v, 2)}
            for k, v in sorted(p.scores.items(), key=lambda kv: -kv[1])
            if v > 0 and k != p.intent
        ][:2],
        "entities": p.entities_out(cat),
        "method": method,
        "text": text,
        "cards": a.cards,
        "tools_used": ctx.calls,
        "suggestions": a.suggestions,
        "guard": {"ok": verdict.ok, "numbers": verdict.numbers, "unknown": verdict.unknown},
        "llm": llm_info,
        "sim_date": ctx.sim_date.isoformat(),
        "run_id": ctx.run_id,
        "data": "SIMULATED",
        "ms": round((time.perf_counter() - t0) * 1000, 1),
    }
    if log_question:
        session.add(
            CopilotLog(
                user_id=user.id if user is not None else None,
                question=question,
                lang=lang,
                intent=p.intent,
                method=method,
                tools=ctx.calls,
                answer={
                    "text": text,
                    "n_cards": len(a.cards),
                    "confidence": p.confidence,
                    "entities": out["entities"],
                    "guard_ok": verdict.ok,
                },
            )
        )
        session.flush()
    return out


EXAMPLES: dict[str, dict[str, list[str]]] = {
    "en": {
        "ADMIN": [
            "What should I focus on today?",
            "Which medicines are critical this week?",
            "Show pending transfers",
            "What should we buy with a budget of 2 lakh?",
        ],
        "OFFICER": [
            "What should I focus on today?",
            "Show pending transfers for Medicine X",
            "Where can Facility A get Medicine X?",
            "What should we buy with a budget of 2 lakh?",
        ],
        "PHARMACIST": [
            "Which of my medicines are critical?",
            "Where can I get Medicine X?",
            "What expires at my facility in the next 30 days?",
            "Why is Medicine X critical here?",
        ],
        "WAREHOUSE": [
            "Show approved transfers",
            "Which medicines are critical this week?",
            "What expires in the next 30 days?",
            "What should I focus on today?",
        ],
        "AUDITOR": [
            "What should I focus on today?",
            "Show approved transfers",
            "Which medicines are critical this week?",
            "What expires in the next 30 days?",
        ],
    },
    "ta": {
        "ADMIN": [
            "இன்று எதில் கவனம் செலுத்த வேண்டும்?",
            "இந்த வாரம் எந்த மருந்துகள் நெருக்கடியில் உள்ளன?",
            "நிலுவையில் உள்ள இடமாற்றங்களைக் காட்டு",
            "2 லட்சம் பட்ஜெட்டில் என்ன வாங்க வேண்டும்?",
        ],
        "OFFICER": [
            "இன்று எதில் கவனம் செலுத்த வேண்டும்?",
            "மருந்து X இடமாற்ற முன்மொழிவுகள்",
            "வசதி A க்கு மருந்து X எங்கே கிடைக்கும்?",
            "2 லட்சம் பட்ஜெட்டில் என்ன வாங்க வேண்டும்?",
        ],
        "PHARMACIST": [
            "எனது மையத்தில் எந்த மருந்துகள் அபாயத்தில் உள்ளன?",
            "மருந்து X எனக்கு எங்கே கிடைக்கும்?",
            "அடுத்த 30 நாட்களில் எவை காலாவதியாகும்?",
            "மருந்து X ஏன் அபாயத்தில் உள்ளது?",
        ],
        "WAREHOUSE": [
            "ஒப்புதல் அளிக்கப்பட்ட இடமாற்றங்கள்",
            "இந்த வாரம் எந்த மருந்துகள் நெருக்கடியில் உள்ளன?",
            "அடுத்த 30 நாட்களில் எவை காலாவதியாகும்?",
            "இன்று எதில் கவனம் செலுத்த வேண்டும்?",
        ],
        "AUDITOR": [
            "இன்று எதில் கவனம் செலுத்த வேண்டும்?",
            "ஒப்புதல் அளிக்கப்பட்ட இடமாற்றங்கள்",
            "இந்த வாரம் எந்த மருந்துகள் நெருக்கடியில் உள்ளன?",
            "அடுத்த 30 நாட்களில் எவை காலாவதியாகும்?",
        ],
    },
}


def examples(session: Session, user: User | None, lang: str = "en") -> dict[str, Any]:
    """Static examples per role plus data-driven ones from the caller's own most urgent risks."""
    lang = _norm_lang(lang)
    role = user.role if user is not None else "OFFICER"
    ctx = tools.ToolContext(session, user, lang)
    dynamic: list[str] = []
    for r in tools.get_risk(ctx, limit=2).get("items", []):
        med, fac = r["medicine"]["name"], r["facility"]["name"]
        if ctx.scope is not None:
            dynamic.append(phrase(lang, "s_where_me", med=med))
        else:
            dynamic.append(phrase(lang, "s_where", fac=fac, med=med))
        dynamic.append(phrase(lang, "s_why", med=med, fac=fac, level=r["level_word"]))
    return {
        "role": role,
        "lang": lang,
        "examples": EXAMPLES[lang].get(role, EXAMPLES[lang]["OFFICER"]),
        "from_your_data": dynamic[:4],
        "by_role": EXAMPLES[lang],
    }
