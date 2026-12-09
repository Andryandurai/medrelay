"""Reviewer: every subject x language renders real text whose numbers pass the guard (no 'None', no blanks)."""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import PurchaseSuggestion, StockoutRisk
from app.engines.explain import build_briefing, get_explanation, numeric_guard
from app.tests.insights.world import build_world

DANGLING = re.compile(r"(\s[,.;:])|(\(\s*\))|(\bNone\b)|(\{\{)|(\s{2,})")


@pytest.mark.parametrize("lang", ["en", "ta", "hi"])
def test_render_matrix(db_session: Session, lang: str) -> None:
    w = build_world(db_session)
    subjects = [("risk", r) for r in w["risks"]] + [("proposal", p) for p in w["proposals"]]
    subjects += [("proposal", w["in_transit"])] + [("expiry", e) for e in w["expiry"]]
    subjects += [("suggestion", s) for s in db_session.scalars(select(PurchaseSuggestion.id))]
    for st, sid in subjects:
        out = get_explanation(db_session, st, sid, lang)
        assert out["headline"] and out["text"], (st, sid)
        assert not DANGLING.search(out["text"]), (st, sid, out["text"])
        assert numeric_guard.check(out["text"], out["facts"]).ok, (st, sid, out["text"])
        assert numeric_guard.check(out["headline"], out["facts"]).ok, (st, sid, out["headline"])
        assert all(d["value"] not in ("", "None") for d in out["drivers"]), out["drivers"]


@pytest.mark.parametrize("lang", ["en", "ta", "hi"])
def test_briefing_empty(db_session: Session, lang: str) -> None:
    b = build_briefing(db_session, lang)
    assert b["headline"] and b["items"] == [] and b["run_id"] is None


@pytest.mark.parametrize("lang", ["en", "ta", "hi"])
def test_briefing_scoped_and_no_risks(db_session: Session, lang: str) -> None:
    w = build_world(db_session)
    b = build_briefing(db_session, lang, scope_facility_id=w["fac"]["C"])
    assert b["headline"] and all(i["facility"] is None or i["facility"]["id"] == w["fac"]["C"] for i in b["items"])
    for r in db_session.scalars(select(StockoutRisk)):
        r.level = "LOW"
    db_session.commit()
    b = build_briefing(db_session, lang)
    assert b["headline"] and all(i["text"] for i in b["items"])
