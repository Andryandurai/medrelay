"""Error paths of the engine pipeline and the transfer service (the branches the happy-path tests skip).

Pipeline contract (app/engines/pipeline.py): a missing step module is "skipped", a module without run_step is
"skipped", a step that raises is "error" while later steps still run (run PARTIAL; FAILED if every step failed),
and a failing step's partial writes are rolled back (savepoint) while the run itself is still recorded.
"""

from __future__ import annotations

import sys
import types
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AuditLog, EngineRun, SimState, TransferProposal, User
from app.engines import pipeline
from app.services import transfers as svc
from app.tests.api_contract_rbac.conftest import SeedIds, must


def _module(name: str, fn: Any = None) -> types.ModuleType:
    mod = types.ModuleType(name)
    if fn is not None:
        mod.run_step = fn  # type: ignore[attr-defined]
    return mod


@pytest.fixture
def fake_steps(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[str]]:
    calls: dict[str, list[str]] = {"ran": []}

    def ok(ctx: pipeline.PipelineContext) -> dict[str, Any]:
        calls["ran"].append("ok")
        return {"run_id": ctx.run_id}

    def boom(ctx: pipeline.PipelineContext) -> dict[str, Any]:
        calls["ran"].append("boom")
        ctx.session.add(AuditLog(action="SHOULD_BE_ROLLED_BACK", entity="test", entity_id="1"))
        ctx.session.flush()
        raise RuntimeError("simulated step failure")

    monkeypatch.setitem(sys.modules, "params_fake.ok", _module("params_fake.ok", ok))
    monkeypatch.setitem(sys.modules, "params_fake.boom", _module("params_fake.boom", boom))
    monkeypatch.setitem(sys.modules, "params_fake.no_run_step", _module("params_fake.no_run_step"))
    return calls


def test_pipeline_records_skips_errors_and_keeps_going(fresh_session: Session, fake_steps: dict,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    s = fresh_session
    monkeypatch.setattr(pipeline, "STEPS", [
        ("missing", "params_fake.not_there"), ("ok1", "params_fake.ok"), ("boom", "params_fake.boom"),
        ("nostep", "params_fake.no_run_step"), ("ok2", "params_fake.ok"),
    ])
    run = pipeline.run_pipeline(s, trigger="test")
    by = {st["name"]: st for st in run.steps}
    assert by["missing"]["status"] == "skipped" and by["nostep"]["status"] == "skipped"
    assert by["nostep"]["error"] == "no run_step"
    assert by["boom"]["status"] == "error" and by["boom"]["error"] == "RuntimeError"  # no exception text
    assert by["ok1"]["status"] == by["ok2"]["status"] == "ok" and by["ok2"]["summary"] == {"run_id": run.id}
    assert fake_steps["ran"] == ["ok", "boom", "ok"]  # later steps still ran
    assert run.status == "PARTIAL" and run.finished_at is not None and must(run.duration_ms) >= 0
    assert must(s.get(SimState, 1)).latest_run_id == run.id
    # the failing step's writes were rolled back to its savepoint
    assert s.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "SHOULD_BE_ROLLED_BACK")) == 0


def test_pipeline_all_failed_and_only_filter(fresh_session: Session, fake_steps: dict,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    s = fresh_session
    monkeypatch.setattr(pipeline, "STEPS", [("b1", "params_fake.boom"), ("b2", "params_fake.boom"),
                                            ("ok", "params_fake.ok")])
    assert pipeline.run_pipeline(s, trigger="test", only=["b1", "b2"]).status == "FAILED"
    run = pipeline.run_pipeline(s, trigger="test", only=["ok"])
    assert run.status == "OK" and [st["name"] for st in run.steps] == ["ok"]
    # pruning keeps the run log but limits the per-run output tables to KEEP_RUNS runs
    assert must(s.scalar(select(func.count()).select_from(EngineRun))) >= 3


def test_pipeline_reraises_unrelated_import_errors(fresh_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_import(name: str) -> types.ModuleType:
        raise ModuleNotFoundError("No module named 'some_dependency'", name="some_dependency")

    monkeypatch.setattr(pipeline, "STEPS", [("dep", "params_fake.dep")])
    monkeypatch.setattr(pipeline.importlib, "import_module", fake_import)
    with pytest.raises(ModuleNotFoundError):
        pipeline.run_pipeline(fresh_session, trigger="test")


# ------------------------------------------------------------------------- transfer service error branches
def _user(s: Session, email: str) -> User:
    return s.scalars(select(User).where(User.email == email)).one()


def test_transfer_service_permission_and_input_errors(fresh_session: Session, seed_ids: SeedIds) -> None:
    s, pid = fresh_session, seed_ids.p_x_ba
    officer, auditor = _user(s, "officer@medrelay.demo"), _user(s, "auditor@medrelay.demo")
    ph_a, ph_b = _user(s, "pharmacist.a@medrelay.demo"), _user(s, "pharmacist.b@medrelay.demo")
    warehouse = _user(s, "warehouse@medrelay.demo")
    with pytest.raises(svc.NotFound):
        svc.approve(s, 999_999, officer)
    with pytest.raises(svc.Forbidden):
        svc.approve(s, pid, auditor)  # no proposal:approve
    with pytest.raises(svc.BadRequest):
        svc.reject(s, pid, officer, "   ")
    with pytest.raises(svc.BadRequest):
        svc.cancel(s, pid, officer, "")
    with pytest.raises(svc.Forbidden):
        svc.cancel(s, pid, warehouse, "not mine")  # neither approver nor requester
    with pytest.raises(svc.Forbidden):
        svc.edit_qty(s, pid, ph_a, 10)  # no proposal:edit
    with pytest.raises(svc.BadRequest):
        svc.edit_qty(s, pid, officer, 0)
    with pytest.raises(svc.Forbidden):
        svc.create_request(s, ph_a, seed_ids.med["X"], seed_ids.fac["C"], seed_ids.fac["B"], 1)  # not own facility
    with pytest.raises(svc.BadRequest):
        svc.create_request(s, officer, seed_ids.med["X"], seed_ids.fac["C"], seed_ids.fac["A"], 0)
    with pytest.raises(svc.NotFound):
        svc.create_request(s, officer, seed_ids.med["X"], 999_999, seed_ids.fac["A"], 1)
    # facility rules for dispatch / receive (permission held, wrong facility)
    svc.approve(s, pid, officer)
    with pytest.raises(svc.Forbidden):
        svc.dispatch(s, pid, ph_a)  # receiver, not donor
    with pytest.raises(svc.Forbidden):
        svc.dispatch(s, pid, warehouse)
    svc.dispatch(s, pid, ph_b)
    with pytest.raises(svc.Forbidden):
        svc.receive(s, pid, ph_b)  # donor, not receiver
    s.rollback()


def test_officer_threshold_and_short_receipt(fresh_session: Session, seed_ids: SeedIds) -> None:
    s, pid = fresh_session, seed_ids.p_x_ba
    officer, admin = _user(s, "officer@medrelay.demo"), _user(s, "admin@medrelay.demo")
    p = must(s.get(TransferProposal, pid))
    p.value_inr = 1_000_000.0  # above the officer approval threshold
    s.flush()
    with pytest.raises(svc.Forbidden, match="threshold"):
        svc.approve(s, pid, officer)
    ctx = svc.out_context(s, [p])
    assert "approve" not in svc.allowed_actions(officer, p, ctx.params)
    assert "approve" in svc.allowed_actions(admin, p, ctx.params)
    svc.approve(s, pid, admin)
    svc.dispatch(s, pid, admin)
    p = svc.receive(s, pid, admin, received_qty=p.qty - 3)
    out = svc.one_out(s, p, admin)
    assert out["mismatch"] is True and out["received_qty"] == p.qty - 3
    assert {"transfer.receive"} <= set(s.scalars(select(AuditLog.action).where(AuditLog.entity_id == str(pid))))
    s.rollback()


def test_auto_progress_receives_due_transfers_and_expires_stale_proposals(fresh_session: Session,
                                                                          seed_ids: SeedIds) -> None:
    s, pid = fresh_session, seed_ids.p_x_ba
    svc.approve(s, pid, None)
    p = svc.dispatch(s, pid, None)
    today = must(must(s.get(SimState, 1)).current_sim_date)
    later = must(p.eta_sim_date) + timedelta(days=5)
    events = svc.auto_progress(s, later)
    kinds = {e["type"] for e in events}
    assert "TRANSFER_RECEIVED" in kinds and "PROPOSAL_EXPIRED" in kinds
    assert must(s.get(TransferProposal, pid)).status in ("RECEIVED", "CLOSED")
    still = s.scalar(select(func.count()).select_from(TransferProposal).where(TransferProposal.status == "PROPOSED"))
    assert still == 0  # every engine proposal was older than the 48 simulated hours
    assert today < later
    s.rollback()
