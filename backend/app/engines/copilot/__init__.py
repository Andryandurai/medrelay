"""AI decision copilot: natural-language questions answered only through read-only tools.

Public API
    ask(session, user, question, lang="en", log_question=True) -> CopilotAnswer dict (docs/engines/copilot.md)
    examples(session, user, lang="en")                          -> suggested questions per role

Flow: deterministic NLU (nlu.parse) -> clinical refusal or rules planner (answer.answer) calling read-only
tools scoped by RBAC (tools.py) -> numeric guard over the text (every number must come from a tool output)
-> optional Gemini function-calling rewrite (llm.py, only with an API key, guarded the same way)
-> CopilotLog row (the only database write).
"""

from app.engines.copilot.service import MAX_QUESTION_CHARS, ask, examples

__all__ = ["MAX_QUESTION_CHARS", "ask", "examples"]
