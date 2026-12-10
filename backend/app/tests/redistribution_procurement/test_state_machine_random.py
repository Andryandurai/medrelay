"""Random action sequences against the transfer state machine.

Invariants after every step: statuses only move along svc.TRANSITIONS; every status change is audited;
the ledger reconciles per batch; no batch goes negative; a dispatch never leaves the donor below the
safety stock its own checklist reported.
"""

from __future__ import annotations

import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.db.models import AuditLog, Base, Batch, Facility, Medicine, SimState, TransferProposal, User
from app.db.session import make_engine
from app.engines import procurement as proc
from app.engines import redistribute as rd
from app.services import transfers as svc
from app.tests.redistribution_procurement import scenario

_TEMPLATE: dict[str, Path] = {}


def _template() -> Path:
    if "db" not in _TEMPLATE:
        d = Path(tempfile.mkdtemp(prefix="medrelay-review-"))
        path = d / "template.db"
        eng = make_engine("sqlite:///" + path.as_posix())
        Base.metadata.create_all(eng)
        s = sessionmaker(bind=eng, expire_on_commit=False)()
        sc = scenario.build(s)
        ctx = sc.ctx(s)
        rd.run_step(ctx)
        proc.run_step(ctx)
        s.commit()
        s.close()
        eng.dispose()
        _TEMPLATE["db"] = path
    return _TEMPLATE["db"]


def _steps(old: str, new: str) -> int | None:
    """Number of valid transitions on the shortest path old -> new (None if unreachable)."""
    frontier, seen, n = {old}, {old}, 0
    while frontier:
        if new in frontier:
            return n
        frontier = {t for f in frontier for t in svc.TRANSITIONS.get(f, frozenset())} - seen
        seen |= frontier
        n += 1
    return None


FORWARD = [
    ("approve", 0, 0, "ADMIN"),
    ("dispatch", 0, 0, "ADMIN"),
    ("receive", 0, 3, "ADMIN"),
    ("approve", 2, 0, "ADMIN"),
    ("approve", 3, 0, "OFFICER"),
    ("edit", 1, 9, "OFFICER"),
    ("approve", 1, 0, "OFFICER"),
    ("day", 0, 0, "ADMIN"),
    ("dispatch", 2, 0, "ADMIN"),
    ("dispatch", 3, 0, "PHARMACIST"),
    ("dispatch", 1, 0, "ADMIN"),
    ("day", 0, 0, "ADMIN"),
    ("day", 0, 0, "ADMIN"),
    ("day", 0, 0, "ADMIN"),
]

ACTIONS = st.lists(
    st.tuples(
        # weighted toward the forward path so dispatch / receive are reached often
        st.sampled_from(
            [
                "approve",
                "dispatch",
                "receive",
                "approve",
                "dispatch",
                "receive",
                "edit",
                "reject",
                "cancel",
                "day",
                "request",
            ]
        ),
        st.integers(0, 3),  # proposal index (few proposals, so sequences act on the same rows)
        st.integers(0, 60),  # quantity knob
        st.sampled_from(["ADMIN", "ADMIN", "ADMIN", "OFFICER", "PHARMACIST", "WAREHOUSE", "AUDITOR"]),
    ),
    min_size=1,
    max_size=24,
)


@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@example(FORWARD)
@given(ACTIONS)
def test_random_action_sequences_keep_invariants(actions) -> None:
    work = Path(tempfile.mkdtemp(prefix="medrelay-review-run-")) / "w.db"
    shutil.copy(_template(), work)
    eng = make_engine("sqlite:///" + work.as_posix())
    s = sessionmaker(bind=eng, expire_on_commit=False)()
    try:
        users = {u.role: u for u in s.scalars(select(User).order_by(User.id))}
        for kind, idx, knob, role in actions:
            props = list(s.scalars(select(TransferProposal).order_by(TransferProposal.id)))
            p = props[idx % len(props)]
            user = users[role]
            old = p.status
            n_audit = s.scalar(select(func.count()).select_from(AuditLog))
            today = s.get(SimState, 1).current_sim_date
            ss_before = None
            try:
                if kind == "approve":
                    svc.approve(s, p.id, user)
                elif kind == "reject":
                    svc.reject(s, p.id, user, "review test")
                elif kind == "edit":
                    svc.edit_qty(s, p.id, user, max(1, knob))
                elif kind == "dispatch":
                    chk = {c["key"]: c for c in svc.check(s, p)}
                    ss_before = chk["donor_safety_stock"]["values"]["safety_stock"]
                    svc.dispatch(s, p.id, user)
                elif kind == "receive":
                    svc.receive(s, p.id, user, received_qty=None if knob % 2 else knob % (p.qty + 1))
                elif kind == "cancel":
                    svc.cancel(s, p.id, user, "review test")
                elif kind == "request":
                    meds = sorted(scenario.VED)
                    labs = ["A", "B", "C"]
                    src, dst = labs[idx % 3], labs[(idx + 1 + knob % 2) % 3]
                    fac = {f.scenario_label: f.id for f in s.scalars(select(Facility))}
                    med = {m.scenario_label: m.id for m in s.scalars(select(Medicine))}
                    svc.create_request(s, users["ADMIN"], med[meds[knob % 3]], fac[src], fac[dst], max(1, knob))
                else:  # the time machine moves one simulated day
                    nxt = today + timedelta(days=1)
                    s.get(SimState, 1).current_sim_date = nxt
                    s.flush()
                    svc.auto_progress(s, nxt)
                s.commit()
            except svc.ServiceError:
                s.rollback()
                s.expire_all()
                assert s.get(TransferProposal, p.id).status == old  # failed actions change nothing
                continue
            s.expire_all()
            new = s.get(TransferProposal, p.id).status
            if new != old:
                steps = _steps(old, new)  # incl. automatic follow-ons (DISPATCHED->IN_TRANSIT, RECEIVED->CLOSED)
                assert steps is not None, (kind, old, new)
                assert s.scalar(select(func.count()).select_from(AuditLog)) >= n_audit + steps
            if kind == "dispatch" and new == "IN_TRANSIT":
                q = select(func.sum(Batch.qty_on_hand)).where(
                    Batch.facility_id == p.from_facility_id,
                    Batch.medicine_id == p.medicine_id,
                    Batch.expiry_date > s.get(SimState, 1).current_sim_date,
                )
                donor_left = s.scalar(q) or 0
                assert donor_left + 1e-6 >= float(ss_before or 0.0)
            assert scenario.ledger_reconciles(s) == []
            assert s.scalar(select(func.min(Batch.qty_on_hand))) >= 0
    finally:
        s.close()
        eng.dispose()
        shutil.rmtree(work.parent, ignore_errors=True)
