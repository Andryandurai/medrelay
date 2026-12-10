"""Number formatting + Jinja2 templates (EN / TA / HI) for explanations, briefing items and alerts.

Formatting is the single source of truth for every number shown in text: integers with Indian
grouping, 1 decimal for days and rates, whole percentages, INR as ₹ with Indian grouping.
facts.py stores these formatted strings next to the raw values so the numeric guard can match them.
"""

from __future__ import annotations

import logging
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from jinja2 import ChainableUndefined, Environment, FileSystemLoader, TemplateNotFound

log = logging.getLogger("medrelay.explain")

LANGS = ("en", "ta", "hi")
TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
TEMPLATE_VERSION = "t1"

# ------------------------------------------------------------------ number formatting


def _round(v: float | int, nd: int = 0) -> Decimal:
    q = Decimal(1).scaleb(-nd) if nd else Decimal(1)
    return Decimal(repr(float(v)) if isinstance(v, float) else int(v)).quantize(q, rounding=ROUND_HALF_UP)


def indian_group(n: int) -> str:
    """1234567 -> '12,34,567' (Indian digit grouping)."""
    s = str(abs(int(n)))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups) + "," + tail
    return ("-" if int(n) < 0 else "") + s


def fmt_int(v: float | int) -> str:
    """A number rounded to an integer, with Indian digit grouping (1,23,456)."""
    return indian_group(int(_round(v)))


def fmt_dec(v: float | int, nd: int = 1) -> str:
    """A number with nd decimals and Indian grouping of the whole part."""
    d = _round(v, nd)
    whole = int(d)
    frac = format(abs(d - whole), f".{nd}f")[1:] if nd else ""
    sign = "-" if d < 0 and whole == 0 else ""
    return sign + indian_group(whole) + frac


def fmt_dec2(v: float | int) -> str:
    """fmt_dec with 2 decimals."""
    return fmt_dec(v, 2)


def fmt_pct(p: float) -> str:
    """Probability 0..1 -> '62%'."""
    return f"{int(_round(float(p) * 100))}%"


def fmt_signed_pct(x: float) -> str:
    """Percentage change -> '+38%' / '-12%' / '0%'."""
    n = int(_round(x))
    return f"+{n}%" if n > 0 else f"{n}%"


def fmt_plain_pct(x: float) -> str:
    """A value already in percent -> '12%'."""
    return f"{int(_round(x))}%"


def fmt_inr(v: float | int) -> str:
    """An amount in rupees, rounded: the ₹ sign and Indian digit grouping."""
    n = int(_round(v))
    return ("-₹" if n < 0 else "₹") + indian_group(abs(n))


FORMATTERS = {
    "int": fmt_int,
    "dec": fmt_dec,
    "dec2": fmt_dec2,
    "pct": fmt_pct,
    "spct": fmt_signed_pct,
    "ppct": fmt_plain_pct,
    "inr": fmt_inr,
}

# ------------------------------------------------------------------ localisation

LEVEL_WORDS = {
    "en": {"CRITICAL": "critical", "HIGH": "high", "MEDIUM": "medium", "LOW": "low", "INFO": "info"},
    "ta": {"CRITICAL": "மிக அதிக", "HIGH": "அதிக", "MEDIUM": "நடுத்தர", "LOW": "குறைந்த", "INFO": "தகவல்"},
    "hi": {"CRITICAL": "अति गंभीर", "HIGH": "उच्च", "MEDIUM": "मध्यम", "LOW": "कम", "INFO": "सूचना"},
}

# unit -> (singular, plural); unknown units fall back to the English word.
UNIT_WORDS = {
    "ta": {
        "tablet": "மாத்திரை",
        "capsule": "கேப்சூல்",
        "vial": "குப்பி",
        "sachet": "பொட்டலம்",
        "bottle": "பாட்டில்",
        "tube": "குழாய்",
        "ampoule": "ஆம்பியூல்",
        "injection": "ஊசி",
        "unit": "அலகு",
        "pack": "பொதி",
        "strip": "அட்டை",
        "kit": "தொகுப்பு",
        "dose": "டோஸ்",
    },
    "hi": {
        "tablet": "गोली",
        "capsule": "कैप्सूल",
        "vial": "वायल",
        "sachet": "पाउच",
        "bottle": "बोतल",
        "tube": "ट्यूब",
        "ampoule": "एम्प्यूल",
        "injection": "इंजेक्शन",
        "unit": "इकाई",
        "pack": "पैक",
        "strip": "पत्ता",
        "kit": "किट",
        "dose": "खुराक",
    },
}

VED_WORDS = {
    "en": {"V": "vital", "E": "essential", "D": "desirable"},
    "ta": {"V": "உயிர் காக்கும்", "E": "அத்தியாவசிய", "D": "விரும்பத்தக்க"},
    "hi": {"V": "जीवन रक्षक", "E": "आवश्यक", "D": "वांछनीय"},
}

# Driver labels by key and unit words for driver values.
DRIVER_LABELS = {
    "ta": {
        "days_of_cover": "கையிருப்பு நாட்கள்",
        "p_stockout_7d": "7 நாளில் தீர்ந்துபோகும் வாய்ப்பு",
        "days_p50": "தீர்ந்துபோக (நடு மதிப்பு)",
        "lead_time": "மறுவிநியோக நேரம்",
        "trend": "தேவைப் போக்கு",
        "seasonal": "பருவ காரணி",
        "spike": "திடீர் தேவை உயர்வு",
        "incoming": "வரவிருக்கும் சரக்கு",
        "transfer": "முன்மொழிந்த இடமாற்றம்",
        "ved": "VED வகை",
        "donor_surplus": "அருகில் பகிரக்கூடியது",
        "receiver_level": "பெறுநர் அபாயம்",
        "receiver_cover": "பெறுநர் கையிருப்பு நாட்கள்",
        "waste_avoided": "தவிர்க்கப்படும் வீண்",
        "travel": "பயண நேரம்",
        "checks": "சரிபார்ப்புகள்",
        "batch_expiry": "தொகுதி காலாவதி",
        "days_to_expiry": "காலாவதி வரை நாட்கள்",
        "units_at_risk": "அபாயத்தில் உள்ள அலகுகள்",
        "value_at_risk": "அபாயத்தில் உள்ள மதிப்பு",
        "expected_use": "காலாவதிக்கு முன் பயன்பாடு",
        "position": "எதிர்பார்க்கும் இருப்பு நிலை",
        "reorder_point": "மறு ஆர்டர் நிலை (Min)",
        "safety_stock": "பாதுகாப்பு இருப்பு",
        "budget": "நிதி",
        "low_confidence": "தரவு நம்பகத்தன்மை",
    },
    "hi": {
        "days_of_cover": "स्टॉक कितने दिन चलेगा",
        "p_stockout_7d": "7 दिन में स्टॉक खत्म होने की संभावना",
        "days_p50": "स्टॉक खत्म होने तक (मध्य)",
        "lead_time": "आपूर्ति समय",
        "trend": "मांग का रुझान",
        "seasonal": "मौसमी कारक",
        "spike": "मांग में अचानक वृद्धि",
        "incoming": "आने वाला स्टॉक",
        "transfer": "प्रस्तावित स्थानांतरण",
        "ved": "VED वर्ग",
        "donor_surplus": "पास में साझा योग्य",
        "receiver_level": "प्राप्तकर्ता का जोखिम",
        "receiver_cover": "प्राप्तकर्ता के स्टॉक दिन",
        "waste_avoided": "बचाई गई बर्बादी",
        "travel": "यात्रा समय",
        "checks": "जांच",
        "batch_expiry": "बैच समाप्ति",
        "days_to_expiry": "समाप्ति तक दिन",
        "units_at_risk": "जोखिम में इकाइयां",
        "value_at_risk": "जोखिम में मूल्य",
        "expected_use": "समाप्ति से पहले उपयोग",
        "position": "अनुमानित स्टॉक स्थिति",
        "reorder_point": "पुनः ऑर्डर स्तर (Min)",
        "safety_stock": "सुरक्षा स्टॉक",
        "budget": "बजट",
        "low_confidence": "डेटा विश्वसनीयता",
    },
}

VALUE_UNIT_WORDS = {
    "ta": {
        "days": "நாள்",
        "minutes": "நிமிடம்",
        "km": "கி.மீ",
        "yes": "ஆம்",
        "no": "இல்லை",
        "ok": "சரி",
        "over": "மீறுகிறது",
        "low": "குறைவு",
    },
    "hi": {
        "days": "दिन",
        "minutes": "मिनट",
        "km": "कि.मी.",
        "yes": "हां",
        "no": "नहीं",
        "ok": "ठीक",
        "over": "अधिक",
        "low": "कम",
    },
    "en": {
        "days": "days",
        "minutes": "min",
        "km": "km",
        "yes": "yes",
        "no": "no",
        "ok": "within budget",
        "over": "over budget",
        "low": "low",
    },
}

ACTION_LABELS = {
    "en": {
        "OPEN_PROPOSAL": "Review the proposed transfer",
        "OPEN_RISK": "Open the stock-out risk",
        "OPEN_EXPIRY": "Open the expiry details",
        "OPEN_PROCUREMENT": "Review the purchase suggestion",
        "FIND_STOCK": "Find nearby stock",
        "OPEN_FORECAST": "Open the forecast",
    },
    "ta": {
        "OPEN_PROPOSAL": "முன்மொழிந்த இடமாற்றத்தைப் பார்க்கவும்",
        "OPEN_RISK": "தீர்ந்துபோகும் அபாயத்தைத் திறக்கவும்",
        "OPEN_EXPIRY": "காலாவதி விவரங்களைத் திறக்கவும்",
        "OPEN_PROCUREMENT": "கொள்முதல் பரிந்துரையைப் பார்க்கவும்",
        "FIND_STOCK": "அருகிலுள்ள இருப்பைத் தேடவும்",
        "OPEN_FORECAST": "முன்கணிப்பைத் திறக்கவும்",
    },
    "hi": {
        "OPEN_PROPOSAL": "प्रस्तावित स्थानांतरण देखें",
        "OPEN_RISK": "स्टॉक-खत्म जोखिम खोलें",
        "OPEN_EXPIRY": "समाप्ति विवरण खोलें",
        "OPEN_PROCUREMENT": "खरीद सुझाव देखें",
        "FIND_STOCK": "पास का स्टॉक खोजें",
        "OPEN_FORECAST": "पूर्वानुमान खोलें",
    },
}


GROUP_WORDS = {
    "en": {
        "fever": "fever",
        "diarrhoea": "diarrhoea",
        "chronic": "chronic-care",
        "maternal": "maternal-care",
        "symptomatic": "symptom-relief",
        "general": "general",
        "emergency": "emergency",
        "supportive": "supportive-care",
        "insulin": "insulin",
        "respiratory": "respiratory",
    },
    "ta": {
        "fever": "காய்ச்சல்",
        "diarrhoea": "வயிற்றுப்போக்கு",
        "chronic": "நீண்டகால நோய்",
        "maternal": "தாய்மை நல",
        "symptomatic": "அறிகுறி நிவாரண",
        "general": "பொது",
        "emergency": "அவசர",
        "supportive": "ஆதரவு",
        "insulin": "இன்சுலின்",
        "respiratory": "சுவாச",
    },
    "hi": {
        "fever": "बुखार",
        "diarrhoea": "दस्त",
        "chronic": "दीर्घकालिक रोग",
        "maternal": "मातृ स्वास्थ्य",
        "symptomatic": "लक्षण राहत",
        "general": "सामान्य",
        "emergency": "आपातकालीन",
        "supportive": "सहायक",
        "insulin": "इंसुलिन",
        "respiratory": "श्वसन",
    },
}


def group_word(group: str | None, lang: str = "en") -> str:
    """Display word of a therapeutic group in the language (the key itself when unknown)."""
    g = (group or "general").lower()
    return GROUP_WORDS.get(norm_lang(lang), {}).get(g, g.replace("_", " "))


def norm_lang(lang: str | None) -> str:
    """A supported language code (en when missing or unknown)."""
    lang = (lang or "en").lower()
    return lang if lang in LANGS else "en"


def plural_en(word: str, n: float | int | None = 2) -> str:
    """The English word, pluralised unless n is 1."""
    if n is not None and abs(float(n)) == 1:
        return word
    w = word or "unit"
    if w.endswith(("s", "x", "ch", "sh")):
        return w + "es" if not w.endswith("s") else w
    if w.endswith("y") and len(w) > 1 and w[-2] not in "aeiou":
        return w[:-1] + "ies"
    return w + "s"


def unit_word(unit: str | None, lang: str, n: float | int | None = 2) -> str:
    """Display word of a stock unit: in English singular or plural by n, otherwise the translated word."""
    u = (unit or "unit").lower()
    if lang == "en":
        return plural_en(u, n)
    return UNIT_WORDS.get(lang, {}).get(u, plural_en(u, n))


def level_word(level: str | None, lang: str) -> str:
    """Display word of a risk level in the language."""
    return LEVEL_WORDS[norm_lang(lang)].get(level or "", (level or "").lower())


def ved_word(ved: str | None, lang: str) -> str:
    """Display word of a VED class in the language."""
    return VED_WORDS[norm_lang(lang)].get(ved or "", ved or "")


def localize_drivers(drivers: list[dict[str, Any]] | None, lang: str) -> list[dict[str, Any]]:
    """API shape {key,label,value,tone}; label and unit words translated for TA/HI."""
    lang = norm_lang(lang)
    out = []
    for d in drivers or []:
        label = DRIVER_LABELS.get(lang, {}).get(d.get("key", ""), d.get("label", ""))
        value = d.get("value", "")
        num, unit = d.get("num"), d.get("unit")
        if num is not None:
            if unit in ("days", "minutes", "km"):
                value = f"{num} {VALUE_UNIT_WORDS[lang][unit]}"
            elif unit == "med_unit":
                value = f"{num} {unit_word(d.get('med_unit'), lang, 2)}"
            elif unit == "level":
                value = level_word(num, lang)
            elif unit == "ved":
                value = ved_word(num, lang)
            elif unit == "word":
                value = VALUE_UNIT_WORDS[lang].get(num, num)
            else:
                value = str(num)
        out.append({"key": d.get("key"), "label": label, "value": value, "tone": d.get("tone", "neutral")})
    return out


def localize_actions(actions: list[dict[str, Any]] | None, lang: str) -> list[dict[str, Any]]:
    """Recommended actions with their labels in the language."""
    lang = norm_lang(lang)
    out = []
    for a in actions or []:
        label = a.get("label", "") if lang == "en" else ACTION_LABELS[lang].get(a.get("type", ""), a.get("label", ""))
        out.append({"type": a.get("type"), "label": label, "target_id": a.get("target_id")})
    return out


# ------------------------------------------------------------------ Jinja2

_env = Environment(
    loader=FileSystemLoader(str(TEMPLATE_DIR)),
    # Plain-text output (never HTML): React escapes on display and the PDFs escape via pdf._esc, so
    # HTML-escaping here would corrupt text such as "A & B" -> "A &amp; B".
    autoescape=False,  # plain text by design (see above)  # nosec B701
    undefined=ChainableUndefined,
    trim_blocks=False,  # keep newlines between sentences; clean() collapses whitespace
    lstrip_blocks=True,
    finalize=lambda x: "" if x is None else x,
)
_env.globals.update(
    unit_word=unit_word, level_word=level_word, ved_word=ved_word, plural_en=plural_en, group_word=group_word
)


def clean(text: str | None) -> str:
    """Text with runs of whitespace collapsed to single spaces."""
    return " ".join(str(text or "").split())


def template_context(facts: dict[str, Any] | None, lang: str) -> dict[str, Any]:
    """`c` passed to every macro: f = facts, t = formatted texts, v = raw values, plus helpers."""
    facts = facts or {}
    values = facts.get("values") or {}
    t = {k: (x or {}).get("text") for k, x in values.items()}
    v = {k: (x or {}).get("value") for k, x in values.items()}
    med = facts.get("medicine") or {}
    return {
        "f": facts,
        "t": t,
        "v": v,
        "lang": lang,
        "flags": facts.get("flags") or {},
        "med": med,
        "fac": facts.get("facility") or {},
        "unit_s": unit_word(med.get("unit"), lang, 1),
        "units": unit_word(med.get("unit"), lang, 2),
        "level": level_word(facts.get("level"), lang),
    }


def _module(name: str, lang: str) -> Any:
    lang = norm_lang(lang)
    try:
        return _env.get_template(f"{lang}/{name}.j2").module
    except TemplateNotFound:
        if lang != "en":
            return _module(name, "en")
        raise


def render(subject_type: str, facts: dict[str, Any] | None, lang: str = "en") -> tuple[str, str]:
    """(headline, text) for one subject. Never raises: falls back to a generic sentence."""
    lang = norm_lang(lang)
    c = template_context(facts, lang)
    if not (facts or {}).get("values"):
        # No numbers to explain (facts builder failed / empty facts): TA and HI templates would otherwise
        # render half-empty sentences silently (missing values become ""), so use the generic text.
        g = _module("generic", lang)
        return clean(g.headline(c)), clean(g.body(c))
    try:
        mod = _module(subject_type, lang)
        headline, body = clean(mod.headline(c)), clean(mod.body(c))
    except Exception:  # explanations must never break the page (logged with the traceback)
        log.exception("template render failed for %s/%s", lang, subject_type)
        headline, body = "", ""
    if not headline or not body:
        g = _module("generic", lang)
        headline = headline or clean(g.headline(c))
        body = body or clean(g.body(c))
    return headline, body


def render_macro(template: str, macro: str, c: dict[str, Any], lang: str) -> str:
    """Call one macro of a template (used by the briefing). Never raises."""
    try:
        return clean(getattr(_module(template, lang), macro)(c))
    except Exception:  # never raises: logged, then the English template is tried
        log.exception("macro %s.%s failed (%s)", template, macro, lang)
        if lang != "en":
            return render_macro(template, macro, c, "en")
        return ""
