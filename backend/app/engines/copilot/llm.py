"""Optional LLM path: Gemini function calling over the SAME read-only tools, behind the numeric guard.

Used only when settings.gemini_api_key is set and the question is not clinical. The model sees the question
(emails / phone numbers redacted), a list of facility and medicine ids with their simulated names, and the
tool results (which never contain user names, emails or ids). Tools run with the caller's RBAC scope, so
the model cannot read outside it. The final text is accepted only if every number in it appears in a tool
output (numeric_guard); otherwise, on any error or timeout, the caller keeps the deterministic rules text.

The conversation loop talks to a small Driver interface so tests can replace Gemini with a scripted fake.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any, Protocol

from app.core.config import get_settings
from app.engines.copilot import tools
from app.engines.copilot.nlu import Catalogue, Parse, parse
from app.engines.explain import numeric_guard

log = logging.getLogger("medrelay.copilot.llm")

PROMPT_VERSION = "copilot_v1"
MAX_ROUNDS = 4
MAX_CALLS = 6
TIMEOUT_S = 15.0
LANG_NAMES = {"en": "English", "ta": "Tamil"}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?\d[\d -]{8,}\d)(?!\d)")

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="medrelay-copilot-llm")


def llm_enabled() -> bool:
    """True when a Gemini API key is configured (tests patch this function)."""
    return get_settings().llm_enabled


def redact(text: str) -> str:
    """The text with phone numbers and email addresses replaced by placeholders."""
    return _PHONE.sub("[number removed]", _EMAIL.sub("[email removed]", text or ""))


def system_prompt(cat: Catalogue, lang: str, p: Parse) -> str:
    """LLM system prompt: the rules, the reply language, facility and medicine ids, the parser's entities."""
    facs = "; ".join(f"{f['id']}={f['name']}" + (f" (Facility {f['label']})" if f.get("label") else "")
                     for f in cat.facilities.values())
    meds = "; ".join(f"{m['id']}={m['generic_name']} {m['strength']}" + (f" (Medicine {m['label']})"
                                                                         if m.get("label") else "")
                     for m in cat.medicines.values())
    hints = json.dumps(p.entities_out(cat), ensure_ascii=False, default=str)[:1500]
    return (
        f"[{PROMPT_VERSION}] You are the MedRelay supply copilot for a SIMULATED district medicine network. "
        "Answer only from tool results; call tools to get data. Never give clinical advice (dosing, diagnosis, "
        "treatment, substitution). Never invent medicines, facilities or numbers: every number you write must "
        "appear in a tool result. Do not mention ids. "
        f"Reply in {LANG_NAMES.get(lang, 'English')} in at most 4 short sentences.\n"
        f"Facilities (id=name): {facs}\nMedicines (id=name): {meds}\nEntities detected by the rules parser: {hints}"
    )


class Driver(Protocol):
    """One tool-calling LLM conversation: start it with a question, then send the tool results back."""
    def start(self, system: str, question: str) -> dict[str, Any]: ...

    def send_results(self, results: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]: ...


class GeminiDriver:
    """google-genai function calling with automatic calling disabled (we execute the tools ourselves)."""

    def __init__(self) -> None:
        from google import genai
        from google.genai import types

        s = get_settings()
        self.types = types
        self.model = s.gemini_model
        self.client = genai.Client(api_key=s.gemini_api_key, http_options=types.HttpOptions(timeout=10_000))
        decls = [types.FunctionDeclaration(name=d["name"], description=d["description"], parameters=d["parameters"])
                 for d in tools.TOOL_SCHEMAS]
        self.config: Any = None
        self.decls = decls
        self.contents: list[Any] = []

    def _turn(self) -> dict[str, Any]:
        resp = self.client.models.generate_content(model=self.model, contents=self.contents, config=self.config)
        calls = list(resp.function_calls or [])
        if calls:
            self.contents.append((resp.candidates or [])[0].content)  # function calls imply a candidate
            return {"calls": [{"name": c.name, "args": dict(c.args or {})} for c in calls]}
        return {"text": (resp.text or "").strip()}

    def start(self, system: str, question: str) -> dict[str, Any]:
        t = self.types
        self.config = t.GenerateContentConfig(
            system_instruction=system, temperature=0.0, tools=[t.Tool(function_declarations=self.decls)],
            automatic_function_calling=t.AutomaticFunctionCallingConfig(disable=True))
        self.contents = [t.Content(role="user", parts=[t.Part.from_text(text=question)])]
        return self._turn()

    def send_results(self, results: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
        t = self.types
        parts = [t.Part.from_function_response(name=name, response={"result": out}) for name, out in results]
        self.contents.append(t.Content(role="user", parts=parts))
        return self._turn()


def make_driver() -> Driver:
    """Factory (tests monkeypatch this with a scripted driver)."""
    return GeminiDriver()


def _coerce_args(name: str, args: dict[str, Any]) -> dict[str, Any]:
    schema = next((d for d in tools.TOOL_SCHEMAS if d["name"] == name), None)
    props = (schema or {}).get("parameters", {}).get("properties", {})
    out: dict[str, Any] = {}
    for k, v in (args or {}).items():
        if k not in props or v is None:
            continue
        typ = props[k].get("type")
        try:
            out[k] = int(v) if typ == "integer" else float(v) if typ == "number" else str(v)
        except (TypeError, ValueError):
            continue
    return out


def _for_model(out: dict[str, Any]) -> dict[str, Any]:
    """Tool output as sent to the model: drop bulky explanation facts (the text already carries them)."""
    return {k: v for k, v in out.items() if k != "facts"}


def _timed(fn: Callable[..., dict[str, Any]], *args: Any, deadline: float) -> dict[str, Any]:
    """Run one model call in the worker pool with the remaining time budget (DB work stays on this thread)."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise FutureTimeout()
    return _pool.submit(fn, *args).result(timeout=remaining)


def converse(ctx: tools.ToolContext, p: Parse, cat: Catalogue, question: str, lang: str,
             driver_factory: Callable[[], Driver] | None = None, timeout_s: float | None = None) -> str | None:
    """Run the function-calling loop; returns the model's final text (unguarded) or None.

    Only the model calls run in the worker pool (each bounded by the remaining budget); the tools run on
    the caller's thread, so the SQLAlchemy session is never used from two threads."""
    deadline = time.monotonic() + (TIMEOUT_S if timeout_s is None else timeout_s)
    driver = (driver_factory or make_driver)()
    turn = _timed(driver.start, system_prompt(cat, lang, p), redact(question), deadline=deadline)
    n_calls = 0
    for _ in range(MAX_ROUNDS):
        calls = turn.get("calls") or []
        if not calls:
            text = (turn.get("text") or "").strip()
            return " ".join(text.split()) or None
        results = []
        for c in calls:
            name = c.get("name")
            if name not in tools.TOOLS or n_calls >= MAX_CALLS:
                results.append((str(name), {"error": "unknown tool or call limit reached"}))
                continue
            n_calls += 1
            out = tools.call(ctx, name, **_coerce_args(name, c.get("args") or {}))
            results.append((name, _for_model(out)))
        turn = _timed(driver.send_results, results, deadline=deadline)
    return None


def guarded_answer(ctx: tools.ToolContext, p: Parse, cat: Catalogue, question: str, lang: str,
                   timeout_s: float | None = None) -> tuple[str | None, dict[str, Any]]:
    """(accepted text or None, info). Never raises."""
    info: dict[str, Any] = {"attempted": True}
    try:
        text = converse(ctx, p, cat, question, lang, timeout_s=timeout_s)
    except FutureTimeout:
        info["error"] = "timeout"
        return None, info
    except Exception as exc:  # noqa: BLE001 - any SDK/network error -> rules text
        info["error"] = type(exc).__name__
        log.warning("copilot LLM failed (%s); using rules answer", type(exc).__name__)
        return None, info
    if not text:
        info["error"] = "empty"
        return None, info
    # output-side clinical check: the input check only sees the question, and a paraphrase it misses (or an
    # injected instruction) could make the model write dosing / treatment advice whose numbers pass the guard
    if parse(text, cat, lang).clinical:
        info["error"] = "clinical"
        log.info("copilot LLM text looked clinical; using rules answer")
        return None, info
    verdict = numeric_guard.check(text, guard_facts(ctx))
    info["guard"] = {"ok": verdict.ok, "unknown": verdict.unknown}
    if not verdict.ok:
        log.info("copilot numeric guard rejected LLM text (unknown numbers: %s)", verdict.unknown)
        return None, info
    return text, info


def guard_facts(ctx: tools.ToolContext) -> dict[str, Any]:
    """Allowed numbers = every tool output of this question (and nothing else)."""
    return {"tools": [o["output"] for o in ctx.outputs]}
