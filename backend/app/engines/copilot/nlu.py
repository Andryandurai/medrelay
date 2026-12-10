"""Deterministic NLU for the copilot: intent scoring + fuzzy entity extraction (no API key needed).

Pipeline for one question
1. normalise: Unicode NFC, case-fold, unify dashes/quotes; tokenise into Latin/digit/Tamil runs.
2. labels:    "Facility A" / "Medicine X" (+ Tamil context words, bare upper-case X/Y/Z, "at B").
3. aliases:   every facility/medicine alias from the DATABASE (names, place names, codes, type words,
              synonyms, Tamil transliterations) is matched against token windows of the same length:
                exact tokens / joined form (CHC-01 == chc01)          -> 1.00 x alias weight
                fuzzy per token: phonetic key (ph->f, y->i, c->k/s, doubled letters collapsed), then
                optimal-string-alignment (Damerau) distance d <= max_edits(len) -> 1 - d/len
                Tamil: prefix match for agglutinated case suffixes (மெட்ஃபார்மினுக்கு -> மெட்ஃபார்மின்)
              Candidates are resolved greedily (score, then span length) into non-overlapping mentions.
4. ambiguity: a name shared by several products ("paracetamol") is narrowed by dosage-form cues
              (syrup/tablet/...) and strength numbers in the question; if several remain it is reported
              as ambiguous and the answer asks a clarifying question.
5. slots:     risk level, horizon (time phrases, EN/TA), budget (₹ / lakh / crore), proposal status, ids.
6. intent:    weighted cue scores per intent + entity priors; clinical questions are detected first and
              refused; ties are broken by specificity; confidence = top / (top + runner-up).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Facility, Medicine
from app.engines.copilot import lexicon
from app.engines.explain.numeric_guard import extract_numbers

TOKEN_RE = re.compile(r"[0-9a-z஀-௿]+")
_TAMIL_RE = re.compile(r"[஀-௿]")
MIN_SCORE = 0.75
SHORT_ALIAS = 5  # single-word aliases up to this many letters (phonetic key) get no edit-distance matching


# ------------------------------------------------------------------ text utilities


def normalise(text: str) -> str:
    """NFC, case-folded text with typographic quotes and dashes made plain and zero-width joiners removed."""
    s = unicodedata.normalize("NFC", text or "").casefold()
    s = s.replace("’", "'").replace("‘", "'").replace("–", "-").replace("—", "-").replace("‌", "").replace("‍", "")
    return re.sub(r"\s+", " ", s).strip()


@dataclass(frozen=True)
class Token:
    """One token of the normalised question, with its character span."""

    text: str
    start: int
    end: int


def tokenize(norm: str) -> list[Token]:
    """Tokens of a normalised question, with their character spans."""
    return [Token(m.group(0), m.start(), m.end()) for m in TOKEN_RE.finditer(norm)]


def is_tamil(s: str) -> bool:
    """True when the text contains Tamil script."""
    return bool(_TAMIL_RE.search(s))


def phonetic(s: str) -> str:
    """Light phonetic key for Latin drug/place names (amoxycillin ~ amoxicillin, metphormin ~ metformin)."""
    if is_tamil(s) or s.isdigit():
        return s
    k = s.replace("ph", "f").replace("th", "t").replace("ck", "k").replace("x", "ks").replace("y", "i")
    k = re.sub(r"c(?=[eiy])", "s", k).replace("c", "k").replace("z", "s").replace("q", "k")
    return re.sub(r"(.)\1+", r"\1", k)


def osa_distance(a: str, b: str) -> int:
    """Optimal string alignment (restricted Damerau-Levenshtein) distance."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if not la or not lb:
        return la or lb
    prev2: list[int] = []
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                v = min(v, prev2[j - 2] + 1)
            cur[j] = v
        prev2, prev = prev, cur
    return prev[lb]


def max_edits(n: int) -> int:
    """Typo tolerance for a token of n characters: 0 up to 3, then 1, 2 and at most 3 edits."""
    return 0 if n <= 3 else 1 if n <= 5 else 2 if n <= 8 else 3


# ------------------------------------------------------------------ catalogue (aliases from the DB)


@dataclass(frozen=True)
class Alias:
    """One searchable name of a facility or medicine: its tokens, match keys and weight."""

    kind: str  # facility / medicine
    ids: tuple[int, ...]
    text: str
    tokens: tuple[str, ...]
    keys: tuple[str, ...]
    joined: str
    exact_only: bool
    weight: float


@dataclass
class Catalogue:
    """The facilities, medicines and aliases the parser can recognise."""

    facilities: dict[int, dict[str, Any]]
    medicines: dict[int, dict[str, Any]]
    aliases: list[Alias] = field(default_factory=list)
    strength_re: re.Pattern[str] | None = None  # product strengths ("100 mcg/dose") masked before clinical checks

    @classmethod
    def from_session(cls, session: Session) -> Catalogue:
        facs = [
            {"id": f.id, "code": f.code, "name": f.name, "label": f.scenario_label, "type": f.type}
            for f in session.scalars(select(Facility).order_by(Facility.id))
        ]
        meds = [
            {
                "id": m.id,
                "code": m.code,
                "generic_name": m.generic_name,
                "strength": m.strength,
                "dosage_form": m.dosage_form,
                "unit": m.unit,
                "label": m.scenario_label,
            }
            for m in session.scalars(select(Medicine).order_by(Medicine.id))
        ]
        return cls.from_rows(facs, meds)

    @classmethod
    def from_rows(cls, facs: list[dict[str, Any]], meds: list[dict[str, Any]]) -> Catalogue:
        """Build the catalogue and every alias (names, codes, scenario labels, generic names) from plain rows."""
        cat = cls({f["id"]: f for f in facs}, {m["id"]: m for m in meds})
        seen: set[tuple[str, tuple[int, ...], str]] = set()

        def add(kind: str, ids: tuple[int, ...], text: str, weight: float, exact_only: bool = False) -> None:
            norm = normalise(text)
            toks = tuple(t.text for t in tokenize(norm))
            if not toks or (kind, ids, " ".join(toks)) in seen:
                return
            seen.add((kind, ids, " ".join(toks)))
            joined = "".join(toks)
            exact = exact_only or len(joined) <= 3
            cat.aliases.append(Alias(kind, ids, norm, toks, tuple(phonetic(t) for t in toks), joined, exact, weight))

        _add_facility_aliases(facs, add)
        _add_medicine_aliases(cat, meds, add)
        return cat

    def facility_ref(self, fid: int) -> dict[str, Any]:
        f = self.facilities[fid]
        return {"id": f["id"], "code": f["code"], "name": f["name"], "label": f["label"]}

    def medicine_ref(self, mid: int) -> dict[str, Any]:
        m = self.medicines[mid]
        return {"id": m["id"], "code": m["code"], "name": f"{m['generic_name']} {m['strength']}", "label": m["label"]}


def _add_facility_aliases(facs: list[dict[str, Any]], add: Callable[..., None]) -> None:
    """Facility aliases: name, place name (type suffix removed), place + short type, code, a unique first word
    of the place name and the word for a facility type that occurs once."""
    places: dict[int, str] = {}
    for f in facs:
        name = normalise(f["name"])
        place = name
        for suf in lexicon.TYPE_SUFFIXES:
            if place.endswith(" " + suf):
                place = place[: -len(suf) - 1].strip()
                break
        places[f["id"]] = place
        add("facility", (f["id"],), name, 1.0)
        add("facility", (f["id"],), place, 0.97)
        for short in lexicon.TYPE_SHORT.get(f["type"], []):
            add("facility", (f["id"],), f"{place} {short}", 1.0)
        add("facility", (f["id"],), f["code"], 1.0, exact_only=True)
    first_words: dict[str, list[int]] = {}
    for fid, place in places.items():
        w = place.split()[0] if place else ""
        first_words.setdefault(w, []).append(fid)
    for w, fids in first_words.items():
        if len(fids) == 1 and w and w not in lexicon.STOPWORDS and len(w) >= 4:
            add("facility", (fids[0],), w, 0.9)
    by_type: dict[str, list[int]] = {}
    for f in facs:
        by_type.setdefault(f["type"], []).append(f["id"])
    for ftype, words in lexicon.TYPE_ALIASES.items():
        if len(by_type.get(ftype, [])) == 1:
            for w in words:
                add("facility", (by_type[ftype][0],), w, 0.85)


def _add_medicine_aliases(cat: Catalogue, meds: list[dict[str, Any]], add: Callable[..., None]) -> None:
    """Medicine aliases: generic name without the bracket (shared by its strengths, plus Tamil names), full
    name, code and synonyms. Also sets the product-strength pattern masked before the clinical checks."""
    groups: dict[str, list[int]] = {}
    for m in meds:
        main = re.sub(r"\s*\(.*?\)", "", normalise(m["generic_name"])).strip()
        groups.setdefault(main, []).append(m["id"])
    for main, ids in groups.items():
        add("medicine", tuple(sorted(ids)), main, 1.0)
        for ta in lexicon.SHARED_TAMIL_NAMES.get(main, []):
            add("medicine", tuple(sorted(ids)), ta, 1.0)
    strengths = sorted(
        {normalise(m["strength"]) for m in meds if len(m.get("strength") or "") >= 3}, key=len, reverse=True
    )
    if strengths:
        cat.strength_re = re.compile("|".join(re.escape(x) for x in strengths))
    by_code = {m["code"]: m for m in meds}
    for m in meds:
        full = normalise(m["generic_name"])
        if "(" in full:
            add("medicine", (m["id"],), re.sub(r"[()]", " ", full), 1.0)
        add("medicine", (m["id"],), m["code"], 1.0, exact_only=True)
    for code, syns in lexicon.MEDICINE_SYNONYMS.items():
        if code in by_code:
            for s in syns:
                add("medicine", (by_code[code]["id"],), s, 0.95)


# ------------------------------------------------------------------ parse result


@dataclass
class Mention:
    """A facility or medicine found in the question: token span, match score and optional from / to role."""

    kind: str
    ids: tuple[int, ...]
    start: int  # token index
    end: int  # exclusive
    score: float
    surface: str
    role: str | None = None  # facility: from / to


@dataclass
class Parse:
    """The parsed question: intent and scores, mentioned facilities and medicines, filters and the clinical flag."""

    question: str
    norm: str
    lang: str
    intent: str
    scores: dict[str, float]
    confidence: float
    facilities: list[Mention] = field(default_factory=list)
    medicines: list[Mention] = field(default_factory=list)
    ambiguous: list[Mention] = field(default_factory=list)
    level: str | None = None
    horizon_days: int | None = None
    budget_inr: float | None = None
    statuses: tuple[str, ...] | None = None
    ids: dict[str, int] = field(default_factory=dict)
    own_facility: bool = False
    clinical: bool = False

    def facility_ids(self, role: str | None = None) -> list[int]:
        return [m.ids[0] for m in self.facilities if role is None or m.role == role]

    def medicine_ids(self) -> list[int]:
        return [m.ids[0] for m in self.medicines]

    def entity_pairs(self, cat: Catalogue) -> set[tuple[str, str]]:
        """(type, value) pairs for evaluation (codes, not ids, so labels survive a re-seed)."""
        out: set[tuple[str, str]] = set()
        for m in self.facilities:
            out.add(("facility", cat.facilities[m.ids[0]]["code"]))
        for m in self.medicines:
            out.add(("medicine", cat.medicines[m.ids[0]]["code"]))
        for m in self.ambiguous:
            out.add(("medicine_ambiguous", "|".join(sorted(cat.medicines[i]["code"] for i in m.ids))))
        if self.level:
            out.add(("level", self.level))
        if self.horizon_days is not None:
            out.add(("horizon_days", str(self.horizon_days)))
        if self.budget_inr is not None:
            out.add(("budget_inr", str(int(self.budget_inr))))
        for s in self.statuses or ():
            out.add(("status", s))
        for k, v in self.ids.items():
            out.add((f"{k}_id", str(v)))
        return out

    def entities_out(self, cat: Catalogue) -> dict[str, Any]:
        return {
            "facilities": [
                {**cat.facility_ref(m.ids[0]), "match": m.surface, "score": round(m.score, 3), "role": m.role}
                for m in self.facilities
            ],
            "medicines": [
                {**cat.medicine_ref(m.ids[0]), "match": m.surface, "score": round(m.score, 3)} for m in self.medicines
            ],
            "ambiguous": [
                {"match": m.surface, "candidates": [cat.medicine_ref(i) for i in m.ids]} for m in self.ambiguous
            ],
            "level": self.level,
            "horizon_days": self.horizon_days,
            "budget_inr": self.budget_inr,
            "statuses": list(self.statuses) if self.statuses else None,
            "ids": dict(self.ids),
            "own_facility": self.own_facility,
        }


# ------------------------------------------------------------------ matching


def _tok_sim(q: str, a: str, a_key: str, memo: dict[tuple[str, str], float]) -> float:
    k = (q, a)
    if k in memo:
        return memo[k]
    v = 0.0
    if q == a:
        v = 1.0
    elif is_tamil(a) and q not in lexicon.STOPWORDS:
        # the pulli (virama) or a final -u sign drops when a vowel suffix is glued on (கிடங்கு -> கிடங்கில்)
        stem = a[:-1] if a[-1:] in ("\u0bcd", "\u0bc1") else a
        if len(stem) >= 3 and (q.startswith(a) or q.startswith(stem)):
            v = 0.95  # agglutinated case suffix: மெட்ஃபார்மினுக்கு -> மெட்ஃபார்மின்
        elif is_tamil(q):
            d = osa_distance(q, a)
            if d <= max(1, len(a) // 6):
                v = 1.0 - d / max(len(q), len(a))
    elif not (q in lexicon.STOPWORDS or q.isdigit() or a.isdigit()):
        qk = phonetic(q)
        if qk == a_key:
            v = 0.96
        else:
            m = max_edits(len(a_key))
            # edit-distance matches keep the first letter: real typos rarely change it, while common words one
            # edit away from a name usually do ("think"/"link" vs zinc)
            if m and (q[:1] == a[:1] or qk[:1] == a_key[:1]) and abs(len(qk) - len(a_key)) <= m:
                d = osa_distance(qk, a_key)
                if d <= m:
                    v = 1.0 - d / max(len(qk), len(a_key))
    memo[k] = v
    return v


def _alias_candidates(toks: list[Token], cat: Catalogue) -> list[Mention]:
    memo: dict[tuple[str, str], float] = {}
    texts = [t.text for t in toks]
    out: list[Mention] = []
    n_tok = len(texts)
    for al in cat.aliases:
        n = len(al.tokens)
        for i in range(0, n_tok - n + 1):
            window = texts[i : i + n]
            score = 0.0
            if tuple(window) == al.tokens:
                score = 1.0
            elif not al.exact_only:
                sims = [_tok_sim(w, a, k, memo) for w, a, k in zip(window, al.tokens, al.keys, strict=True)]
                # a SHORT single-word alias (key <= SHORT_ALIAS letters) matches only exactly or phonetically: short
                # words have many real-word neighbours one edit away (lots ~ lotus, hero ~ heron, icon ~ iron)
                short = n == 1 and len(al.keys[0]) <= SHORT_ALIAS and not is_tamil(al.tokens[0])
                if all(s > 0 for s in sims) and not (short and sims[0] < 0.96):  # every token within its budget
                    score = 0.97 - 0.5 * (1.0 - sum(sims) / n)  # soft penalty: acceptance is the edit budget
            if score > 0:
                out.append(Mention(al.kind, al.ids, i, i + n, score * al.weight, " ".join(window)))
        # joined forms: "CHC 01" == chc01, "para cetamol" ~ paracetamol, "co-trimoxazole" == cotrimoxazole
        for size in (1, 2, 3):
            if size == n:
                continue
            for i in range(0, n_tok - size + 1):
                window = texts[i : i + size]
                wj = "".join(window)
                if wj == al.joined:
                    out.append(Mention(al.kind, al.ids, i, i + size, 0.98 * al.weight, " ".join(window)))
                elif (
                    not al.exact_only
                    and size <= 2
                    and len(al.joined) >= 7
                    and not is_tamil(wj)
                    and not any(w in lexicon.STOPWORDS or w.isdigit() for w in window)
                ):
                    kj, ka = phonetic(wj), phonetic(al.joined)
                    m = max_edits(len(ka))
                    if (
                        (wj[:1] == al.joined[:1] or kj[:1] == ka[:1])
                        and abs(len(kj) - len(ka)) <= m
                        and (d := osa_distance(kj, ka)) <= m
                    ):
                        out.append(
                            Mention(
                                al.kind,
                                al.ids,
                                i,
                                i + size,
                                (0.95 - 0.5 * d / max(len(kj), len(ka))) * al.weight,
                                " ".join(window),
                            )
                        )
    return out


def _span_tokens(toks: list[Token], start: int, end: int) -> tuple[int, int] | None:
    idx = [i for i, t in enumerate(toks) if t.start < end and t.end > start]
    return (idx[0], idx[-1] + 1) if idx else None


def _label_candidates(question: str, norm: str, toks: list[Token], cat: Catalogue) -> list[Mention]:
    out: list[Mention] = []
    fac_by_label = {f["label"].lower(): fid for fid, f in cat.facilities.items() if f.get("label")}
    med_by_label = {m["label"].lower(): mid for mid, m in cat.medicines.items() if m.get("label")}

    def add(kind: str, ident: int | None, s: int, e: int, score: float) -> None:
        span = _span_tokens(toks, s, e)
        if ident is not None and span is not None:
            out.append(Mention(kind, (ident,), span[0], span[1], score, norm[s:e]))

    for rx in lexicon.FAC_LABEL_RES:
        for m in rx.finditer(norm):
            add("facility", fac_by_label.get(m.group(1).lower()), m.start(), m.end(), 1.05)
    for rx in lexicon.MED_LABEL_RES:
        for m in rx.finditer(norm):
            add("medicine", med_by_label.get(m.group(1).lower()), m.start(), m.end(), 1.05)
    # bare upper-case labels in the original text (offsets equal when normalisation kept the length)
    if len(normalise(question)) == len(question.strip()) and question == question.strip():

        def designator(pos: int) -> bool:  # "vitamin C", "hepatitis B", "class X": a letter naming something else
            prev = re.search(r"([A-Za-z]+)[^A-Za-z0-9]*$", question[:pos])
            return prev is not None and prev.group(1).lower() in lexicon.LETTER_NOUNS

        for m in lexicon.BARE_MED_LABEL_RE.finditer(question):
            if not designator(m.start(1)):
                add("medicine", med_by_label.get(m.group(1).lower()), m.start(1), m.end(1), 1.02)
        for m in lexicon.BARE_FAC_LABEL_RE.finditer(question):
            g = 1 if m.group(1) else 2
            if not designator(m.start(g)):
                add("facility", fac_by_label.get(m.group(g).lower()), m.start(g), m.end(g), 1.02)
    return out


def _resolve(cands: list[Mention]) -> list[Mention]:
    cands.sort(key=lambda m: (-m.score, -(m.end - m.start), m.start))
    taken: set[int] = set()
    chosen: list[Mention] = []
    for m in cands:
        if m.score < MIN_SCORE:
            continue
        span = set(range(m.start, m.end))
        if span & taken:
            continue
        taken |= span
        chosen.append(m)
    chosen.sort(key=lambda m: m.start)
    return chosen


def _narrow_medicine(m: Mention, norm: str, toks: list[Token], cat: Catalogue) -> tuple[int, ...]:
    """Split a shared name (paracetamol tablet vs syrup) by form words and strength numbers."""
    if len(m.ids) <= 1:
        return m.ids
    words = {t.text for t in toks}
    nums = {t.text for t in toks if t.text.isdigit()}
    best: list[int] = []
    best_score = 0
    for mid in m.ids:
        med = cat.medicines[mid]
        form = normalise(f"{med['dosage_form']} {med['unit']}")
        strength_nums = set(re.findall(r"\d+", med["strength"]))
        sc = 0
        for cue_words in lexicon.FORM_CUES.values():
            if any((w in words) or (is_tamil(w) and w in norm) for w in cue_words) and any(
                w in form for w in cue_words
            ):
                sc += 2
        sc += len(nums & strength_nums)
        if sc > best_score:
            best, best_score = [mid], sc
        elif sc == best_score:
            best.append(mid)
    return tuple(best) if best_score > 0 else m.ids


GIVE_VERBS = {"send", "sends", "give", "gives", "spare", "share", "lend", "supply", "transfer", "donate"}


def _role(toks: list[Token], m: Mention) -> str | None:
    before = [t.text for t in toks[max(0, m.start - 2) : m.start]]
    if m.end < len(toks) and toks[m.end].text in GIVE_VERBS:
        return "from"
    if before and before[-1] in lexicon.FROM_BEFORE:
        return "from"
    if before and before[-1] in lexicon.TO_BEFORE:
        return "to"
    after = toks[m.end].text if m.end < len(toks) else ""
    last = toks[m.end - 1].text if m.end - 1 < len(toks) else ""
    for w in (after, last):
        if any(w.endswith(s) or w == s for s in lexicon.FROM_AFTER_TA):
            return "from"
    if after and any(after == s or after.startswith(s) for s in lexicon.TO_AFTER_TA):
        return "to"
    return None


# ------------------------------------------------------------------ slots


def _num(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    return lexicon.NUMBER_WORDS.get(token)


def extract_horizon(norm: str) -> int | None:
    """Horizon in days named by a time cue in the question, or None."""
    for rx, val in lexicon.TIME_CUES:
        m = rx.search(norm)
        if not m:
            continue
        if isinstance(val, int):
            return val
        g = next((x for x in m.groups() if x), None)
        n = _num(g) if g else None
        if n is None or n <= 0:
            continue
        mult = {"N": 1, "7N": 7, "30N": 30}[val]
        return min(365, n * mult)
    return None


def extract_budget(norm: str) -> float | None:
    """Budget in INR named in the question, or None."""
    for m in lexicon.BUDGET_RE.finditer(norm):
        raw = m.group(1) or m.group(2)
        if not raw:
            continue
        nums = extract_numbers(raw)
        if nums:
            v = max(nums)
            if v > Decimal(0):
                return float(v)
    for m in lexicon.SCALE_MONEY_RE.finditer(norm):  # "with 3 lakh", "a budget of two lakh", "2 லட்சம் ரூபாயில்"
        nums = extract_numbers(m.group(0))
        if nums and max(nums) > Decimal(0):
            return float(max(nums))
    return None


def extract_level(norm: str) -> str | None:
    """Risk level named in the question (first matching cue), or None."""
    for rx, level in lexicon.LEVEL_CUES:
        if rx.search(norm):
            return level
    return None


def extract_statuses(norm: str) -> tuple[str, ...] | None:
    """Transfer statuses named in the question, or None."""
    for rx, sts in lexicon.STATUS_CUES:
        if rx.search(norm):
            return sts
    return None


def extract_ids(norm: str) -> dict[str, int]:
    """Record ids written in the question, by kind."""
    out: dict[str, int] = {}
    for rx, kind in lexicon.ID_CUES:
        m = rx.search(norm)
        if m and kind not in out:
            g = next((x for x in m.groups() if x), None)
            if g:
                out[kind] = int(g)
    return out


# ------------------------------------------------------------------ intent


def is_clinical(norm: str, toks: list[Token], mentions: list[Mention]) -> bool:
    """Dosing / diagnosis / treatment questions, or substituting one MEDICINE for another.

    "instead of Facility B" is a supply question, so a substitution phrase followed by a facility
    mention is not clinical; followed by a medicine (or with medicines in the question) it is."""
    if any(rx.search(norm) for rx in lexicon.CLINICAL_ALWAYS):
        return True
    has_med = any(m.kind == "medicine" for m in mentions) or bool(
        re.search(r"\b(medicine|drug|tablet|syrup|injection)s?\b|மருந்து", norm)
    )
    for rx in lexicon.CLINICAL_SUBSTITUTION:
        for hit in rx.finditer(norm):
            span = _span_tokens(toks, hit.start(), hit.end())
            after = span[1] if span else len(toks)
            nxt = [m for m in mentions if after <= m.start <= after + 2]
            if nxt and nxt[0].kind == "facility":
                continue
            if has_med:
                return True
    return False


def score_intents(norm: str, p: Parse) -> dict[str, float]:
    """Score of every intent from the weighted cues that match the question and the parsed entities."""
    scores = dict.fromkeys(lexicon.INTENT_CUES, 0.0)
    for intent, cues in lexicon.INTENT_CUES.items():
        for rx, w in cues:
            if rx.search(norm):
                scores[intent] += w
    if p.budget_inr is not None:
        scores["procurement"] += 1.5
    if p.statuses:
        scores["proposals"] += 1.0
    if "proposal" in p.ids:
        scores["proposals"] += 1.0
    if p.level:
        scores["risk"] += 1.0
    if scores["explain"] > 0:
        scores["explain"] += 0.5  # "why ..." always wants a reason, whatever the topic words
    return scores


def classify(norm: str, p: Parse) -> tuple[str, dict[str, float], float]:
    """Intent, scores and confidence; a clinical question is always 'clinical'."""
    if p.clinical:
        return "clinical", {}, 1.0
    scores = score_intents(norm, p)
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], lexicon.INTENT_PRIORITY[kv[0]]))
    top, top_s = ranked[0]
    second_s = ranked[1][1] if len(ranked) > 1 else 0.0
    if top_s <= 0:
        if p.medicines or p.facilities or p.ambiguous:
            return "risk", scores, 0.5  # bare entity: give its stock status
        return "help", scores, 0.0
    return top, scores, round(top_s / (top_s + second_s), 3)


# ------------------------------------------------------------------ entry point


def parse(question: str, cat: Catalogue, lang: str = "en") -> Parse:
    """Parse a question: normalise, tokenize, find facilities and medicines, extract filters, flag clinical
    questions and classify the intent.
    """
    q = (question or "").strip()
    norm = normalise(q)
    toks = tokenize(norm)
    mentions = _resolve(_label_candidates(q, norm, toks, cat) + _alias_candidates(toks, cat))
    p = Parse(question=q, norm=norm, lang=lang, intent="help", scores={}, confidence=0.0)
    seen_f: set[int] = set()
    seen_m: set[tuple[int, ...]] = set()
    for m in mentions:
        if m.kind == "facility":
            if m.ids[0] not in seen_f:
                seen_f.add(m.ids[0])
                m.role = _role(toks, m)
                p.facilities.append(m)
        else:
            ids = _narrow_medicine(m, norm, toks, cat)
            if ids in seen_m:
                continue
            seen_m.add(ids)
            m.ids = ids
            (p.medicines if len(ids) == 1 else p.ambiguous).append(m)
    # an ambiguous name already resolved elsewhere in the question is not ambiguous any more
    single = {m.ids[0] for m in p.medicines}
    p.ambiguous = [m for m in p.ambiguous if not set(m.ids) & single]
    p.level = extract_level(norm)
    p.horizon_days = extract_horizon(norm)
    p.budget_inr = extract_budget(norm)
    p.statuses = extract_statuses(norm)
    p.ids = extract_ids(norm)
    p.own_facility = bool(lexicon.OWN_FACILITY_RE.search(norm))
    # a product strength such as "100 mcg/dose" is part of a name, not a dosing question
    clin_norm = cat.strength_re.sub(lambda m: " " * len(m.group(0)), norm) if cat.strength_re else norm
    p.clinical = is_clinical(clin_norm, toks, mentions)
    p.intent, p.scores, p.confidence = classify(norm, p)
    return p
