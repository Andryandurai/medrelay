"""Template explanations for risks, proposals, expiry and suggestions: facts, languages, scope and wording."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Explanation, StockoutRisk, TransferProposal
from app.engines.explain import get_explanation, numeric_guard, run_step
from app.engines.explain.render import fmt_inr, fmt_int, render
from app.tests.conftest import login
from app.tests.insights.world import build_world, ctx_for

TAMIL = re.compile(r"[஀-௿]")


def test_every_risk_and_proposal_gets_an_explanation(db_session: Session) -> None:
    build_world(db_session)
    for r in db_session.scalars(select(StockoutRisk)):
        out = get_explanation(db_session, "risk", r.id, "en")
        assert out["text"] and out["headline"] and out["method"] == "TEMPLATE"
        assert out["run_id"] == r.run_id
        # template texts only use numbers from the facts
        assert numeric_guard.check(out["text"], out["facts"]).ok, out["text"]
    for p in db_session.scalars(select(TransferProposal)):
        out = get_explanation(db_session, "proposal", p.id, "en")
        assert out["text"] and {f["id"] for f in out["affected_facilities"]} == {p.from_facility_id, p.to_facility_id}
        assert numeric_guard.check(out["text"], out["facts"]).ok, out["text"]


def test_run_step_writes_template_explanations(db_session: Session) -> None:
    w = build_world(db_session)
    summary = run_step(ctx_for(db_session))
    assert summary["explained"]["risk"] == 3  # 2 CRITICAL + 1 HIGH
    assert summary["explained"]["proposal"] == 2
    assert summary["explained"]["expiry"] == 2
    rows = list(db_session.scalars(select(Explanation)))
    assert all(r.method == "TEMPLATE" and r.text_en and r.text_ta for r in rows)
    assert {r.subject_id for r in rows if r.subject_type == "proposal"} == {str(i) for i in w["proposals"]}


def test_risk_facts_numbers_and_drivers(db_session: Session) -> None:
    w = build_world(db_session)
    out = get_explanation(db_session, "risk", w["risks"][0], "en")
    v = out["facts"]["values"]
    assert v["on_hand"] == {"value": 40, "unit": "capsule", "text": fmt_int(40)}
    assert v["p_stockout_7d"]["text"] == "88%"
    assert out["facts"]["flags"]["outbreak"] is True
    assert out["facts"]["transfer"]["qty"]["value"] == 300
    keys = {d["key"] for d in out["drivers"]}
    assert {"days_of_cover", "p_stockout_7d", "trend", "transfer", "ved"} <= keys
    assert all(set(d) == {"key", "label", "value", "tone"} for d in out["drivers"])
    assert out["recommended_actions"][0]["type"] == "OPEN_PROPOSAL"
    assert "88%" in out["text"] and "300" in out["text"]


def test_none_days_p50_and_empty_facts(db_session: Session) -> None:
    w = build_world(db_session)
    out = get_explanation(db_session, "risk", w["risks"][1], "en")  # days_p50 None
    assert "No stock-out is expected" in out["text"]
    head, body = render("risk", {}, "en")
    assert head and body
    head, body = render("risk", None, "ta")
    assert head and body
    head, body = render("proposal", {"values": {}}, "en")
    assert body


def test_tamil_template_renders(db_session: Session) -> None:
    w = build_world(db_session)
    for st, sid in (("risk", w["risks"][0]), ("proposal", w["proposals"][0]), ("expiry", w["expiry"][0])):
        out = get_explanation(db_session, st, sid, "ta")
        assert out["lang"] == "ta" and TAMIL.search(out["text"]), out["text"]
        assert numeric_guard.check(out["text"], out["facts"]).ok
        assert all(TAMIL.search(d["label"]) for d in out["drivers"])


def test_expiry_and_suggestion_explanations(db_session: Session) -> None:
    w = build_world(db_session)
    e = get_explanation(db_session, "expiry", w["expiry"][0], "en")
    assert fmt_inr(1475.0) in e["text"] and "LOT-B17" in e["text"]
    from app.db.models import PurchaseSuggestion

    sid = db_session.scalars(select(PurchaseSuggestion.id)).first()
    s = get_explanation(db_session, "suggestion", sid, "hi")
    assert s["text"] and s["method"] == "TEMPLATE"


def test_explanation_endpoint_template_scope_and_404(client: TestClient, db_session: Session) -> None:
    w = build_world(db_session)
    h = login(client, "officer@medrelay.demo")
    r = client.get(f"/api/v1/explanations/risk/{w['risks'][1]}", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["method"] == "TEMPLATE" and body["text"] and body["subject_type"] == "risk"
    assert set(body) >= {
        "subject_type",
        "subject_id",
        "run_id",
        "lang",
        "text",
        "method",
        "headline",
        "drivers",
        "affected_facilities",
        "recommended_actions",
        "facts",
    }
    assert client.get(f"/api/v1/explanations/proposal/{w['proposals'][0]}?lang=ta", headers=h).status_code == 200
    assert client.get("/api/v1/explanations/risk/999999", headers=h).status_code == 404
    assert client.get("/api/v1/explanations/nonsense/1", headers=h).status_code == 404
    # pharmacist A: own facility risk ok, facility C risk is out of scope
    hp = login(client, "pharmacist.a@medrelay.demo")
    assert client.get(f"/api/v1/explanations/risk/{w['risks'][0]}", headers=hp).status_code == 200
    assert client.get(f"/api/v1/explanations/risk/{w['risks'][1]}", headers=hp).status_code == 404
    assert client.get(f"/api/v1/explanations/risk/{w['risks'][0]}").status_code == 401


def test_sentences_are_separated(db_session: Session) -> None:
    w = build_world(db_session)
    for st, sid in (("proposal", w["proposals"][0]), ("risk", w["risks"][0])):
        for lang in ("en", "ta"):
            text = get_explanation(db_session, st, sid, lang)["text"]
            assert not re.search(r"[.][^\s.0-9,)\]]", text.replace("Medicine X ·", "").replace("கி.மீ", "km")), text


def test_pipeline_steps_ok_on_empty_db(db_session: Session) -> None:
    from app.engines.pipeline import run_pipeline

    run = run_pipeline(db_session, trigger="test", only=["explain", "notify"])
    steps = {s["name"]: s for s in run.steps}
    assert steps["explain"]["status"] == "ok" and steps["notify"]["status"] == "ok", run.steps


def test_hindi_templates_render(db_session: Session) -> None:
    from app.engines.explain import build_briefing

    w = build_world(db_session)
    deva = re.compile(r"[ऀ-ॿ]")
    for st, sid in (("risk", w["risks"][0]), ("proposal", w["proposals"][0]), ("expiry", w["expiry"][0])):
        out = get_explanation(db_session, st, sid, "hi")
        assert deva.search(out["text"]) and numeric_guard.check(out["text"], out["facts"]).ok, out["text"]
    b = build_briefing(db_session, "hi")
    assert deva.search(b["headline"]) and all(deva.search(i["text"]) for i in b["items"])


def test_out_of_stock_wording(db_session: Session) -> None:
    w = build_world(db_session)
    r = db_session.get(StockoutRisk, w["risks"][0])
    r.on_hand, r.days_of_cover, r.days_p50, r.days_p10 = 0, 0.0, 0.0, 0.0
    db_session.commit()
    for lang in ("en", "ta", "hi"):
        out = get_explanation(db_session, "risk", r.id, lang)
        assert "0.0" not in out["text"].split("(")[0], out["text"]
    assert "no Medicine X" in get_explanation(db_session, "risk", r.id, "en")["text"]
