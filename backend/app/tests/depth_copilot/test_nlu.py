"""Copilot NLU: string metrics, slots, fuzzy matching, labelled-set accuracy (EN + TA), typo robustness."""

from __future__ import annotations

import string

from hypothesis import given, settings
from hypothesis import strategies as st

from app.engines.copilot.evaluate import evaluate
from app.engines.copilot.nlu import (
    Catalogue,
    extract_budget,
    extract_horizon,
    normalise,
    osa_distance,
    parse,
    phonetic,
)
from app.tests.depth_copilot.evalset import DEV, HELDOUT

_words = st.text(alphabet=string.ascii_lowercase, max_size=9)


@settings(max_examples=150, deadline=None)
@given(_words, _words, _words)
def test_osa_is_a_metric_on_samples(a: str, b: str, c: str) -> None:
    assert osa_distance(a, a) == 0
    assert osa_distance(a, b) == osa_distance(b, a)
    assert osa_distance(a, b) <= max(len(a), len(b))
    # OSA is not a full metric in general, but the triangle inequality holds up to one transposition
    assert osa_distance(a, c) <= osa_distance(a, b) + osa_distance(b, c) + 1


def test_osa_counts_a_transposition_as_one_edit() -> None:
    assert osa_distance("amoxicillin", "amoxicilin") == 1
    assert osa_distance("metformin", "metfromin") == 1
    assert osa_distance("abc", "acb") == 1


def test_phonetic_key_merges_common_spelling_variants() -> None:
    assert phonetic("amoxycillin") == phonetic("amoxicillin")
    assert phonetic("metphormin") == phonetic("metformin")
    assert phonetic("sulfamethoxazole") == phonetic("sulphamethoxazole")


def test_time_phrases_en_and_ta() -> None:
    cases = {"this week": 7, "in the next 14 days": 14, "within two weeks": 14, "next 3 months": 90,
             "this month": 30, "next ten days": 10, "today": 1, "இந்த வாரம்": 7, "அடுத்த 30 நாட்களில்": 30,
             "இந்த மாதம்": 30, "no time here": None}
    for text, want in cases.items():
        assert extract_horizon(normalise(text)) == want, text


def test_budget_amounts_with_indian_scales() -> None:
    cases = {"budget of 2 lakh": 200000, "Rs 50,000": 50000, "₹1,23,456 budget": 123456, "1.5 lakh rupees": 150000,
             "2 லட்சம் பட்ஜெட்டில்": 200000, "budget of 3 crore": 30000000, "buy 50 tablets": None}
    for text, want in cases.items():
        got = extract_budget(normalise(text))
        assert (None if got is None else int(got)) == want, text


def _cat(session) -> Catalogue:  # type: ignore[no-untyped-def]
    return Catalogue.from_session(session)


def test_labels_codes_and_fuzzy_names(cp_session) -> None:  # type: ignore[no-untyped-def]
    cat = _cat(cp_session)
    codes = lambda p: sorted(c for t, c in p.entity_pairs(cat) if t in ("facility", "medicine"))  # noqa: E731
    assert codes(parse("Where can Facility A get Medicine X?", cat)) == ["AMX500", "DH-01"]
    assert codes(parse("stock at chc 01 of amx500", cat)) == ["AMX500", "CHC-01"]
    assert codes(parse("metphormin at hornbil ford", cat)) == ["MET500", "PHC-04"]
    # "a" is an article, not Facility A
    assert codes(parse("Is there a shortage of zinc?", cat)) == ["ZNC20"]


def test_ambiguous_name_is_narrowed_by_form_words_or_reported(cp_session) -> None:  # type: ignore[no-untyped-def]
    cat = _cat(cp_session)
    p = parse("Where can Facility C get paracetamol?", cat)
    assert p.medicines == [] and len(p.ambiguous) == 1 and len(p.ambiguous[0].ids) == 2
    assert [cat.medicines[m.ids[0]]["code"] for m in parse("paracetamol syrup at Lotus Pond", cat).medicines] == ["PCM-SYR"]
    assert [cat.medicines[m.ids[0]]["code"] for m in parse("paracetamol 500 tablets", cat).medicines] == ["PCM500"]


def test_donor_and_receiver_roles(cp_session) -> None:  # type: ignore[no-untyped-def]
    cat = _cat(cp_session)
    p = parse("Can B send X to A?", cat)
    roles = {cat.facilities[m.ids[0]]["code"]: m.role for m in p.facilities}
    assert roles == {"CHC-01": "from", "DH-01": "to"}
    p = parse("வசதி B இலிருந்து வசதி A க்கு மருந்து X அனுப்ப முடியுமா?", cat, "ta")
    roles = {cat.facilities[m.ids[0]]["code"]: m.role for m in p.facilities}
    assert roles == {"CHC-01": "from", "DH-01": "to"}


def test_tamil_agglutinated_names(cp_session) -> None:  # type: ignore[no-untyped-def]
    cat = _cat(cp_session)
    for q, code in (("மெட்ஃபார்மினுக்கு அபாயம் ஏன்?", "MET500"), ("அமோக்ஸிசிலினுக்கு பதிலாக", "AMX500"),
                    ("கிடங்கில் அமோக்ஸிசிலின் இருப்பு", "AMX500")):
        p = parse(q, cat, "ta")
        assert code in {cat.medicines[m.ids[0]]["code"] for m in p.medicines}, q
    # the common word இருப்பு (stock) must not fuzzy-match இரும்பு (iron)
    assert "FES60" not in {cat.medicines[m.ids[0]]["code"] for m in parse("கிடங்கில் அமோக்ஸிசிலின் இருப்பு", cat).medicines}


def test_labelled_set_size_and_languages() -> None:
    allc = DEV + HELDOUT
    assert len(allc) >= 40
    assert sum(1 for c in allc if c.get("lang") == "ta") >= 15
    assert {c["intent"] for c in allc} >= {"availability", "risk", "proposals", "expiry", "procurement", "briefing",
                                           "explain", "search_medicine", "clinical"}


def test_dev_set_intent_accuracy_and_entity_f1(cp_session) -> None:  # type: ignore[no-untyped-def]
    r = evaluate(_cat(cp_session), DEV)
    assert r["intent_accuracy"] >= 0.9, r["failures"]
    assert r["entity"]["f1"] >= 0.9, r["failures"]
    for lang in ("en", "ta"):
        assert r["by_lang"][lang]["intent_accuracy"] >= 0.9
        assert r["by_lang"][lang]["f1"] >= 0.9


def test_heldout_set_is_reported_not_tuned(cp_session) -> None:  # type: ignore[no-untyped-def]
    """Held-out numbers as measured on 9 Dec (intent 0.917, entity F1 1.0); this guards against regressions."""
    r = evaluate(_cat(cp_session), HELDOUT)
    assert r["intent_accuracy"] >= 0.875, r["failures"]
    assert r["entity"]["f1"] >= 0.9, r["failures"]


def _single_edit_variants(word: str) -> list[str]:
    """Deterministic typos: each interior deletion and each interior adjacent transposition."""
    out = []
    for i in range(1, len(word) - 1):
        out.append(word[:i] + word[i + 1:])
        if i < len(word) - 2:
            out.append(word[:i] + word[i + 1] + word[i] + word[i + 2:])
    return [w for w in dict.fromkeys(out) if w != word]


def typo_robustness(cat: Catalogue) -> dict[str, float]:
    """Share of single-edit typos of each single-word medicine name / facility place word that still resolve."""
    med_ok = med_n = 0
    for m in cat.medicines.values():
        name = normalise(m["generic_name"]).split()[0]
        if len(name) < 6 or not name.isalpha():
            continue
        targets = {i for i, x in cat.medicines.items() if normalise(x["generic_name"]).split()[0] == name}
        for typo in _single_edit_variants(name):
            p = parse(f"stock of {typo}", cat)
            got = {i for mm in p.medicines + p.ambiguous for i in mm.ids}
            med_n += 1
            med_ok += bool(got) and got <= targets
    fac_ok = fac_n = 0
    for fid, f in cat.facilities.items():
        word = normalise(f["name"]).split()[0]
        if len(word) < 6:
            continue
        for typo in _single_edit_variants(word):
            p = parse(f"risk at {typo}", cat)
            fac_n += 1
            fac_ok += [m.ids[0] for m in p.facilities] == [fid]
    return {"medicine_rate": med_ok / med_n, "medicine_n": med_n, "facility_rate": fac_ok / fac_n, "facility_n": fac_n}


def test_single_edit_typo_robustness(cp_session) -> None:  # type: ignore[no-untyped-def]
    r = typo_robustness(_cat(cp_session))
    assert r["medicine_n"] > 100 and r["facility_n"] > 40
    assert r["medicine_rate"] >= 0.9, r
    assert r["facility_rate"] >= 0.8, r


def test_end_to_end_tool_routing_and_grounding(cp_session) -> None:  # type: ignore[no-untyped-def]
    """Full rules path as an officer: the right tool is called with the right facility/medicine ids."""
    from app.engines.copilot.evaluate import evaluate_end_to_end
    from app.tests.depth_copilot.conftest import user

    off = user(cp_session, "officer")
    dev = evaluate_end_to_end(cp_session, off, DEV)
    assert dev["routing_accuracy"] >= 0.95 and dev["grounding_accuracy"] >= 0.95, dev["misses"]
    assert dev["guard_ok"] == dev["n"]
    held = evaluate_end_to_end(cp_session, off, HELDOUT)
    assert held["routing_accuracy"] >= 0.875 and held["grounding_accuracy"] >= 0.9, held["misses"]
    assert held["guard_ok"] == held["n"]


def test_close_calls_offer_the_other_reading_first(cp_session) -> None:  # type: ignore[no-untyped-def]
    from app.engines import copilot
    from app.tests.depth_copilot.conftest import user

    out = copilot.ask(cp_session, user(cp_session, "officer"), "What's our purchase budget situation?",
                      log_question=False)
    assert out["intent"] == "briefing" and out["confidence"] < 0.6  # the measured held-out miss
    assert out["alternatives"][0]["intent"] == "procurement"
    assert out["suggestions"][0] == "What should we buy with the current budget?"
    r = evaluate(_cat(cp_session), HELDOUT)
    assert r["intent_top2_accuracy"] >= r["intent_accuracy"]


_FAC_TEMPLATES = {"en": "Where can {fac} get {med}?", "ta": "{fac} க்கு {med} எங்கே கிடைக்கும்?"}


def catalogue_coverage(cat: Catalogue) -> dict:
    """Every facility in 3 name forms (full name, place name, code) and every medicine in 2 forms
    (name with strength, code), in an EN and a TA availability template: intent and entities must be exact."""
    from app.engines.copilot.nlu import normalise as _n

    fac_forms, med_forms = [], []
    for fid, f in cat.facilities.items():
        place = _n(f["name"])
        for suf in ("district hq hospital", "community health centre", "primary health centre", "district drug warehouse"):
            if place.endswith(" " + suf):
                place = place[: -len(suf) - 1]
        fac_forms += [(fid, f["name"]), (fid, place.title()), (fid, f["code"])]
    for mid, m in cat.medicines.items():
        med_forms += [(mid, f"{m['generic_name']} {m['strength']}"), (mid, m["code"])]
    ref_med = next(mid for mid, m in cat.medicines.items() if m["code"] == "MET500")
    ref_fac = next(fid for fid, f in cat.facilities.items() if f["code"] == "PHC-03")
    cases = [(fid, ref_med, name, cat.medicines[ref_med]["generic_name"]) for fid, name in fac_forms]
    cases += [(ref_fac, mid, cat.facilities[ref_fac]["name"], name) for mid, name in med_forms]
    ok = n = 0
    failures = []
    for lang, tpl in _FAC_TEMPLATES.items():
        for fid, mid, fname, mname in cases:
            q = tpl.format(fac=fname, med=mname)
            p = parse(q, cat, lang)
            got_f = [m.ids[0] for m in p.facilities]
            got_m = [m.ids[0] for m in p.medicines]
            good = p.intent == "availability" and got_f == [fid] and got_m == [mid] and not p.ambiguous
            n += 1
            ok += good
            if not good:
                failures.append((lang, q, p.intent, got_f, got_m, [m.surface for m in p.ambiguous]))
    return {"summary": {"n": n, "ok": ok, "rate": round(ok / n, 3)}, "failures": failures}


def test_every_facility_and_medicine_is_reachable_by_every_name_form(cp_session) -> None:  # type: ignore[no-untyped-def]
    r = catalogue_coverage(_cat(cp_session))
    assert r["summary"]["n"] >= 150
    assert r["summary"]["rate"] == 1.0, r["failures"][:10]
