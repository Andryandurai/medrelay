"""Explanations: facts -> Jinja2 template -> optional Gemini rewrite behind a numeric guard.

Public API:
    run_step(ctx)                       pipeline step "explain" (templates only, never the LLM)
    get_explanation(session, subject_type, subject_id, lang, scope_facility_id)  -> ExplanationOut
    build_briefing(session, lang, scope_facility_id)                             -> BriefingOut
"""

from app.engines.explain.facts import SubjectNotFound

# _LLM_TRIED is not public (the (facts hash, lang) pairs the LLM was already tried for): it is importable here
# only so tests can clear it. Patch it on app.engines.explain.service, where it is looked up.
from app.engines.explain.service import _LLM_TRIED as _LLM_TRIED
from app.engines.explain.service import build_briefing, facts_hash, get_explanation, run_step

__all__ = ["SubjectNotFound", "build_briefing", "facts_hash", "get_explanation", "run_step"]
