"""Adversarial review of the testing package (docs/evaluation/testing.md section 8): checks whose oracle is NOT the
code under test.

* ``test_policy_matches_plan_section7_roles``: the RBAC table ``POLICY`` is verified against the running code by
  ``test_rbac_matrix``, but it was written from the code. Here it is compared with the plan's own "Roles" column
  (MedRelay-Plan.pdf Section 7, transcribed in ``PLAN_SECTION7``); every difference must be listed in
  ``PLAN_DEVIATIONS`` with its reason, so a broader-than-specified rule can never pass silently.
* ``test_documented_permissions_guard_their_routes``: every docs/API.md row that names a permission is guarded by
  exactly that ``require_permission`` (the API contract as a second, independent oracle).
* ``test_get_requests_have_no_side_effects``: the matrix, scope and error-contract tests let all GET requests share
  one database copy; this proves that assumption by fingerprinting every table before and after every GET route
  as every principal.
* ``test_demo_mode_off_*``: plan 12.1 rule 6, "demo accounts only when DEMO_MODE=true".
* ``test_state_machine_follows_the_plan_lifecycle``: pins each action's audited path (plan Section 4.2 lifecycle,
  docs/API.md) instead of accepting any edge of the service's own ``TRANSITIONS`` table.
* ``test_route_discovery_skips_only_static_mounts``: the matrix ignores method-less routes; only static mounts may be.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import REPO_DIR, get_settings
from app.db.demo_accounts import DEMO_PASSWORD
from app.db.models import AuditLog, TransferProposal
from app.services import transfers as svc
from app.tests.api_contract_rbac.conftest import (
    ACCOUNTS,
    API,
    PRINCIPALS,
    SeedIds,
    copy_seed,
    headers,
    must,
    use_database,
)
from app.tests.api_contract_rbac.test_rbac_matrix import ALL, POLICY, _guards, app_routes

# ------------------------------------------------------------------------------- plan Section 7 as the oracle
# "all" and "scoped" both mean every signed-in account (scoped = pharmacists see their own facility in full);
# dispatch/receive say "pharmacist, warehouse": for the Scenario-0 transfer X: B -> A that is the donor's
# pharmacist (B) and the receiver's pharmacist (A); the warehouse is not a party.
APPROVERS = frozenset({"admin", "officer"})
ADMIN = frozenset({"admin"})
PUBLIC = "public"
PLAN_SECTION7: dict[str, frozenset[str] | str] = {
    "POST /api/v1/auth/login": PUBLIC,
    "GET /api/v1/auth/me": ALL,
    "GET /api/v1/auth/demo-accounts": PUBLIC,  # "public in demo mode"
    "GET /api/v1/facilities": ALL,
    "GET /api/v1/facilities/{facility_id}": ALL,
    "GET /api/v1/inventory": ALL,
    "GET /api/v1/availability": ALL,
    "GET /api/v1/forecasts/{facility_id}/{medicine_id}": ALL,
    "GET /api/v1/risks": ALL,
    "GET /api/v1/expiry": ALL,
    "GET /api/v1/proposals": APPROVERS,
    "POST /api/v1/proposals/{proposal_id}/approve": APPROVERS,
    "POST /api/v1/proposals/{proposal_id}/reject": APPROVERS,
    "PATCH /api/v1/proposals/{proposal_id}": APPROVERS,
    "POST /api/v1/transfers/{proposal_id}/dispatch": frozenset({"pharmacist_b"}),
    "POST /api/v1/transfers/{proposal_id}/receive": frozenset({"pharmacist_a"}),
    "GET /api/v1/transfers/{proposal_id}/note.pdf": ALL,
    "GET /api/v1/procurement/suggestions": APPROVERS,
    "POST /api/v1/procurement/po": APPROVERS,
    "GET /api/v1/explanations/{subject_type}/{subject_id}": ALL,
    "GET /api/v1/briefing": APPROVERS,
    "POST /api/v1/engine/recompute": APPROVERS,
    "GET /api/v1/engine/runs": APPROVERS,
    "GET /api/v1/sim/state": ADMIN,
    "POST /api/v1/sim/advance": ADMIN,
    "POST /api/v1/sim/scenarios/{key}": ADMIN,
    "POST /api/v1/sim/reset": ADMIN,
    "POST /api/v1/sim/impact": ADMIN,
    "POST /api/v1/uploads/{kind}": ADMIN,
    "GET /api/v1/uploads/templates/{kind}": ADMIN,
    "GET /api/v1/alerts": ALL,
    "POST /api/v1/alerts/{alert_id}/read": ALL,
    "GET /api/v1/audit": frozenset({"admin", "auditor"}),
    "GET /api/v1/models/metrics": ALL,
    "POST /api/v1/copilot/ask": APPROVERS,
}

_PHARM_WH_AUD = frozenset({"pharmacist_a", "pharmacist_b", "warehouse", "auditor"})
# route -> (accounts the API lets through beyond the plan's Roles column, why). All but two are READ access that
# stays facility-scoped for pharmacists; the two writes are the admin's dispatch/receive. None is a denial the plan
# grants (that list is empty and asserted).
PLAN_DEVIATIONS: dict[str, tuple[frozenset[str], str]] = {
    "GET /api/v1/proposals": (_PHARM_WH_AUD, "pharmacists and the warehouse must see the transfers they dispatch or "
                              "receive (plan 8 personas), filtered to their facility; auditor = read-only everything"),
    "POST /api/v1/transfers/{proposal_id}/dispatch": (ADMIN, "admin holds transfer:dispatch (rbac.PERMISSIONS): the "
                                                      "'Everything' persona of plan 8 can act for a facility; audited"),
    "POST /api/v1/transfers/{proposal_id}/receive": (ADMIN, "admin holds transfer:receive (same reason); audited"),
    "GET /api/v1/procurement/suggestions": (_PHARM_WH_AUD, "read-only; pharmacists get only their own facility "
                                            "(an explicit other facility_id is replaced by their own)"),
    "GET /api/v1/briefing": (frozenset({"warehouse", "auditor"}), "briefing:read is granted to WAREHOUSE and AUDITOR "
                             "in rbac.PERMISSIONS (network roles, read-only)"),
    "GET /api/v1/engine/runs": (_PHARM_WH_AUD, "read-only run log (data freshness in the app shell); no facility data"),
    "GET /api/v1/sim/state": (frozenset({"officer"}) | _PHARM_WH_AUD, "read-only simulated date and active scenarios "
                              "(the sim-date chip every role sees); changing it stays admin-only"),
    "GET /api/v1/uploads/templates/{kind}": (frozenset({"officer"}) | _PHARM_WH_AUD, "blank CSV templates, scoped "
                                             "to the caller's facility rows; uploading stays admin-only"),
    "POST /api/v1/copilot/ask": (_PHARM_WH_AUD, "read-only tools, each applying the caller's own facility scope "
                                 "(docs/API.md, docs/engines/copilot.md)"),
}


def test_policy_matches_plan_section7_roles() -> None:
    assert set(PLAN_SECTION7) <= set(POLICY), sorted(set(PLAN_SECTION7) - set(POLICY))
    broader: dict[str, frozenset[str]] = {}
    narrower: dict[str, frozenset[str]] = {}
    for route, spec in PLAN_SECTION7.items():
        rule = POLICY[route]
        if spec == PUBLIC:
            assert rule.public, f"{route}: public in the plan, protected in POLICY"
            continue
        assert not rule.public, f"{route}: the plan restricts it, POLICY makes it public"
        assert isinstance(spec, frozenset)
        if extra := frozenset(rule.allow) - spec:
            broader[route] = extra
        if missing := spec - frozenset(rule.allow):
            narrower[route] = missing
    assert not narrower, f"the API refuses accounts the plan allows: {narrower}"
    listed = {route: extra for route, (extra, _why) in PLAN_DEVIATIONS.items()}
    unlisted = {r: sorted(e) for r, e in broader.items() if listed.get(r) != e}
    stale = sorted(set(listed) - set(broader))
    assert not unlisted, f"broader than plan Section 7 and not listed in PLAN_DEVIATIONS: {unlisted}"
    assert not stale, f"PLAN_DEVIATIONS lists differences that no longer exist: {stale}"
    assert all(why for _extra, why in PLAN_DEVIATIONS.values())


# ------------------------------------------------------------------------------- docs/API.md as the oracle
_ROW = re.compile(r"^\| (GET|POST|PUT|PATCH|DELETE) \| `([^`]+)` \|(.*)$")


def _norm(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{}", path)


def test_documented_permissions_guard_their_routes() -> None:
    routes = app_routes()
    by_shape = {(k.split(" ", 1)[0], _norm(k.split(" ", 1)[1])): k for k in routes}
    rows = [m.groups() for line in (REPO_DIR / "docs" / "API.md").read_text(encoding="utf-8").splitlines()
            if (m := _ROW.match(line))]
    assert len(rows) >= 40, "docs/API.md endpoint tables were not found"
    checked, problems = 0, []
    for method, path, rest in rows:
        key = by_shape.get((method, _norm(API + path.split("?")[0])))
        if key is None:
            problems.append(f"documented but not served: {method} {path}")
            continue
        documented = set(re.findall(r"perm `([a-z_]+:[a-z_]+)`", rest))
        _login, guard_perms, _roles = _guards(routes[key])
        if documented and documented != guard_perms:
            problems.append(f"{key}: docs/API.md requires {sorted(documented)}, the route guard {sorted(guard_perms)}")
        if documented and POLICY[key].allow == ALL:
            problems.append(f"{key}: permission-gated in docs/API.md but every account is allowed in POLICY")
        if "(public" in rest and not POLICY[key].public:
            problems.append(f"{key}: public in docs/API.md, protected in POLICY")
        checked += bool(documented)
    assert not problems, "\n".join(problems)
    assert checked >= 15  # the permission-gated rows were really compared


# ------------------------------------------------------------------------------- shared-copy assumption
def _fingerprint(db: Path) -> dict[str, str]:
    """sha256 of every row of every table (deterministic for an unchanged file)."""
    con = sqlite3.connect(db)
    try:
        tables = [r[0] for r in con.execute(
            "select name from sqlite_master where type = 'table' and name not like 'sqlite_%' order by name")]
        out: dict[str, str] = {}
        for t in tables:
            h = hashlib.sha256()
            for row in con.execute(f'select * from "{t}" order by rowid'):  # nosec B608 - names from sqlite_master
                h.update(repr(row).encode())
            out[t] = h.hexdigest()
        return out
    finally:
        con.close()


def test_get_requests_have_no_side_effects(app_client: TestClient, tokens: dict[str, str], seed_ids: SeedIds,
                                           params_seed: Path, tmp_path: Path) -> None:
    db = copy_seed(params_seed, tmp_path)
    before = _fingerprint(db)
    sent = 0
    with use_database(db, params_seed):
        for route, rule in sorted(POLICY.items()):
            if not route.startswith("GET "):
                continue
            for who in PRINCIPALS:
                url, kw = rule.req(seed_ids, who)
                r = app_client.get(url, headers=headers(tokens, who), **kw)
                assert r.status_code < 500, (route, who, r.status_code)
                sent += 1
    changed = sorted(t for t, h in _fingerprint(db).items() if before.get(t) != h)
    assert sent >= 50 * len(PRINCIPALS)
    assert changed == [], f"GET requests changed these tables (shared-copy assumption broken): {changed}"


# ------------------------------------------------------------------------------- DEMO_MODE=false (plan 12.1 rule 6)
@contextmanager
def demo_mode(value: str) -> Iterator[None]:
    old = os.environ.get("DEMO_MODE")
    os.environ["DEMO_MODE"] = value
    get_settings.cache_clear()
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("DEMO_MODE", None)
        else:
            os.environ["DEMO_MODE"] = old
        get_settings.cache_clear()


def test_demo_mode_off_hides_the_picker_and_refuses_demo_logins(app_client: TestClient, fresh_db: Path) -> None:
    with demo_mode("false"):
        assert get_settings().demo_mode is False
        assert app_client.get(f"{API}/auth/demo-accounts").status_code == 404
        for email in ACCOUNTS.values():
            r = app_client.post(f"{API}/auth/login", json={"email": email, "password": DEMO_PASSWORD})
            assert r.status_code == 403 and "access_token" not in r.text, (email, r.status_code)
    assert get_settings().demo_mode is True  # restored for every later test
    r = app_client.post(f"{API}/auth/login", json={"email": ACCOUNTS["admin"], "password": DEMO_PASSWORD})
    assert r.status_code == 200  # control: the same login works in demo mode


@pytest.mark.xfail(strict=True, reason="KNOWN HOLE (docs/evaluation/testing.md section 7): get_current_user "
                   "(app/core/rbac.py) does not re-check User.is_demo against DEMO_MODE, so a demo token issued "
                   "before demo mode was switched off keeps working until it expires. Owner: security package.")
def test_demo_token_is_refused_when_demo_mode_is_off(app_client: TestClient, tokens: dict[str, str],
                                                      fresh_db: Path) -> None:
    with demo_mode("false"):
        r = app_client.get(f"{API}/auth/me", headers=headers(tokens, "admin"))
    assert r.status_code in (401, 403), r.status_code


# ------------------------------------------------------------------------------- lifecycle pinned to the plan
# (action, status it starts from) -> the audited (before, after) path, from the plan's Section 4.2 lifecycle
# PROPOSED -> APPROVED (or REJECTED) -> DISPATCHED -> IN_TRANSIT -> RECEIVED -> CLOSED, and docs/API.md
# ("cancel ... 409 unless PROPOSED or APPROVED"). "edit" changes the quantity only.
LIFECYCLE: dict[tuple[str, str], list[tuple[str, str]]] = {
    ("approve", "PROPOSED"): [("PROPOSED", "APPROVED")],
    ("reject", "PROPOSED"): [("PROPOSED", "REJECTED")],
    ("edit", "PROPOSED"): [("PROPOSED", "PROPOSED")],
    ("cancel", "PROPOSED"): [("PROPOSED", "CANCELLED")],
    ("cancel", "APPROVED"): [("APPROVED", "CANCELLED")],
    ("dispatch", "APPROVED"): [("APPROVED", "DISPATCHED"), ("DISPATCHED", "IN_TRANSIT")],
    ("receive", "IN_TRANSIT"): [("IN_TRANSIT", "RECEIVED"), ("RECEIVED", "CLOSED")],
    ("receive", "DISPATCHED"): [("DISPATCHED", "IN_TRANSIT"), ("IN_TRANSIT", "RECEIVED"), ("RECEIVED", "CLOSED")],
}
CALLS: dict[str, Callable[[Session, int], object]] = {
    "approve": lambda s, pid: svc.approve(s, pid, None),
    "reject": lambda s, pid: svc.reject(s, pid, None, "lifecycle"),
    "edit": lambda s, pid: svc.edit_qty(s, pid, None, 10),
    "cancel": lambda s, pid: svc.cancel(s, pid, None, "lifecycle"),
    "dispatch": lambda s, pid: svc.dispatch(s, pid, None),
    "receive": lambda s, pid: svc.receive(s, pid, None),
}
TERMINAL = ("REJECTED", "CANCELLED", "CLOSED", "EXPIRED_PROPOSAL", "SUPERSEDED")


@pytest.mark.parametrize(("action", "start"), sorted(LIFECYCLE), ids=[f"{a}-from-{s}" for a, s in sorted(LIFECYCLE)])
def test_state_machine_follows_the_plan_lifecycle(action: str, start: str, fresh_session: Session,
                                                  seed_ids: SeedIds) -> None:
    s, pid = fresh_session, seed_ids.p_x_ba
    p = must(s.get(TransferProposal, pid))
    p.status = start
    s.flush()
    last = must(s.scalar(select(func.coalesce(func.max(AuditLog.id), 0))))
    CALLS[action](s, pid)
    s.flush()
    rows = list(s.scalars(select(AuditLog).where(AuditLog.id > last).order_by(AuditLog.id)))
    path = [(must(a.before)["status"], must(a.after)["status"]) for a in rows]
    assert path == LIFECYCLE[(action, start)], (action, start, path)
    assert all(a.entity_id == str(pid) for a in rows)
    assert p.status == LIFECYCLE[(action, start)][-1][1]
    if action == "edit":
        assert p.qty == 10


def test_terminal_states_have_no_way_out() -> None:
    """The service's transition table never leaves a terminal state, and every edge is one of the plan's."""
    plan_edges = {pair for path in LIFECYCLE.values() for pair in path if pair[0] != pair[1]}
    # engine housekeeping: EXPIRED_PROPOSAL after 48 simulated hours (plan 4.2); SUPERSEDED when a re-plan replaces
    # an unacted proposal (an addition to the plan, documented in docs/API.md)
    plan_edges |= {("PROPOSED", "EXPIRED_PROPOSAL"), ("PROPOSED", "SUPERSEDED")}
    code_edges = {(a, b) for a, targets in svc.TRANSITIONS.items() for b in targets}
    assert code_edges == plan_edges, sorted(code_edges ^ plan_edges)
    assert not any(svc.TRANSITIONS.get(t) for t in TERMINAL)


# ------------------------------------------------------------------------------- the discovery itself
def test_route_discovery_skips_only_static_mounts() -> None:
    """app_routes() ignores method-less routes; that is only safe for static-file mounts (never a WebSocket)."""
    from fastapi.routing import iter_route_contexts
    from starlette.routing import Mount

    from app.main import app

    skipped = [rc.original_route for rc in iter_route_contexts(app.routes) if not rc.methods]
    assert all(isinstance(r, Mount) for r in skipped), [type(r).__name__ for r in skipped]
    assert len(app_routes()) == len(POLICY)
