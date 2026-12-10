"""Reviewer's adversarial tests: numeric-guard bypasses, template edge values, LLM fallback/cache,
alert recurrence, scoping and contract shapes."""

from __future__ import annotations

import re
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Alert, Explanation, StockoutRisk
from app.engines import notify
from app.engines.explain import build_briefing, get_explanation, llm, numeric_guard
from app.engines.explain.render import fmt_dec, fmt_inr, fmt_int, render
from app.engines.explain.service import _LLM_TRIED
from app.tests.conftest import login
from app.tests.insights.world import build_world, ctx_for

FACTS: dict[str, Any] = {
    "subject_id": "77",
    "run_id": "R20260601-test01",
    "sim_date": "2026-06-01",
    "values": {
        "on_hand": {"value": 40, "unit": "capsule", "text": "40"},
        "p7": {"value": 0.88, "unit": "probability", "text": "88%"},
        "value": {"value": 123456.0, "unit": "INR", "text": "₹1,23,456"},
        "days": {"value": 3.5, "unit": "days", "text": "3.5"},
    },
}


@pytest.mark.parametrize(
    "text",
    [
        "40 capsules left, 88% chance",
        "₹1,23,456 at risk",
        "Rs. 123456",
        "INR 1,23,456.00",
        "3.50 days",
        "௪௦ capsules",
        "४० गोली",
        "40ல் மாத்திரைகள்",
        "0.88",
        "40.0",
        "88 per cent",
        "दस्त की दवा: 40 गोली",
    ],
)
def test_guard_accepts_faithful_numbers(text: str) -> None:
    assert numeric_guard.check(text, FACTS).ok, numeric_guard.check(text, FACTS)


@pytest.mark.parametrize(
    "text",
    [
        "41 capsules",
        "77 risk",  # id fields are not a source
        "ten days",
        "twenty-five capsules",
        "a thousand capsules",
        "thousands of tablets",
        "two lakh rupees",
        "₹1.2 lakh",
        "12 thousand",
        "दस दिन",
        "पचास गोलियां",
        "பத்து நாள்",
        "நூறு மாத்திரைகள்",
        "ஆயிரம் மாத்திரைகள்",
        "June 2",
        "2026-06-15",
        "１２３",
        "٤١ tablets",
        "1,23,4567",
        "x41",
        "41-day",
        "¹²",
        "3½ days",
    ],
)
def test_guard_rejects_fabricated_numbers(text: str) -> None:
    assert not numeric_guard.check(text, FACTS).ok, text


def test_guard_number_word_parsing() -> None:
    assert numeric_guard.extract_numbers("twenty-five") == [25]
    assert numeric_guard.extract_numbers("two lakh") == [200000]
    assert numeric_guard.extract_numbers("1.2 lakh") == [120000]
    assert numeric_guard.extract_numbers("3 hundred") == [300]
    assert numeric_guard.extract_numbers("दस्त") == []  # "दस" inside "दस्त" (diarrhoea) is not ten


def test_formatters_edge_values() -> None:
    assert fmt_inr(1e13) == "₹1,00,00,00,00,00,000"
    assert fmt_int(0) == "0" and fmt_dec(0) == "0.0" and fmt_inr(0) == "₹0"
    assert fmt_dec(-0.04) == "0.0" and fmt_int(-12345) == "-12,345"


@pytest.mark.parametrize("lang", ["en", "ta", "hi"])
@pytest.mark.parametrize("subject", ["risk", "proposal", "expiry", "suggestion"])
def test_empty_facts_use_generic_text(subject: str, lang: str) -> None:
    generic = render("generic", {}, lang)
    for facts in (None, {}, {"values": {}}):
        assert render(subject, facts, lang) == generic


@pytest.mark.parametrize("lang", ["en", "ta", "hi"])
def test_templates_with_zero_none_and_huge_values(db_session: Session, lang: str) -> None:
    w = build_world(db_session)
    low = db_session.get(StockoutRisk, w["risks"][3])  # LOW risk, days_of_cover None, 0% chance
    out = get_explanation(db_session, "risk", low.id, lang)
    assert out["text"] and numeric_guard.check(out["text"], out["facts"]).ok, out["text"]
    big = db_session.get(StockoutRisk, w["risks"][0])
    big.on_hand, big.daily_p50, big.days_of_cover = 10**9, 1e6, 1000.0
    db_session.commit()
    out = get_explanation(db_session, "risk", big.id, lang)
    assert fmt_int(10**9) in out["text"] and numeric_guard.check(out["text"], out["facts"]).ok, out["text"]
    assert "None" not in out["text"] and "{{" not in out["text"]


@pytest.fixture
def llm_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    _LLM_TRIED.clear()


def test_llm_timeout_falls_back_to_template(db_session: Session, llm_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    w = build_world(db_session)
    monkeypatch.setattr(llm, "TIMEOUT_S", 0.2)

    def slow(_prompt: str) -> str:
        time.sleep(1.0)
        return "late"

    monkeypatch.setattr(llm, "call_llm", slow)
    assert llm.rewrite("40 capsules", FACTS, "en", timeout_s=0.2) is None
    t0 = time.perf_counter()
    out = get_explanation(db_session, "risk", w["risks"][0], "en")
    assert time.perf_counter() - t0 < 5 and out["method"] == "TEMPLATE"


def test_llm_number_word_rewrite_rejected(db_session: Session, llm_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    w = build_world(db_session)
    monkeypatch.setattr(llm, "call_llm", lambda _p: "दस दिन में स्टॉक खत्म हो सकता है।")
    out = get_explanation(db_session, "risk", w["risks"][0], "hi")
    assert out["method"] == "TEMPLATE" and "दस दिन" not in out["text"]
    assert not list(db_session.scalars(select(Explanation).where(Explanation.method == "LLM")))


def test_llm_cache_is_per_language(db_session: Session, llm_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    w = build_world(db_session)
    calls: list[str] = []

    def fake(prompt: str) -> str:
        calls.append(prompt)
        return "Stock is low." if "in English" in prompt else "इरुप्पु कम है।"

    monkeypatch.setattr(llm, "call_llm", fake)
    a = get_explanation(db_session, "risk", w["risks"][0], "en")
    b = get_explanation(db_session, "risk", w["risks"][0], "hi")
    a2 = get_explanation(db_session, "risk", w["risks"][0], "en")
    b2 = get_explanation(db_session, "risk", w["risks"][0], "hi")
    assert (a["method"], b["method"]) == ("LLM", "LLM") and a["text"] != b["text"]
    assert a2["text"] == a["text"] and b2["text"] == b["text"] and len(calls) == 2


def test_recurring_alert_after_read_and_clear_is_new_and_unread(db_session: Session) -> None:
    w = build_world(db_session)
    notify.run_step(ctx_for(db_session))
    db_session.commit()
    risk_id = w["risks"][2]  # HIGH at facility B
    a = db_session.scalars(select(Alert).where(Alert.type == "STOCKOUT_RISK", Alert.subject_id == str(risk_id))).one()
    a.read_by = [1]
    db_session.commit()
    r = db_session.get(StockoutRisk, risk_id)
    r.level = "MEDIUM"  # condition clears
    db_session.commit()
    notify.run_step(ctx_for(db_session))
    db_session.commit()
    assert db_session.get(Alert, a.id) is not None  # read alert kept as history
    r.level = "HIGH"  # recurs with the same severity
    db_session.commit()
    s = notify.run_step(ctx_for(db_session))
    db_session.commit()
    assert s["created"] == 1
    rows = list(
        db_session.scalars(
            select(Alert)
            .where(
                Alert.type == "STOCKOUT_RISK", Alert.facility_id == r.facility_id, Alert.medicine_id == r.medicine_id
            )
            .order_by(Alert.id)
        )
    )
    assert len(rows) == 2 and rows[-1].read_by == []
    # and a further identical run does not duplicate it
    s = notify.run_step(ctx_for(db_session))
    assert s["created"] == 0


def test_alert_out_contract_shape(client: TestClient, db_session: Session) -> None:
    build_world(db_session)
    notify.run_step(ctx_for(db_session))
    db_session.commit()
    rows = client.get("/api/v1/alerts?limit=2", headers=login(client, "officer@medrelay.demo")).json()
    assert len(rows) == 2
    assert {
        "id",
        "type",
        "severity",
        "facility",
        "medicine",
        "message",
        "subject_type",
        "subject_id",
        "created_sim_date",
        "read",
    } <= set(rows[0])
    linked = [
        x
        for x in client.get("/api/v1/alerts", headers=login(client, "officer@medrelay.demo")).json()
        if x["subject_type"]
    ]
    h = login(client, "officer@medrelay.demo")
    for x in linked:  # every linked alert opens an explanation
        assert client.get(f"/api/v1/explanations/{x['subject_type']}/{x['subject_id']}", headers=h).status_code == 200


def test_huge_and_bad_ids_are_404_not_500(client: TestClient, db_session: Session) -> None:
    build_world(db_session)
    h = login(client, "officer@medrelay.demo")
    huge = "9" * 30
    assert client.get(f"/api/v1/explanations/risk/{huge}", headers=h).status_code == 404
    assert client.get("/api/v1/explanations/risk/abc", headers=h).status_code == 404
    assert client.get("/api/v1/explanations/risk/1?lang=fr", headers=h).status_code == 422
    assert client.post(f"/api/v1/alerts/{huge}/read", headers=h).status_code in (404, 422)
    ha = login(client, "auditor@medrelay.demo")
    assert client.get(f"/api/v1/audit?user_id={huge}", headers=ha).status_code in (200, 422)


def test_pharmacist_scope_explanations_and_briefing(client: TestClient, db_session: Session) -> None:
    w = build_world(db_session)
    hp = login(client, "pharmacist.a@medrelay.demo")
    # proposal B -> A touches A; proposal WH -> C does not
    assert client.get(f"/api/v1/explanations/proposal/{w['proposals'][0]}", headers=hp).status_code == 200
    assert client.get(f"/api/v1/explanations/proposal/{w['proposals'][1]}", headers=hp).status_code == 404
    assert client.get(f"/api/v1/explanations/expiry/{w['expiry'][0]}", headers=hp).status_code == 404
    b = build_briefing(db_session, "en", scope_facility_id=w["fac"]["A"])
    for it in b["items"]:
        assert it["facility"] is None or it["facility"]["id"] == w["fac"]["A"]


def test_dashboard_matches_expiry_endpoint(client: TestClient, db_session: Session) -> None:
    build_world(db_session)
    h = login(client, "officer@medrelay.demo")
    d = client.get("/api/v1/dashboard/summary", headers=h).json()
    e = client.get("/api/v1/expiry", headers=h)
    if e.status_code == 200:  # Engines I router present
        assert d["kpis"]["expiry_value_30d_inr"] == e.json()["value_at_risk_30d_inr"]
    assert all(re.match(r"^\d{4}-\d{2}-\d{2}", a["sim_date"] or "2026-01-01") for a in d["activity"])
