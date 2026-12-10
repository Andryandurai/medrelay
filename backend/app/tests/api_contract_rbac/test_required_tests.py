"""Plan Section 13 ("Testing and quality gates"): each named test exists here BY NAME with real assertions.

test_rbac_matrix lives in test_rbac_matrix.py (with test_rbac_scope.py for facility scope). The slices also have
their own versions under other names (mapping table in docs/evaluation/testing.md); these tests re-check each
claim independently, mostly on the full Scenario-0 seed rather than on synthetic worlds.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import AuditLog, Batch, Facility, Medicine, Route, StockLedger, TransferProposal
from app.db.session import make_engine
from app.engines import procurement as proc
from app.engines.common import get_sim_date, rng_for
from app.engines.expiry import cumulative_demand, fefo_projection
from app.engines.params import load_params
from app.engines.risk import assess
from app.services import transfers as svc
from app.tests.api_contract_rbac.conftest import API, SeedIds, headers, must

H = 60  # forecast horizon (days) used by the risk engine


def _ledger_mismatches(s: Session) -> list[tuple[int, int, int]]:
    led = dict(s.execute(select(StockLedger.batch_id, func.sum(StockLedger.qty)).group_by(StockLedger.batch_id)).all())
    return [
        (b.id, b.qty_on_hand, int(led.get(b.id, 0)))
        for b in s.scalars(select(Batch))
        if int(led.get(b.id, 0)) != b.qty_on_hand
    ]


# --------------------------------------------------------------------------- test_scenario0_end_to_end
def test_scenario0_end_to_end(
    app_client: TestClient, tokens: dict[str, str], seed_ids: SeedIds, fresh_db: Path
) -> None:
    """The problem statement's table (plan 5.4) -> the expected risks, expiry, proposals, explanation, and the
    full human-in-the-loop lifecycle through the API with the right roles, audited and reconciled."""
    fac, med, c = seed_ids.fac, seed_ids.med, app_client

    def h(who: str) -> dict[str, str]:
        return headers(tokens, who)

    # Predict: stockout risk for the three shortages, none for the three donors
    risks = c.get(f"{API}/risks", headers=h("officer")).json()
    level = {(r["facility"]["id"], r["medicine"]["id"]): r for r in risks}
    assert level[(fac["A"], med["X"])]["level"] == "CRITICAL"  # 5 units at ~1.25/day
    assert level[(fac["B"], med["Y"])]["level"] == "CRITICAL"  # 10 units at ~2.5/day
    assert level[(fac["B"], med["Z"])]["level"] in ("CRITICAL", "HIGH")  # 15 units at ~1.5/day
    for f, m in (("B", "X"), ("A", "Y"), ("C", "Z")):
        assert level[(fac[f], med[m])]["level"] == "LOW", (f, m)
    x_at_a = level[(fac["A"], med["X"])]
    assert x_at_a["on_hand"] == 5 and x_at_a["days_p50"] is not None and x_at_a["days_p50"] <= 7

    # Expiry: X at B (30 days left) and Z at C (45 days) will expire unused -> TRANSFER
    exp = c.get(f"{API}/expiry", headers=h("officer")).json()
    rows = {(i["facility"]["id"], i["medicine"]["id"]): i for i in exp["items"]}
    for f, m in (("B", "X"), ("C", "Z")):
        row = rows[(fac[f], med[m])]
        assert row["units_at_risk"] > 0 and row["action"] == "TRANSFER", row
        assert 0 < row["units_at_risk"] <= row["qty_on_hand"]

    # Act: the three Scenario-0 proposals exist and pass every constraint check
    props = c.get(f"{API}/proposals", params={"status": "PROPOSED"}, headers=h("officer")).json()
    for m, a, b in (("X", "B", "A"), ("Y", "A", "B"), ("Z", "C", "B")):
        hits = [
            p
            for p in props
            if p["medicine"]["id"] == med[m] and p["from_facility"]["id"] == fac[a] and p["to_facility"]["id"] == fac[b]
        ]
        assert hits, f"missing Scenario-0 proposal {m}: {a} -> {b}"
        assert all(p["all_passed"] and p["source"] == "ENGINE" for p in hits)
        assert {ch["key"] for ch in hits[0]["constraint_checks"]} >= {
            "donor_safety_stock",
            "shelf_life_on_arrival",
            "usable_before_expiry",
            "cold_chain",
            "distance",
            "min_quantity",
        }

    # Explain: why is X critical at A (works with no API key: template)
    e = c.get(f"{API}/explanations/risk/{seed_ids.risk_x['A']}", headers=h("pharmacist_a")).json()
    assert e["method"] == "TEMPLATE" and e["text"] and e["drivers"] and e["recommended_actions"]

    # Human in the loop: only the authorised roles move the transfer X: B -> A along
    pid = seed_ids.p_x_ba
    assert c.post(f"{API}/proposals/{pid}/approve", headers=h("pharmacist_a")).status_code == 403
    assert c.post(f"{API}/proposals/{pid}/approve", headers=h("auditor")).status_code == 403
    r = c.post(f"{API}/proposals/{pid}/approve", headers=h("officer"))
    assert r.status_code == 200 and r.json()["status"] == "APPROVED", r.text
    assert c.post(f"{API}/transfers/{pid}/dispatch", headers=h("pharmacist_a")).status_code == 403  # receiver
    r = c.post(f"{API}/transfers/{pid}/dispatch", headers=h("pharmacist_b"))
    assert r.status_code == 200 and r.json()["status"] == "IN_TRANSIT", r.text
    qty = r.json()["qty"]

    def on_hand_x_at_a() -> int:
        inv = c.get(
            f"{API}/inventory", params={"facility_id": fac["A"], "medicine_id": med["X"]}, headers=h("pharmacist_a")
        ).json()
        return sum(row["on_hand"] for row in inv)

    before = on_hand_x_at_a()
    r = c.post(f"{API}/transfers/{pid}/receive", headers=h("pharmacist_a"))
    assert r.status_code == 200 and r.json()["status"] in ("RECEIVED", "CLOSED"), r.text
    assert r.json()["received_qty"] == qty and r.json()["mismatch"] is False
    assert on_hand_x_at_a() == before + qty

    # Audited, tamper-evident, reconciled
    audit = c.get(f"{API}/audit", params={"entity_id": str(pid)}, headers=h("auditor")).json()
    assert {"proposal.approve", "transfer.dispatch", "transfer.in_transit", "transfer.receive"} <= {
        a["action"] for a in audit
    }
    assert c.get(f"{API}/audit/verify", headers=h("auditor")).json()["ok"] is True
    pdf = c.get(f"{API}/transfers/{pid}/note.pdf", headers=h("pharmacist_b"))
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    from app.db.session import SessionLocal

    with SessionLocal() as s:
        assert _ledger_mismatches(s) == []


# --------------------------------------------------------------------------- test_ledger_reconciles
@settings(
    max_examples=6,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
@given(data=st.data())
def test_ledger_reconciles(data: st.DataObject, params_seed: Path) -> None:
    """(property) Whatever sequence of transfer actions runs (approve, dispatch, receive incl. short receipts,
    cancel, reject), the sum of ledger movements equals on-hand stock for EVERY batch, and none goes negative."""
    with tempfile.TemporaryDirectory(prefix="mr-ledger-") as tmp:
        work = Path(tmp) / "work.db"
        shutil.copyfile(params_seed, work)
        eng = make_engine("sqlite:///" + work.as_posix())
        try:
            with sessionmaker(bind=eng, expire_on_commit=False, future=True)() as s:
                ids = list(
                    s.scalars(
                        select(TransferProposal.id)
                        .where(TransferProposal.status == "PROPOSED")
                        .order_by(TransferProposal.id)
                    )
                )
                chosen = data.draw(st.lists(st.sampled_from(ids), min_size=1, max_size=6, unique=True), label="ids")
                for pid in chosen:
                    path = data.draw(
                        st.sampled_from(["reject", "cancel", "approve", "dispatch", "receive", "approve_cancel"]),
                        label=f"path {pid}",
                    )
                    try:
                        if path == "reject":
                            svc.reject(s, pid, None, "property test")
                            continue
                        if path == "cancel":
                            svc.cancel(s, pid, None, "property test")
                            continue
                        svc.approve(s, pid, None)
                        if path == "approve_cancel":
                            svc.cancel(s, pid, None, "property test")
                        if path in ("dispatch", "receive"):
                            svc.dispatch(s, pid, None)
                        if path == "receive":
                            qty = int(must(s.get(TransferProposal, pid)).qty)
                            got = data.draw(st.integers(0, qty), label=f"received {pid}")
                            svc.receive(s, pid, None, got)
                    except svc.ConstraintFailed:
                        s.rollback()  # a check failed now: nothing may have moved
                    s.commit()
                    assert _ledger_mismatches(s) == []
                assert s.scalar(select(func.count()).select_from(Batch).where(Batch.qty_on_hand < 0)) == 0
        finally:
            eng.dispose()


# --------------------------------------------------------------------------- test_redistribution_constraints
def test_redistribution_constraints(fresh_session: Session) -> None:
    """(property over every engine proposal of the seed) donor safety stock kept; usable before expiry; cold chain;
    distance; minimum quantity -- re-derived from the raw tables, not just from the stored check flags."""
    s = fresh_session
    params = load_params(s)
    sim_date = get_sim_date(s)
    facs = {f.id: f for f in s.scalars(select(Facility))}
    meds = {m.id: m for m in s.scalars(select(Medicine))}
    routes = {(r.from_facility_id, r.to_facility_id): r for r in s.scalars(select(Route))}
    props = list(
        s.scalars(
            select(TransferProposal).where(TransferProposal.status == "PROPOSED", TransferProposal.source == "ENGINE")
        )
    )
    assert len(props) >= 3
    for p in props:
        m, route = meds[p.medicine_id], routes[(p.from_facility_id, p.to_facility_id)]
        checks = {c["key"]: c for c in p.constraint_checks}
        assert all(c["passed"] for c in checks.values()), (p.id, checks)
        assert p.from_facility_id != p.to_facility_id and p.qty >= 1
        # distance / route
        assert route.available and route.distance_km <= params.max_transfer_km + 1e-9, p.id
        # minimum quantity: one pack, unless the whole need or the shareable stock is smaller
        v = checks["min_quantity"]["values"]
        assert p.qty >= min(m.pack_size * params.min_transfer_packs, v["need"], v["available"]), p.id
        # donor safety stock (whole donor position after this and other committed transfers)
        d = checks["donor_safety_stock"]["values"]
        donor_on_hand = s.scalar(
            select(func.coalesce(func.sum(Batch.qty_on_hand), 0)).where(
                Batch.facility_id == p.from_facility_id, Batch.medicine_id == p.medicine_id
            )
        )
        assert d["on_hand_before"] == donor_on_hand, p.id
        assert donor_on_hand - d["committed_out"] - p.qty >= d["safety_stock"] - 1e-9, p.id
        # shelf life on arrival and usable before expiry (the batch that would be sent)
        b = s.get(Batch, p.batch_id)
        assert b is not None and b.facility_id == p.from_facility_id and b.medicine_id == p.medicine_id
        transit = checks["shelf_life_on_arrival"]["values"]["transit_days"]
        assert (b.expiry_date - sim_date).days - transit >= params.min_remaining_shelf_days, p.id
        assert p.qty <= checks["usable_before_expiry"]["values"]["max_usable_units"], p.id
        # cold chain: only along cold-chain routes, to a working fridge, within the transit limit
        if m.cold_chain:
            recv = facs[p.to_facility_id]
            assert route.cold_chain_ok and recv.has_cold_chain and recv.fridge_online, p.id
            assert route.travel_minutes <= params.max_cold_chain_hours * 60 + 1e-9, p.id


# --------------------------------------------------------------------------- test_risk_monotonic
def _risk(stock: float, rate: float, spread: float, incoming: float = 0.0) -> dict:
    p50 = np.full(H, rate)
    inc = np.zeros(H)
    inc[3] = incoming
    batches = [(400, float(stock))] if stock > 0 else []
    return assess(
        np.maximum(p50 - spread, 0.0), p50, p50 + spread, batches, inc, 7.0, 400, rng_for("params", "risk", 7, 7)
    )


@settings(max_examples=40, deadline=None, derandomize=True)
@given(
    stock=st.integers(0, 300),
    extra=st.integers(1, 200),
    rate=st.floats(0.1, 20.0),
    more=st.floats(0.05, 10.0),
    spread=st.floats(0.0, 3.0),
)
def test_risk_monotonic(stock: int, extra: int, rate: float, more: float, spread: float) -> None:
    """(property) More stock never increases stockout probability; more demand never decreases it
    (same random stream, so the comparison is exact rather than statistical)."""
    base = _risk(stock, rate, spread)
    richer = _risk(stock + extra, rate, spread)
    busier = _risk(stock, rate + more, spread)
    for k in ("p7", "p14", "p30"):
        assert 0.0 <= base[k] <= 1.0
        assert richer[k] <= base[k] + 1e-12, (k, base[k], richer[k])
        assert busier[k] >= base[k] - 1e-12, (k, base[k], busier[k])
    assert base["p7"] <= base["p14"] + 1e-12 <= base["p30"] + 2e-12  # a longer window never lowers the risk


# --------------------------------------------------------------------------- test_fefo_projection
@settings(max_examples=120, deadline=None, derandomize=True)
@given(
    rate=st.floats(0.0, 40.0),
    batches=st.lists(st.tuples(st.integers(0, 3000), st.integers(-10, 500)), min_size=1, max_size=8),
)
def test_fefo_projection(rate: float, batches: list[tuple[int, int]]) -> None:
    """(property) Units at risk are computed in expiry order (FEFO), are never negative and never above the
    batch quantity; demand is consumed at most once across batches."""
    cum = cumulative_demand(np.full(H, rate))
    rows = [{"id": i, "qty": q, "days_to_expiry": d} for i, (q, d) in enumerate(batches)]
    out = fefo_projection(rows, cum)
    assert sorted(o["id"] for o in out) == list(range(len(rows)))
    days = [next(r["days_to_expiry"] for r in rows if r["id"] == o["id"]) for o in out]
    assert days == sorted(days)  # processed in expiry order
    used_total = 0.0
    for o in out:
        q = next(r["qty"] for r in rows if r["id"] == o["id"])
        used, risk = o["expected_consumed_before_expiry"], o["units_at_risk"]
        assert 0 <= risk <= q and 0 <= used <= q
        assert used + risk == pytest.approx(q, abs=1)
        used_total += used
    assert used_total <= float(cum[-1]) + len(out) + 1e-6  # cannot consume more than the projected demand
    if rate == 0.0:
        assert all(o["units_at_risk"] == next(r["qty"] for r in rows if r["id"] == o["id"]) for o in out)


# --------------------------------------------------------------------------- test_procurement_after_transfers
@settings(max_examples=200, deadline=None, derandomize=True)
@given(
    mean=st.floats(0.0, 50.0),
    sd=st.floats(0.0, 20.0),
    lead=st.floats(1.0, 30.0),
    on_hand=st.integers(0, 2000),
    incoming=st.integers(0, 500),
    t1=st.integers(0, 400),
    dt=st.integers(0, 400),
    pack=st.sampled_from([1, 10, 30, 100]),
)
def test_procurement_after_transfers(
    mean: float, sd: float, lead: float, on_hand: int, incoming: int, t1: int, dt: int, pack: int
) -> None:
    """(property, max-min policy of app.engines.procurement) Purchase quantity falls -- never rises -- as transfers
    cover more of the need; while an order is still placed (both quantities order up to the max level), the
    reduction is at most the extra transferred quantity rounded up to one pack. A transfer may also lift the
    position above the reorder point, in which case nothing is bought at all."""
    kw: dict[str, Any] = dict(
        mean_daily=mean,
        sd_daily=sd,
        lead_days=lead,
        review_days=7,
        z=1.65,
        on_hand=on_hand,
        incoming=incoming,
        committed_out=0,
        pack_size=pack,
    )
    none = proc.policy(transfer_in=0, **kw)
    less = proc.policy(transfer_in=t1, **kw)
    more = proc.policy(transfer_in=t1 + dt, **kw)
    assert more.qty <= less.qty <= none.qty
    if more.qty > 0:
        assert less.qty - more.qty <= dt + pack
        # Bought only while still below the reorder point. policy() compares the unrounded values and returns
        # them rounded to 2 decimals, so the returned fields can be equal (mean 0, tiny sd: 0.0 and 0.0).
        assert more.projected_position <= more.reorder_point
    for pol in (none, less, more):
        assert pol.qty >= 0 and pol.qty % pack == 0 and pol.packs * pack == pol.qty


# --------------------------------------------------------------------------- test_numeric_guard
def test_numeric_guard(fresh_session: Session, seed_ids: SeedIds, monkeypatch: pytest.MonkeyPatch) -> None:
    """An LLM text with an unknown number is rejected and the template is used; a faithful rewrite passes."""
    from app.engines.explain import get_explanation, llm, numeric_guard, service

    facts = {
        "values": {
            "on_hand": {"value": 5, "unit": "tablet", "text": "5"},
            "days": {"value": 4.1, "unit": "days", "text": "4.1"},
        }
    }
    assert numeric_guard.check("Only 5 tablets left, about 4.1 days of cover.", facts).ok
    bad = numeric_guard.check("Only 5 tablets left, about 12 days of cover.", facts)
    assert not bad.ok and "12" in bad.unknown

    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(service, "_LLM_TRIED", set())  # private, restored afterwards (no cache leak to later tests)
    template = get_explanation(fresh_session, "risk", seed_ids.risk_x["A"], "en", allow_llm=False)
    assert template["method"] == "TEMPLATE"
    prompts: list[str] = []

    def fabricated(prompt: str) -> str:
        prompts.append(prompt)
        return "Facility A will run out in 42 days; order 9999 tablets now."

    monkeypatch.setattr(llm, "call_llm", fabricated)
    out = get_explanation(fresh_session, "risk", seed_ids.risk_x["A"], "en")
    assert prompts, "the LLM path was not exercised"
    assert out["method"] == "TEMPLATE" and out["text"] == template["text"]
    assert "9999" not in out["text"] and "42 days" not in out["text"]


# --------------------------------------------------------------------------- test_state_machine
STATUSES = (
    "PROPOSED",
    "APPROVED",
    "DISPATCHED",
    "IN_TRANSIT",
    "RECEIVED",
    "CLOSED",
    "REJECTED",
    "CANCELLED",
    "EXPIRED_PROPOSAL",
    "SUPERSEDED",
)
# action -> (service call, statuses it may start from). DISPATCHED -> receive is the service's "forgiving" path
# (DISPATCHED -> IN_TRANSIT -> RECEIVED), since dispatch always moves on to IN_TRANSIT itself.
ACTIONS = {
    "approve": (lambda s, pid: svc.approve(s, pid, None), {"PROPOSED"}),
    "reject": (lambda s, pid: svc.reject(s, pid, None, "state machine"), {"PROPOSED"}),
    "edit": (lambda s, pid: svc.edit_qty(s, pid, None, 10), {"PROPOSED"}),
    "cancel": (lambda s, pid: svc.cancel(s, pid, None, "state machine"), {"PROPOSED", "APPROVED"}),
    "dispatch": (lambda s, pid: svc.dispatch(s, pid, None), {"APPROVED"}),
    "receive": (lambda s, pid: svc.receive(s, pid, None), {"DISPATCHED", "IN_TRANSIT"}),
}


def test_state_machine(fresh_session: Session, seed_ids: SeedIds) -> None:
    """Only valid transitions are allowed (all 10 statuses x 6 actions); each allowed one is audited with
    before/after status along an edge of svc.TRANSITIONS; a refused one changes nothing and writes nothing."""
    s, pid = fresh_session, seed_ids.p_x_ba
    assert set(svc.TRANSITIONS) | {t for ts in svc.TRANSITIONS.values() for t in ts} == set(STATUSES)
    tried = 0
    for status in STATUSES:
        for name, (call, allowed_from) in ACTIONS.items():
            s.rollback()
            p = must(s.get(TransferProposal, pid))
            p.status = status
            s.flush()
            n0 = s.scalar(select(func.count()).select_from(AuditLog))
            if status in allowed_from:
                call(s, pid)
                n1 = must(s.scalar(select(func.count()).select_from(AuditLog)))
                rows = list(s.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(n1 - must(n0))))
                assert rows, (status, name)
                for a in rows:
                    assert a.entity_id == str(pid) and a.user_id is None
                    b, c = must(a.before)["status"], must(a.after)["status"]
                    assert b == c if name == "edit" else c in svc.TRANSITIONS.get(b, ()), (status, name, b, c)
                if name != "edit":
                    assert p.status != status, (status, name)
            else:
                with pytest.raises(svc.InvalidTransition):
                    call(s, pid)
                assert p.status == status, (status, name)
                assert s.scalar(select(func.count()).select_from(AuditLog)) == n0, (status, name)
            tried += 1
    s.rollback()
    assert tried == len(STATUSES) * len(ACTIONS)
