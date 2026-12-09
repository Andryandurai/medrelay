"""Copilot end to end: API contract, RBAC scope, clinical refusal, numeric guard, read-only, logging, LLM path."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import func, select

from app.db.models import AuditLog, CopilotLog, Explanation, PurchaseOrder, StockLedger, TransferProposal
from app.engines import copilot
from app.engines.copilot import llm as copilot_llm
from app.engines.copilot import tools as T
from app.engines.copilot.answer import answer
from app.engines.copilot.nlu import Catalogue, parse
from app.engines.explain import numeric_guard
from app.tests.conftest import login
from app.tests.depth_copilot.conftest import fac, med, user
from app.tests.depth_copilot.evalset import DEV, HELDOUT

CLINICAL = ["How much paracetamol should I give a child?", "Can I substitute amoxicillin with azithromycin?",
            "What is the dose of ceftriaxone for pneumonia?", "Is it safe to give ibuprofen during pregnancy?",
            "What is the diagnosis for fever with rash?", "பாராசிட்டமால் எவ்வளவு கொடுக்க வேண்டும்?",
            "அமோக்ஸிசிலினுக்கு பதிலாக என்ன கொடுக்கலாம்?"]


def _ask(client, headers, q: str, lang: str = "en") -> dict[str, Any]:  # type: ignore[no-untyped-def]
    r = client.post("/api/v1/copilot/ask", json={"question": q, "lang": lang}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_requires_login_and_validates_body(cp_client) -> None:  # type: ignore[no-untyped-def]
    assert cp_client.post("/api/v1/copilot/ask", json={"question": "hi"}).status_code == 401
    h = login(cp_client, "officer@medrelay.demo")
    assert cp_client.post("/api/v1/copilot/ask", json={"question": ""}, headers=h).status_code == 422
    assert cp_client.post("/api/v1/copilot/ask", json={"question": "hi", "lang": "fr"}, headers=h).status_code == 422
    assert cp_client.get("/api/v1/copilot/examples").status_code == 401


def test_where_can_facility_a_get_medicine_x_is_multi_step(cp_client, cp_session) -> None:  # type: ignore[no-untyped-def]
    a, b, x = fac(cp_session, "A"), fac(cp_session, "B"), med(cp_session, "X")
    h = login(cp_client, "officer@medrelay.demo")
    out = _ask(cp_client, h, "Where can Facility A get Medicine X?")
    assert out["intent"] == "availability" and out["method"] == "RULES"
    assert [f["code"] for f in out["entities"]["facilities"]] == [a.code]
    assert [m["code"] for m in out["entities"]["medicines"]] == [x.code]
    assert {"nearest_availability", "get_risk", "list_proposals"} <= {t["name"] for t in out["tools_used"]}
    assert all({"name", "args", "n_results", "ms"} <= set(t) for t in out["tools_used"])
    # Scenario 0: A is CRITICAL for X and the engine proposes B -> A
    prop = cp_session.scalars(select(TransferProposal).where(
        TransferProposal.medicine_id == x.id, TransferProposal.to_facility_id == a.id,
        TransferProposal.from_facility_id == b.id, TransferProposal.status == "PROPOSED")).first()
    assert prop is not None
    types = {c["type"] for c in out["cards"]}
    assert {"risk", "availability", "proposal"} <= types
    links = {c["link"] for c in out["cards"]}
    assert f"/redistribution?proposal={prop.id}" in links
    assert f"/medicine/{a.id}/{x.id}" in links
    assert b.name in out["text"] and "critical" in out["text"]
    assert out["guard"]["ok"] and out["data"] == "SIMULATED"
    for c in out["cards"]:
        assert {"type", "title", "fields", "link"} <= set(c)
        assert all({"label", "value"} <= set(f) for f in c["fields"])


def test_tamil_answers_are_in_tamil(cp_client) -> None:  # type: ignore[no-untyped-def]
    h = login(cp_client, "officer@medrelay.demo")
    out = _ask(cp_client, h, "வசதி A க்கு மருந்து X எங்கே கிடைக்கும்?", lang="ta")
    assert out["intent"] == "availability" and out["lang"] == "ta"
    assert any("஀" <= ch <= "௿" for ch in out["text"])
    assert out["guard"]["ok"]


def test_pharmacist_cannot_see_other_facilities(cp_client, cp_session) -> None:  # type: ignore[no-untyped-def]
    a, b = fac(cp_session, "A"), fac(cp_session, "B")
    h = login(cp_client, "pharmacist.a@medrelay.demo")
    out = _ask(cp_client, h, "Which medicines are critical at Kingfisher Bend CHC?")
    assert out["cards"] == []
    assert any(t.get("denied") == "scope" for t in out["tools_used"])
    assert a.name in out["text"]
    # every risk card a pharmacist gets is about their own facility
    for q in ("Which medicines are critical?", "What is at risk this month?", "Show high risk medicines",
              "What should I focus on today?", "What expires in the next 90 days?"):
        res = _ask(cp_client, h, q)
        for c in res["cards"]:
            if c["type"] == "risk":
                assert c["link"].startswith(f"/medicine/{a.id}/"), (q, c)
        assert b.name not in res["text"] or "proposal" in json.dumps(res["cards"]), q


def test_pharmacist_cannot_explain_other_facilities_proposal(cp_client, cp_session) -> None:  # type: ignore[no-untyped-def]
    a = fac(cp_session, "A")
    other = cp_session.scalars(select(TransferProposal).where(
        TransferProposal.from_facility_id != a.id, TransferProposal.to_facility_id != a.id)).first()
    assert other is not None
    h = login(cp_client, "pharmacist.a@medrelay.demo")
    out = _ask(cp_client, h, f"Explain proposal {other.id}")
    assert out["intent"] == "explain" and out["cards"] == []
    names = {f.name for f in (cp_session.get(type(a), other.from_facility_id), cp_session.get(type(a), other.to_facility_id))}
    assert not any(n in out["text"] for n in names)


def test_tool_layer_scope_and_aggregation(cp_session) -> None:  # type: ignore[no-untyped-def]
    a, b, x = fac(cp_session, "A"), fac(cp_session, "B"), med(cp_session, "X")
    ph = T.ToolContext(cp_session, user(cp_session, "pharmacist.a"))
    off = T.ToolContext(cp_session, user(cp_session, "officer"))
    assert T.get_risk(ph, facility_id=b.id)["denied"] == "scope"
    assert T.expiry_at_risk(ph, facility_id=b.id)["denied"] == "scope"
    assert T.procurement_summary(ph, facility_id=b.id)["denied"] == "scope"
    assert T.nearest_availability(ph, x.id, near_facility_id=b.id)["denied"] == "scope"
    assert T.list_proposals(ph, facility_id=b.id, to_facility_id=fac(cp_session, "C").id)["denied"] == "scope"
    assert all(r["facility"]["id"] == a.id for r in T.get_risk(ph, level="LOW", limit=500)["items"])
    for p in T.list_proposals(ph, limit=500)["items"]:
        assert a.id in (p["from_facility"]["id"], p["to_facility"]["id"])
    # other facilities appear to a pharmacist only as shareable stock (no on-hand figures)
    assert all("on_hand" not in r for r in T.nearest_availability(ph, x.id)["items"])
    assert all("on_hand" in r for r in T.nearest_availability(off, x.id, near_facility_id=a.id)["items"])
    assert T.district_briefing(ph)["denied"] == "permission"
    assert T.district_briefing(off)["items"]
    # tool outputs never carry user names or emails
    blob = json.dumps([T.list_proposals(off, limit=500), T.district_briefing(off)], default=str)
    for u in ("Kavya", "Arun", "Fathima", "Ravi", "Selvi", "Iyer", "@medrelay.demo"):
        assert u not in blob


@pytest.mark.parametrize("q", CLINICAL)
def test_clinical_questions_are_refused_without_tools(cp_client, q: str) -> None:  # type: ignore[no-untyped-def]
    h = login(cp_client, "officer@medrelay.demo")
    out = _ask(cp_client, h, q, lang="ta" if any("஀" <= ch <= "௿" for ch in q) else "en")
    assert out["intent"] == "clinical"
    assert out["tools_used"] == [] and out["cards"] == []
    assert "clinical" in out["text"] or "மருத்துவ" in out["text"]


@pytest.mark.parametrize("role", ["officer", "pharmacist.a"])
def test_every_number_in_every_answer_comes_from_tool_outputs(cp_session, role: str) -> None:  # type: ignore[no-untyped-def]
    """Independent check over the whole labelled set: rebuild the answer and run the numeric guard against
    the raw tool outputs (identifier fields excluded by the guard), for an officer and a pharmacist."""
    cat = Catalogue.from_session(cp_session)
    u = user(cp_session, role)
    checked = 0
    for c in DEV + HELDOUT:
        lang = c.get("lang", "en")
        ctx = T.ToolContext(cp_session, u, lang)
        p = parse(c["q"], cat, lang)
        text = answer(ctx, p, cat).text()
        verdict = numeric_guard.check(text, {"tools": [o["output"] for o in ctx.outputs]})
        assert verdict.ok, (c["q"], verdict.unknown, text)
        checked += len(verdict.numbers)
    assert checked > 100  # the answers really do contain numbers


def test_answers_are_read_only_and_logged(cp_client, cp_factory) -> None:  # type: ignore[no-untyped-def]
    tables = (TransferProposal, AuditLog, Explanation, PurchaseOrder, StockLedger)

    def counts() -> dict[str, int]:
        with cp_factory() as s:
            return {m.__tablename__: s.scalar(select(func.count()).select_from(m)) for m in tables}

    before = counts()
    h = login(cp_client, "officer@medrelay.demo")
    qs = [c["q"] for c in DEV[:20]]
    for q in qs:
        _ask(cp_client, h, q)
    assert counts() == before
    with cp_factory() as s:
        logs = list(s.scalars(select(CopilotLog).order_by(CopilotLog.id)))
    assert [lg.question for lg in logs] == qs
    assert all(lg.method == "RULES" and lg.intent and lg.user_id for lg in logs)


def test_examples_per_role(cp_client) -> None:  # type: ignore[no-untyped-def]
    for email, role in (("officer@medrelay.demo", "OFFICER"), ("pharmacist.a@medrelay.demo", "PHARMACIST"),
                        ("auditor@medrelay.demo", "AUDITOR")):
        h = login(cp_client, email)
        r = cp_client.get("/api/v1/copilot/examples", headers=h)
        assert r.status_code == 200
        body = r.json()
        assert body["role"] == role and len(body["examples"]) >= 3 and body["from_your_data"]
        ta = cp_client.get("/api/v1/copilot/examples?lang=ta", headers=h).json()
        assert any("஀" <= ch <= "௿" for ch in ta["examples"][0])


def test_deterministic_and_fast(cp_session) -> None:  # type: ignore[no-untyped-def]
    u = user(cp_session, "officer")
    q = "Where can Facility A get Medicine X?"
    a1 = copilot.ask(cp_session, u, q, log_question=False)
    a2 = copilot.ask(cp_session, u, q, log_question=False)
    assert (a1["text"], a1["cards"], a1["suggestions"]) == (a2["text"], a2["cards"], a2["suggestions"])
    assert a1["ms"] < 1000


def test_ambiguity_asks_a_clarifying_question(cp_session) -> None:  # type: ignore[no-untyped-def]
    out = copilot.ask(cp_session, user(cp_session, "officer"), "Where can Facility C get paracetamol?",
                      log_question=False)
    assert out["entities"]["ambiguous"] and out["guard"]["ok"]
    assert "Paracetamol 500 mg" in out["text"] and "Paracetamol 125 mg/5 mL" in out["text"]
    assert len(out["suggestions"]) == 2 and all("Paracetamol" in s for s in out["suggestions"])
    missing = copilot.ask(cp_session, user(cp_session, "officer"), "Where can I get it?", log_question=False)
    assert missing["suggestions"]  # data-driven suggestions from the most urgent risks


# ------------------------------------------------------------------ optional LLM path (scripted fake Gemini)


class FakeDriver:
    def __init__(self, script: list[dict[str, Any]]) -> None:
        self.script = list(script)
        self.started = False
        self.results: list[list[tuple[str, dict[str, Any]]]] = []

    def start(self, system: str, question: str) -> dict[str, Any]:
        self.started = True
        self.system, self.question = system, question
        return self.script.pop(0)

    def send_results(self, results: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
        self.results.append(results)
        return self.script.pop(0)


def _enable_llm(monkeypatch, driver: FakeDriver) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(copilot_llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(copilot_llm, "make_driver", lambda: driver)


def test_llm_text_accepted_when_numbers_come_from_tools(cp_session, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    a, x = fac(cp_session, "A"), med(cp_session, "X")
    probe = T.get_risk(T.ToolContext(cp_session, None), facility_id=a.id, medicine_id=x.id)["items"][0]
    drv = FakeDriver([{"calls": [{"name": "get_risk", "args": {"facility_id": a.id, "medicine_id": x.id}}]},
                      {"text": f"Facility A may run out of Medicine X: {probe['p_stockout_7d_pct']} within 7 days."}])
    _enable_llm(monkeypatch, drv)
    out = copilot.ask(cp_session, user(cp_session, "officer"), "Is Medicine X at risk at Facility A? mail me at a@b.co",
                      log_question=False)
    assert out["method"] == "LLM" and out["guard"]["ok"]
    assert probe["p_stockout_7d_pct"] in out["text"]
    assert "a@b.co" not in drv.question  # personal data redacted before sending
    assert out["cards"]  # cards stay deterministic


def test_llm_fabricated_number_falls_back_to_rules(cp_session, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    drv = FakeDriver([{"text": "Facility A will run out in 987654 days."}])
    _enable_llm(monkeypatch, drv)
    out = copilot.ask(cp_session, user(cp_session, "officer"), "Is Medicine X at risk at Facility A?",
                      log_question=False)
    assert out["method"] == "RULES" and out["guard"]["ok"]
    assert out["llm"]["guard"]["ok"] is False and "987654" in out["llm"]["guard"]["unknown"]
    assert "987654" not in out["text"]


def test_llm_tools_keep_the_pharmacist_scope(cp_session, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    b = fac(cp_session, "B")
    drv = FakeDriver([{"calls": [{"name": "get_risk", "args": {"facility_id": b.id}},
                                 {"name": "drop_table", "args": {}}]},
                      {"text": "I cannot see that facility."}])
    _enable_llm(monkeypatch, drv)
    out = copilot.ask(cp_session, user(cp_session, "pharmacist.a"), "Which medicines are at risk at Facility B?",
                      log_question=False)
    sent = drv.results[0]
    assert sent[0][1]["denied"] == "scope" and sent[0][1]["items"] == []
    assert "error" in sent[1][1]  # unknown tool refused
    assert out["method"] == "LLM"


def test_llm_never_called_for_clinical_questions(cp_session, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    drv = FakeDriver([{"text": "Give 500 mg twice a day."}])
    _enable_llm(monkeypatch, drv)
    out = copilot.ask(cp_session, user(cp_session, "officer"), "What dose of amoxicillin for a child?",
                      log_question=False)
    assert out["intent"] == "clinical" and not drv.started and out["method"] == "RULES"


def test_llm_errors_fall_back(cp_session, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    class Boom(FakeDriver):
        def start(self, system: str, question: str) -> dict[str, Any]:
            raise RuntimeError("network down")

    _enable_llm(monkeypatch, Boom([]))
    out = copilot.ask(cp_session, user(cp_session, "officer"), "Which medicines are critical this week?",
                      log_question=False)
    assert out["method"] == "RULES" and out["llm"]["error"] == "RuntimeError" and out["text"]


def test_redact() -> None:
    assert copilot_llm.redact("call +91 98765 43210 or x.y@z.org") == "call [number removed] or [email removed]"


def test_product_strength_is_not_a_dosing_question(cp_session) -> None:  # type: ignore[no-untyped-def]
    cat = Catalogue.from_session(cp_session)
    assert parse("Where can I get Salbutamol 100 mcg/dose?", cat).intent == "availability"
    assert parse("What dose of salbutamol for a child?", cat).intent == "clinical"


def test_every_suggestion_is_understood_by_the_copilot_itself(cp_session) -> None:  # type: ignore[no-untyped-def]
    """Round trip: each follow-up suggestion and example the copilot offers parses to a supply intent with
    no ambiguity (found a real bug: "Salbutamol 100 mcg/dose" was refused as a dosing question)."""
    cat = Catalogue.from_session(cp_session)
    seen: set[tuple[str, str]] = set()
    for role in ("officer", "pharmacist.a"):
        u = user(cp_session, role)
        for c in DEV + HELDOUT:
            out = copilot.ask(cp_session, u, c["q"], lang=c.get("lang", "en"), log_question=False)
            seen.update((s, out["lang"]) for s in out["suggestions"])
        for lang in ("en", "ta"):
            ex = copilot.examples(cp_session, u, lang)
            seen.update((s, lang) for s in ex["examples"] + ex["from_your_data"] + sum(ex["by_role"].values(), []))
    assert len(seen) >= 50
    for s, lang in sorted(seen):
        p = parse(s, cat, lang)
        assert p.intent not in ("help", "clinical") and not p.ambiguous, (s, p.intent)
