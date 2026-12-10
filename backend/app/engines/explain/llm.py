"""Optional Gemini rewrite of a template text, always behind the numeric guard.

Only used when settings.gemini_api_key is set, never inside the pipeline, ~8 s timeout.
Only the facts (simulated, no personal data: no user names, emails or ids) and the template text
are sent. Any error, timeout or guard rejection returns None -> caller keeps the template text.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.engines.explain import numeric_guard

log = logging.getLogger("medrelay.explain.llm")

PROMPT_VERSION = "v1_rewrite"
PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / f"{PROMPT_VERSION}.txt"
TIMEOUT_S = 8.0
LANG_NAMES = {"en": "English", "ta": "Tamil", "hi": "Hindi"}
_PRIVATE_KEYS = {
    "user",
    "user_id",
    "user_name",
    "email",
    "created_by",
    "approved_by",
    "created_by_name",
    "approved_by_name",
}

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="medrelay-llm")


def llm_enabled() -> bool:
    """True when a Gemini API key is configured (tests patch this function)."""
    return get_settings().llm_enabled


def _strip_private(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_private(v) for k, v in obj.items() if k not in _PRIVATE_KEYS}
    if isinstance(obj, list):
        return [_strip_private(v) for v in obj]
    return obj


def build_prompt(text: str, facts: dict[str, Any], lang: str) -> str:
    """Rewrite prompt: the template text and the facts (private keys removed, at most 6,000 characters)."""
    tmpl = PROMPT_PATH.read_text(encoding="utf-8")
    facts_json = json.dumps(_strip_private(facts), ensure_ascii=False, default=str)[:6000]
    return (
        tmpl.replace("{language}", LANG_NAMES.get(lang, "English"))
        .replace("{facts}", facts_json)
        .replace("{text}", text)
    )


def call_llm(prompt: str) -> str | None:
    """One Gemini call (google-genai SDK). Separate function so tests can monkeypatch it."""
    s = get_settings()
    if not s.gemini_api_key:
        return None
    from google import genai  # local import: optional dependency path
    from google.genai import types

    # HTTP-level timeout too, so a hung request does not keep a pool thread busy forever.
    client = genai.Client(api_key=s.gemini_api_key, http_options=types.HttpOptions(timeout=int(TIMEOUT_S * 1000)))
    resp = client.models.generate_content(model=s.gemini_model, contents=prompt)
    return (getattr(resp, "text", None) or "").strip() or None


def rewrite(text: str, facts: dict[str, Any], lang: str = "en", timeout_s: float | None = None) -> str | None:
    """Guarded rewrite. Returns the LLM text only if the numeric guard accepts it, else None."""
    if not text or not llm_enabled():
        return None
    timeout_s = TIMEOUT_S if timeout_s is None else timeout_s
    try:
        fut = _pool.submit(call_llm, build_prompt(text, facts, lang))
        out = fut.result(timeout=timeout_s)
    except FutureTimeout:
        log.warning("LLM rewrite timed out after %.1fs; using template", timeout_s)
        return None
    except Exception as exc:  # noqa: BLE001 - any SDK/network error -> template
        log.warning("LLM rewrite failed (%s); using template", type(exc).__name__)
        return None
    if not out:
        return None
    out = " ".join(out.split())
    # Allowed numbers: the facts plus the template text itself (built from the same facts).
    verdict = numeric_guard.check(out, {"facts": facts, "template": text})
    if not verdict.ok:
        log.info("numeric guard rejected LLM text (unknown numbers: %s)", verdict.unknown)
        return None
    return out
