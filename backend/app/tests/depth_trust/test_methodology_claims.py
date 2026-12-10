"""The "How it works" cards describe the engines that actually ship (honesty review, 10 Dec).

* Forecasting: per-series selection + split-conformal bands, not the old "empirical residual quantiles".
* Signals: the live precision / recall are labelled as the SELECTED detector's, the stored OUTBREAK rows' scores
  sit next to them, and the spike window is not passed off as the outbreak evaluation window.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import EngineRun
from app.engines.common import get_sim_state
from app.tests.conftest import login


def _engines(tclient: TestClient) -> dict[str, dict[str, Any]]:
    body = tclient.get("/api/v1/methodology", headers=login(tclient, "auditor@medrelay.demo")).json()
    return {e["key"]: e for e in body["engines"]}


def test_forecasting_card_names_selection_and_conformal_bands(tclient: TestClient) -> None:
    f = _engines(tclient)["forecasting"]
    text = " ".join([f["technique"], *f["formulas"], *f["validation"]])
    assert "split-conformal" in text and ">= 5%" in text and "Diebold-Mariano" in text
    assert "CRPS" in text and "pinball" in text
    assert "empirical residual quantiles" not in text


def test_signals_card_attributes_its_numbers(tclient: TestClient, tdb: Session) -> None:
    s = _engines(tclient)["signals"]
    live = s["live"]
    run = tdb.get(EngineRun, get_sim_state(tdb).latest_run_id)
    assert run is not None
    summ = next(st["summary"] for st in run.steps if st["name"] == "spikes")
    for old in ("precision", "recall", "eval_days"):
        assert old not in live, old
    assert live["selected"] == summ["method"]
    assert live["selected_precision"] == summ["precision"] and live["selected_recall"] == summ["recall"]
    assert live["spike_window_days"] == summ["eval_days"]
    assert live["stored_precision"] == summ["stored_eval"]["precision"]
    assert live["stored_false_alarms"] == summ["stored_eval"]["false_alarms"]
    assert live["outbreak_eval_start"] == summ["outbreak_eval_start"]
    assert live["outbreak_eval_end"] < run.sim_date.isoformat()
    text = " ".join([s["technique"], *s["formulas"], *s["validation"]])
    assert "four detectors" in s["technique"] and "EWMA" in text and "CUSUM" in text
    assert "in-sample" in text and "anti-conservative" in text
