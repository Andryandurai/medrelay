"""Tamil copilot answers: the facility / medicine phrases ("X இல்", "Y க்கு") are separate words, wherever the
template puts them (after the noun in the risk list, at the start of the expiry and purchase sentences).

Regression for the judge review of 10 Dec: the risk list read "...அபாயங்கள்<facility> இல் . மிக அவசரமானவை".
"""

from __future__ import annotations

from typing import Any

from app.engines.copilot import tools as T
from app.engines.copilot.answer import answer
from app.engines.copilot.nlu import Catalogue, parse
from app.tests.depth_copilot.conftest import fac, user


def _text(session: Any, who: str, q: str) -> str:
    cat = Catalogue.from_session(session)
    ctx = T.ToolContext(session, user(session, who), "ta")
    return answer(ctx, parse(q, cat, "ta"), cat).text()


def _clean(text: str) -> None:
    assert text and text == text.strip(), repr(text)
    assert "  " not in text, repr(text)
    assert " ." not in text and " ," not in text, repr(text)


def test_tamil_risk_list_separates_the_facility_phrase(cp_session: Any) -> None:
    f = fac(cp_session, "A")
    text = _text(cp_session, "officer", f"{f.name} இல் எந்த மருந்துகள் அபாயத்தில் உள்ளன?")
    _clean(text)
    assert f" {f.name} இல்" in text, text
    assert f"{f.name} இல் ." not in text, text


def test_tamil_expiry_and_purchase_sentences_start_cleanly(cp_session: Any) -> None:
    f = fac(cp_session, "A")
    expiry = _text(cp_session, "officer", f"{f.name} இல் காலாவதி அபாயத்தில் உள்ள தொகுதிகள்")
    _clean(expiry)
    assert expiry.startswith(f"{f.name} இல் "), expiry
    network = _text(cp_session, "officer", "காலாவதி அபாயத்தில் உள்ள தொகுதிகள்")
    _clean(network)
    purchase = _text(cp_session, "pharmacist.a", "2 லட்சம் பட்ஜெட்டில் என்ன வாங்க வேண்டும்?")
    _clean(purchase)
    assert purchase.startswith(f"{f.name} க்கு "), purchase
