"""Numeric guard: explanations state only numbers from their facts; failing LLM text falls back to the template."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.engines import explain
from app.engines.explain import get_explanation, llm, numeric_guard
from app.tests.insights.world import build_world


def test_extract_numbers_formats() -> None:
    nums = numeric_guard.extract_numbers("₹1,23,456 and 1,234 units, 1.5 days, 12% and INR 500; ௧௨ in Tamil 120ல்")
    assert {Decimal("123456"), Decimal("1234"), Decimal("1.5"), Decimal("12"), Decimal("500"),
            Decimal("120")} <= set(nums)


def test_guard_accepts_facts_numbers_and_rejects_fabricated() -> None:
    facts = {"values": {"on_hand": {"value": 1234, "unit": "tablet", "text": "1,234"},
                        "p": {"value": 0.62, "unit": "probability", "text": "62%"},
                        "v": {"value": 123456.0, "unit": "INR", "text": "₹1,23,456"}}, "facility_id": 77}
    assert numeric_guard.check("1,234 tablets left, 62% chance, ₹1,23,456 at risk", facts).ok
    bad = numeric_guard.check("1,234 tablets left and 15 days of cover", facts)
    assert not bad.ok and "15" in bad.unknown
    # identifiers are not a valid source of numbers
    assert not numeric_guard.check("facility 77", facts).ok


@pytest.fixture
def llm_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    explain._LLM_TRIED.clear()


def test_fabricated_llm_text_is_rejected_and_template_used(db_session: Session, llm_on: None,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    w = build_world(db_session)
    calls: list[str] = []

    def fake(prompt: str) -> str:
        calls.append(prompt)
        return "Stock will run out in 42 days and 9999 tablets are needed."

    monkeypatch.setattr(llm, "call_llm", fake)
    out = get_explanation(db_session, "risk", w["risks"][0], "en")
    assert out["method"] == "TEMPLATE"
    assert "42 days" not in out["text"] and out["text"]
    assert len(calls) == 1
    # rejected once -> not re-called for the same facts
    get_explanation(db_session, "risk", w["risks"][0], "en")
    assert len(calls) == 1


def test_faithful_llm_rewrite_passes_and_is_cached(db_session: Session, llm_on: None,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    w = build_world(db_session)
    tmpl = get_explanation(db_session, "risk", w["risks"][0], "en", allow_llm=False)
    on_hand = tmpl["facts"]["values"]["on_hand"]["text"]
    p7 = tmpl["facts"]["values"]["p_stockout_7d"]["text"]
    calls: list[str] = []

    def fake(prompt: str) -> str:
        calls.append(prompt)
        return f"Only {on_hand} capsules are left; there is a {p7} chance they run out within 7 days."

    monkeypatch.setattr(llm, "call_llm", fake)
    out = get_explanation(db_session, "risk", w["risks"][0], "en")
    assert out["method"] == "LLM" and on_hand in out["text"]
    again = get_explanation(db_session, "risk", w["risks"][0], "en")
    assert again["method"] == "LLM" and len(calls) == 1  # cached by facts_hash


def test_llm_error_falls_back(db_session: Session, llm_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    w = build_world(db_session)

    def boom(prompt: str) -> str:
        raise RuntimeError("network down")

    monkeypatch.setattr(llm, "call_llm", boom)
    out = get_explanation(db_session, "proposal", w["proposals"][0], "en")
    assert out["method"] == "TEMPLATE" and out["text"]


def test_prompt_has_no_personal_data() -> None:
    p = llm.build_prompt("text 5", {"values": {}, "created_by_name": "Dr. Someone", "email": "a@b.c"}, "ta")
    assert "Dr. Someone" not in p and "a@b.c" not in p and "Tamil" in p
