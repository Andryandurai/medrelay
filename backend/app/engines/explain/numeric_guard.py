"""Numeric guard: an LLM text is accepted only if every number in it appears in the facts.

Numbers are extracted from free text in English, Tamil or Hindi:
  1,234 / 1,23,456 (Indian grouping) / 1.5 / 12% / INR 500 / Rs. 500 / ₹1,23,456 / -12% (sign ignored)
  Tamil and Devanagari digits (௧௨ -> 12, १२ -> 12), digits glued to Tamil letters (120ல்),
  scale words (1.2 lakh -> 120000, 3 crore, 12 thousand, 2k), bare scale words ("a thousand", "lakhs"),
  English number words incl. compounds ("twenty-five" -> 25), Tamil and Hindi number words (பத்து, दस),
  superscript digits and vulgar fractions (½).
Comparison is normalised: Decimal value equality (4.30 == 4.3, 1,23,456 == 123456).
Allowed numbers = every number value in the facts (plus 0/1/2-decimal roundings of floats) and every
number found inside fact strings (formatted texts such as "₹1,23,456", names, dates, check details).
Identifier fields (id, *_id, *_ids, code, facts_hash) are NOT allowed sources.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

# Tamil special numerals ten / hundred / thousand (not decimal digits).
_SPECIAL_NUMERALS = {"௰": " 10 ", "௱": " 100 ", "௲": " 1000 "}

_TOKEN_RE = re.compile(r"[0-9](?:[0-9,]*[0-9])?(?:\.[0-9]+)?")
_WESTERN_GROUPS = re.compile(r"^[0-9]{1,3}(?:,[0-9]{3})+$")
_INDIAN_GROUPS = re.compile(r"^[0-9]{1,2}(?:,[0-9]{2})*,[0-9]{3}$")

_SCALES: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"^\s*(?:hundreds?|நூறு|सौ)(?![a-z])", re.IGNORECASE), 100),
    (re.compile(r"^\s*(?:thousand|ஆயிரம்|हज़ार|हजार)", re.IGNORECASE), 1_000),
    (re.compile(r"^\s*k(?![a-z])", re.IGNORECASE), 1_000),
    (re.compile(r"^\s*(?:lakhs?|lacs?|லட்சம்|இலட்சம்|लाख)", re.IGNORECASE), 100_000),
    (re.compile(r"^\s*(?:million|mn(?![a-z]))", re.IGNORECASE), 1_000_000),
    (re.compile(r"^\s*(?:crores?|கோடி|करोड़|करोड)", re.IGNORECASE), 10_000_000),
    (re.compile(r"^\s*(?:billion|bn(?![a-z]))", re.IGNORECASE), 1_000_000_000),
]

# Number words. "one" / Tamil "ஒரு" / Hindi "एक" are excluded: too common as an article or pronoun.
_UNITS_EN = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
_TENS_EN = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
_WORDS = {
    **{k: v for k, v in _UNITS_EN.items() if k != "one"},
    **_TENS_EN,
    "zero": 0,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "dozen": 12,
    # Tamil
    "இரண்டு": 2,
    "மூன்று": 3,
    "நான்கு": 4,
    "ஐந்து": 5,
    "ஆறு": 6,
    "ஏழு": 7,
    "எட்டு": 8,
    "ஒன்பது": 9,
    "பத்து": 10,
    "இருபது": 20,
    "முப்பது": 30,
    "நாற்பது": 40,
    "ஐம்பது": 50,
    "அறுபது": 60,
    "எழுபது": 70,
    "எண்பது": 80,
    "தொண்ணூறு": 90,
    # Hindi
    "दो": 2,
    "तीन": 3,
    "चार": 4,
    "पांच": 5,
    "पाँच": 5,
    "छह": 6,
    "छः": 6,
    "सात": 7,
    "आठ": 8,
    "नौ": 9,
    "दस": 10,
    "बीस": 20,
    "पच्चीस": 25,
    "तीस": 30,
    "चालीस": 40,
    "पचास": 50,
    "साठ": 60,
    "सत्तर": 70,
    "अस्सी": 80,
    "नब्बे": 90,
}
# Scale words written without digits ("a thousand", "lakhs of rupees") count as numbers too.
_SCALE_WORDS = {
    "hundred": 100,
    "hundreds": 100,
    "thousand": 1_000,
    "thousands": 1_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "lac": 100_000,
    "lacs": 100_000,
    "million": 1_000_000,
    "millions": 1_000_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
    "billion": 1_000_000_000,
    "நூறு": 100,
    "ஆயிரம்": 1_000,
    "லட்சம்": 100_000,
    "இலட்சம்": 100_000,
    "கோடி": 10_000_000,
    "सौ": 100,
    "हज़ार": 1_000,
    "हजार": 1_000,
    "लाख": 100_000,
    "करोड़": 10_000_000,
    "करोड": 10_000_000,
}
# Word boundaries that also work for Tamil/Devanagari (combining marks are not \w in Python's re).
_LB, _RB = r"(?<![\w஀-௿ऀ-ॿ])", r"(?![\w஀-௿ऀ-ॿ])"
_ALT = "|".join(re.escape(w) for w in sorted({*_WORDS, *_SCALE_WORDS}, key=len, reverse=True))
_WORD_RE = re.compile(_LB + "(" + _ALT + ")" + _RB, re.IGNORECASE)
_COMPOUND_RE = re.compile(_LB + "(" + "|".join(_TENS_EN) + r")[\s-]+(" + "|".join(_UNITS_EN) + ")" + _RB, re.IGNORECASE)
_GAP_RE = re.compile(r"^[\s-]*(?:and[\s-]+)?$", re.IGNORECASE)

_ID_KEYS = {"id", "code", "facts_hash"}


def _ascii_digits(text: str) -> str:
    """Map every Unicode decimal digit (Tamil, Devanagari, full-width, ...) to ASCII 0-9."""
    out: list[str] = []
    for ch in text:
        if ch in _SPECIAL_NUMERALS:
            out.append(_SPECIAL_NUMERALS[ch])
        elif ch.isdigit() and not ("0" <= ch <= "9"):
            try:
                out.append(str(unicodedata.decimal(ch)))
            except (TypeError, ValueError):
                d = unicodedata.digit(ch, None)  # superscripts / circled digits
                out.append(str(d) if d is not None else " ")
        elif ch.isnumeric() and not ("0" <= ch <= "9"):  # vulgar fractions (½), Roman numerals, CJK numerals ...
            n = unicodedata.numeric(ch, None)
            out.append(f" {Decimal(str(n)).normalize():f} " if n is not None else " ")
        else:
            out.append(ch)
    return "".join(out)


def _dec(s: str) -> Decimal | None:
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    return abs(d) if d.is_finite() else None


def extract_numbers(text: str | None) -> list[Decimal]:
    """Every number written in `text` (absolute values, normalised as Decimal)."""
    if not text:
        return []
    s = _ascii_digits(str(text))
    found: list[Decimal] = []
    for m in _TOKEN_RE.finditer(s):
        tok = m.group(0)
        int_part, _, frac = tok.partition(".")
        if "," in int_part and not (_WESTERN_GROUPS.match(int_part) or _INDIAN_GROUPS.match(int_part)):
            pieces = [p for p in int_part.split(",") if p]
            values = [_dec(p) for p in pieces[:-1]] + [_dec(pieces[-1] + ("." + frac if frac else ""))]
        else:
            values = [_dec(int_part.replace(",", "") + ("." + frac if frac else ""))]
        rest = s[m.end() : m.end() + 16]
        for pat, mult in _SCALES:
            if pat.match(rest) and values and values[-1] is not None:
                values[-1] = values[-1] * mult
                break
        found.extend(v for v in values if v is not None)
    found.extend(_word_numbers(s))
    return found


def _word_numbers(s: str) -> list[Decimal]:
    """Numbers written in words: "ten", "twenty-five", "a thousand", "two lakh", Tamil/Hindi words."""
    spans: list[tuple[int, int, int, bool]] = []  # start, end, value, is_scale
    taken: set[int] = set()
    for m in _COMPOUND_RE.finditer(s):
        spans.append((m.start(), m.end(), _TENS_EN[m.group(1).lower()] + _UNITS_EN[m.group(2).lower()], False))
        taken.update(range(m.start(), m.end()))
    for m in _WORD_RE.finditer(s):
        if m.start() in taken:
            continue
        w = m.group(1).lower()
        if w in _SCALE_WORDS:
            spans.append((m.start(), m.end(), _SCALE_WORDS[w], True))
        else:
            spans.append((m.start(), m.end(), _WORDS[w], False))
    spans.sort()
    out: list[Decimal] = []
    prev_end = -1
    for start, end, value, is_scale in spans:
        before = s[:start].rstrip()
        if is_scale and before[-1:].isdigit():
            prev_end = end  # "12 thousand": already scaled by the digit path
            continue
        if is_scale and out and prev_end >= 0 and _GAP_RE.match(s[prev_end:start]):
            out[-1] = out[-1] * value  # "two lakh" -> 200000
        else:
            out.append(Decimal(value))
        prev_end = end
    return out


def _is_id_key(key: object) -> bool:
    return isinstance(key, str) and (key in _ID_KEYS or key.endswith("_id") or key.endswith("_ids"))


def _number_variants(v: int | float) -> Iterable[Decimal]:
    if isinstance(v, float):
        if not math.isfinite(v):
            return []
        base = Decimal(repr(v))
        out = [abs(base)]
        for nd in (1, 2):
            out.append(abs(base.quantize(Decimal(1).scaleb(-nd), rounding=ROUND_HALF_UP)))
        if abs(v) >= 1:
            out.append(abs(base.quantize(Decimal(1), rounding=ROUND_HALF_UP)))
        return out
    return [abs(Decimal(v))]


def allowed_numbers(facts: Any) -> set[Decimal]:
    """All numbers a faithful text may use: values and numbers inside strings of the facts."""
    out: set[Decimal] = set()

    def walk(obj: Any, key: object = None) -> None:
        if _is_id_key(key) or obj is None or isinstance(obj, bool):
            return
        if isinstance(obj, int | float):
            out.update(_number_variants(obj))
        elif isinstance(obj, str):
            out.update(extract_numbers(obj))
        elif isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, k)
        elif isinstance(obj, list | tuple | set):
            for v in obj:
                walk(v, key)

    walk(facts)
    return out


def _show(d: Decimal) -> str:
    return format(d.normalize(), "f") if d == d.to_integral_value() else str(d.normalize())


@dataclass
class GuardResult:
    """Numeric-guard verdict: accepted or not, the numbers found and those missing from the facts."""

    ok: bool
    numbers: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)


def check(text: str | None, facts: Any) -> GuardResult:
    """Accept `text` only if every number in it appears in `facts` (normalised comparison)."""
    allowed = allowed_numbers(facts)
    nums = extract_numbers(text)
    unknown = [n for n in nums if n not in allowed]
    return GuardResult(ok=not unknown, numbers=[_show(n) for n in nums], unknown=[_show(n) for n in unknown])
