"""``test_rbac_matrix``: EVERY route of the FastAPI app x {anonymous + the 6 demo accounts}.

The expected policy is declared explicitly in ``POLICY`` (one entry per "METHOD path"). The test suite FAILS if:

* a route exists without a policy entry, or the table names a route that no longer exists
  (``test_every_route_has_a_policy``), so a new endpoint cannot ship without an access decision;
* the table disagrees with the dependency that actually guards the route (``require_permission`` /
  ``require_roles`` / ``get_current_user``) or with ``app.core.rbac.PERMISSIONS``
  (``test_policy_agrees_with_route_guards``);
* any (route, principal) pair behaves differently from the table (``test_rbac_matrix``):
  anonymous -> 401 on every non-public route; a disallowed account -> 403; an allowed account never gets
  401/403 (other 4xx such as 404/409/422 with harmless dummy ids or bodies are fine) and never a 5xx.

Requests that change state run on a fresh copy of the seed (per case); read-only requests share one copy.
Facility scoping for pharmacists (403 for an explicit other facility, 404 for hidden resources) is covered
in test_rbac_scope.py. See docs/evaluation/testing.md for the matrix size and results.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.rbac import PERMISSIONS
from app.db.demo_accounts import DEMO_PASSWORD
from app.tests.api_contract_rbac.conftest import (
    ACCOUNTS,
    API,
    PRINCIPALS,
    ROLE_OF,
    SeedIds,
    copy_seed,
    headers,
    use_database,
)

Req = tuple[str, dict[str, Any]]  # (url, extra keyword arguments for TestClient.request)
ReqFn = Callable[[SeedIds, str], Req]

ALL: frozenset[str] = frozenset(ACCOUNTS)  # every logged-in demo account


def roles(*names: str) -> frozenset[str]:
    """The demo accounts whose role is one of ``names`` (explicit: not derived from rbac.PERMISSIONS)."""
    unknown = set(names) - set(ROLE_OF.values())
    assert not unknown, unknown
    return frozenset(p for p, r in ROLE_OF.items() if r in names)


@dataclass(frozen=True)
class Rule:
    allow: frozenset[str]  # accounts that must get through (never 401/403)
    req: ReqFn  # the request to send for a principal
    public: bool = False  # anonymous callers are allowed too
    gate: str = "login"  # how the API enforces it: public | login | perm | roles | handler
    note: str = ""


def fixed(path: str, **kw: Any) -> ReqFn:
    return lambda ids, who: (path, kw)


def _label(who: str) -> str:
    return "B" if who == "pharmacist_b" else "A"


# ------------------------------------------------------------------------------------------- the policy
ADMIN_ONLY = roles("ADMIN")
APPROVERS = roles("ADMIN", "OFFICER")
AUDIT_READERS = roles("ADMIN", "AUDITOR")

POLICY: dict[str, Rule] = {
    # ---- public: meta, login, demo-account picker, API docs, SPA shell
    "GET /api/v1/health": Rule(ALL, fixed(f"{API}/health"), public=True, gate="public"),
    "POST /api/v1/auth/login": Rule(
        ALL,
        fixed(f"{API}/auth/login", json={"email": ACCOUNTS["admin"], "password": DEMO_PASSWORD}),
        public=True,
        gate="public",
    ),
    "GET /api/v1/auth/demo-accounts": Rule(
        ALL,
        fixed(f"{API}/auth/demo-accounts"),
        public=True,
        gate="public",
        note="only while DEMO_MODE=true (404 otherwise)",
    ),
    "GET /api/v1/openapi.json": Rule(ALL, fixed(f"{API}/openapi.json"), public=True, gate="public"),
    "GET /api/v1/docs": Rule(ALL, fixed(f"{API}/docs"), public=True, gate="public"),
    "GET /docs/oauth2-redirect": Rule(ALL, fixed("/docs/oauth2-redirect"), public=True, gate="public"),
    "GET /redoc": Rule(ALL, fixed("/redoc"), public=True, gate="public"),
    "GET /{full_path:path}": Rule(ALL, fixed("/"), public=True, gate="public", note="built SPA (index.html)"),
    # ---- any logged-in user (pharmacists are facility-scoped inside the handler: test_rbac_scope.py)
    "GET /api/v1/auth/me": Rule(ALL, fixed(f"{API}/auth/me")),
    "GET /api/v1/engine/runs": Rule(ALL, fixed(f"{API}/engine/runs")),
    "GET /api/v1/settings": Rule(ALL, fixed(f"{API}/settings")),
    "GET /api/v1/facilities": Rule(ALL, fixed(f"{API}/facilities")),
    "GET /api/v1/facilities/{facility_id}": Rule(ALL, lambda ids, who: (f"{API}/facilities/{ids.own(who)}", {})),
    "GET /api/v1/medicines": Rule(ALL, fixed(f"{API}/medicines")),
    "GET /api/v1/inventory": Rule(ALL, fixed(f"{API}/inventory")),
    "GET /api/v1/availability": Rule(
        ALL, lambda ids, who: (f"{API}/availability", {"params": {"medicine_id": ids.med["X"]}})
    ),
    "GET /api/v1/sim/state": Rule(ALL, fixed(f"{API}/sim/state")),
    "GET /api/v1/forecasts/{facility_id}/{medicine_id}": Rule(
        ALL, lambda ids, who: (f"{API}/forecasts/{ids.own(who)}/{ids.med['X']}", {})
    ),
    "GET /api/v1/risks": Rule(ALL, fixed(f"{API}/risks")),
    "GET /api/v1/expiry": Rule(ALL, fixed(f"{API}/expiry")),
    "GET /api/v1/models/metrics": Rule(ALL, fixed(f"{API}/models/metrics")),
    "GET /api/v1/models/backtest/{facility_id}/{medicine_id}": Rule(
        ALL, lambda ids, who: (f"{API}/models/backtest/{ids.own(who)}/{ids.med['X']}", {})
    ),
    "GET /api/v1/models/eval": Rule(ALL, fixed(f"{API}/models/eval")),
    "GET /api/v1/proposals": Rule(ALL, fixed(f"{API}/proposals")),
    "GET /api/v1/proposals/{proposal_id}": Rule(ALL, lambda ids, who: (f"{API}/proposals/{ids.p_x_ba}", {})),
    "GET /api/v1/proposals/{proposal_id}/alternatives": Rule(
        ALL, lambda ids, who: (f"{API}/proposals/{ids.p_x_ba}/alternatives", {})
    ),
    "GET /api/v1/proposals/{proposal_id}/check": Rule(
        ALL, lambda ids, who: (f"{API}/proposals/{ids.p_x_ba}/check", {"params": {"qty": 5}})
    ),
    "GET /api/v1/transfers": Rule(ALL, fixed(f"{API}/transfers")),
    "GET /api/v1/transfers/{proposal_id}/note.pdf": Rule(
        ALL, lambda ids, who: (f"{API}/transfers/{ids.p_x_ba}/note.pdf", {})
    ),
    "GET /api/v1/procurement/suggestions": Rule(ALL, fixed(f"{API}/procurement/suggestions")),
    "GET /api/v1/procurement/pos": Rule(ALL, fixed(f"{API}/procurement/pos")),
    "GET /api/v1/procurement/po/{po_id}.pdf": Rule(
        ALL, fixed(f"{API}/procurement/po/999999.pdf"), note="no PO in a fresh seed: 404 for every account"
    ),
    "GET /api/v1/explanations/{subject_type}/{subject_id}": Rule(
        ALL, lambda ids, who: (f"{API}/explanations/risk/{ids.risk_x[_label(who)]}", {})
    ),
    "GET /api/v1/alerts": Rule(ALL, fixed(f"{API}/alerts")),
    "POST /api/v1/alerts/{alert_id}/read": Rule(
        ALL,
        lambda ids, who: (f"{API}/alerts/{ids.alert_at[_label(who)]}/read", {}),
        note="read flag is per user (Alert.read_by), so a read-only auditor changes nothing shared",
    ),
    "GET /api/v1/dashboard/summary": Rule(ALL, fixed(f"{API}/dashboard/summary")),
    "GET /api/v1/uploads/templates/{kind}": Rule(ALL, fixed(f"{API}/uploads/templates/stock_count")),
    "POST /api/v1/copilot/ask": Rule(
        ALL,
        fixed(f"{API}/copilot/ask", json={"question": "Which medicines are critical?"}),
        note="every copilot tool applies the caller's own scope",
    ),
    "GET /api/v1/copilot/examples": Rule(ALL, fixed(f"{API}/copilot/examples")),
    "GET /api/v1/whatif/risk": Rule(
        ALL,
        lambda ids, who: (f"{API}/whatif/risk", {"params": {"facility_id": ids.own(who), "medicine_id": ids.med["X"]}}),
    ),
    "GET /api/v1/trace/{subject_type}/{subject_id}": Rule(
        ALL, lambda ids, who: (f"{API}/trace/proposal/{ids.p_x_ba}", {})
    ),
    "GET /api/v1/methodology": Rule(ALL, fixed(f"{API}/methodology")),
    "GET /api/v1/signals": Rule(ALL, fixed(f"{API}/signals")),
    "GET /api/v1/signals/eval": Rule(ALL, fixed(f"{API}/signals/eval")),
    "GET /api/v1/quality/issues": Rule(ALL, fixed(f"{API}/quality/issues")),
    "GET /api/v1/quality/summary": Rule(ALL, fixed(f"{API}/quality/summary")),
    # ---- permission-gated (rbac.PERMISSIONS)
    "POST /api/v1/engine/recompute": Rule(APPROVERS, fixed(f"{API}/engine/recompute"), gate="perm"),
    "PUT /api/v1/settings": Rule(ADMIN_ONLY, fixed(f"{API}/settings", json={}), gate="perm"),
    "PATCH /api/v1/medicines/{medicine_id}": Rule(
        ADMIN_ONLY, lambda ids, who: (f"{API}/medicines/{ids.med['X']}", {"json": {"ved_class": "V"}}), gate="perm"
    ),
    "POST /api/v1/sim/advance": Rule(
        ADMIN_ONLY,
        fixed(f"{API}/sim/advance", params={"days": 0}),
        gate="perm",
        note="days=0 -> 422 after the permission check (keeps the matrix fast)",
    ),
    "POST /api/v1/sim/scenarios/{key}": Rule(
        ADMIN_ONLY, fixed(f"{API}/sim/scenarios/no_such_scenario", params={"active": "true"}), gate="perm"
    ),
    "POST /api/v1/sim/reset": Rule(ADMIN_ONLY, fixed(f"{API}/sim/reset"), gate="perm"),
    "POST /api/v1/sim/impact": Rule(
        ADMIN_ONLY,
        fixed(f"{API}/sim/impact", params={"days": 1}),
        gate="perm",
        note="days=1 -> 422 after the permission check",
    ),
    "POST /api/v1/proposals": Rule(
        roles("ADMIN", "OFFICER", "PHARMACIST"),
        lambda ids, who: (
            f"{API}/proposals",
            {
                "json": {
                    "medicine_id": ids.med["X"],
                    "from_facility_id": ids.fac["C"],
                    "to_facility_id": ids.own(who),
                    "qty": 1,
                }
            },
        ),
        gate="perm",
        note="pharmacists may request only TO their own facility (403 otherwise)",
    ),
    "GET /api/v1/proposals/solver-stats": Rule(
        roles("ADMIN", "OFFICER", "AUDITOR", "WAREHOUSE"), fixed(f"{API}/proposals/solver-stats"), gate="roles"
    ),
    "PATCH /api/v1/proposals/{proposal_id}": Rule(
        APPROVERS, lambda ids, who: (f"{API}/proposals/{ids.p_x_ba}", {"json": {"qty": 10}}), gate="perm"
    ),
    "POST /api/v1/proposals/{proposal_id}/approve": Rule(
        APPROVERS,
        lambda ids, who: (f"{API}/proposals/{ids.p_x_ba}/approve", {}),
        gate="perm",
        note="officer only up to the approval threshold (proposal:approve_any above it)",
    ),
    "POST /api/v1/proposals/{proposal_id}/reject": Rule(
        APPROVERS,
        lambda ids, who: (f"{API}/proposals/{ids.p_x_ba}/reject", {"json": {"reason": "rbac matrix"}}),
        gate="perm",
    ),
    # Transfer actions on the Scenario-0 proposal X: B -> A. Permission AND facility: the donor facility's users
    # (or an admin) dispatch, the receiving facility's users (or an admin) receive; warehouse staff hold the
    # permission but are neither donor nor receiver here, so they get 403 too.
    "POST /api/v1/transfers/{proposal_id}/dispatch": Rule(
        frozenset({"admin", "pharmacist_b"}),
        lambda ids, who: (f"{API}/transfers/{ids.p_x_ba}/dispatch", {}),
        gate="handler",
    ),
    "POST /api/v1/transfers/{proposal_id}/receive": Rule(
        frozenset({"admin", "pharmacist_a"}),
        lambda ids, who: (f"{API}/transfers/{ids.p_x_ba}/receive", {}),
        gate="handler",
    ),
    "POST /api/v1/transfers/{proposal_id}/cancel": Rule(
        APPROVERS,
        lambda ids, who: (f"{API}/transfers/{ids.p_x_ba}/cancel", {"json": {"reason": "rbac matrix"}}),
        gate="handler",
        note="approvers (proposal:reject) or the user who created the request",
    ),
    "POST /api/v1/procurement/po": Rule(
        APPROVERS, fixed(f"{API}/procurement/po", json={"suggestion_ids": []}), gate="perm"
    ),
    "GET /api/v1/briefing": Rule(
        roles("ADMIN", "OFFICER", "WAREHOUSE", "AUDITOR"), fixed(f"{API}/briefing"), gate="perm"
    ),
    "GET /api/v1/audit": Rule(AUDIT_READERS, fixed(f"{API}/audit"), gate="perm"),
    "GET /api/v1/audit/verify": Rule(AUDIT_READERS, fixed(f"{API}/audit/verify"), gate="perm"),
    "GET /api/v1/audit/chain/{audit_id}": Rule(AUDIT_READERS, fixed(f"{API}/audit/chain/1"), gate="perm"),
    "POST /api/v1/audit/checkpoint": Rule(
        AUDIT_READERS,
        fixed(f"{API}/audit/checkpoint"),
        gate="perm",
        note="seals the audit hash chain; no business data changes",
    ),
    "GET /api/v1/uploads": Rule(
        AUDIT_READERS, fixed(f"{API}/uploads"), gate="handler", note="upload:manage or audit:read"
    ),
    "GET /api/v1/uploads/evaluation": Rule(
        AUDIT_READERS,
        fixed(f"{API}/uploads/evaluation", params={"per_rule": 1, "clean_rows": 10}),
        gate="handler",
        note="upload:manage or audit:read",
    ),
    "GET /api/v1/uploads/{upload_id}": Rule(
        AUDIT_READERS, fixed(f"{API}/uploads/999999"), gate="handler", note="upload:manage or audit:read"
    ),
    "POST /api/v1/uploads/{kind}": Rule(
        ADMIN_ONLY,
        fixed(
            f"{API}/uploads/stock_count",
            files={
                "file": (
                    "rbac.csv",
                    b"facility_code,medicine_code,lot_no,expiry_date,counted_qty,count_date\n",
                    "text/csv",
                )
            },
        ),
        gate="perm",
    ),
    "POST /api/v1/uploads/{upload_id}/apply": Rule(ADMIN_ONLY, fixed(f"{API}/uploads/999999/apply"), gate="perm"),
    "GET /api/v1/routing/plan": Rule(
        roles("ADMIN", "OFFICER", "WAREHOUSE"), fixed(f"{API}/routing/plan"), gate="roles"
    ),
}


# ------------------------------------------------------------------------------------------- route discovery
def app_routes() -> dict[str, Any]:
    """Every (method, path) the app serves, as "METHOD path" -> route object (HEAD folded into GET)."""
    from app.main import app

    try:  # FastAPI >= 0.16x keeps included routers lazily; iterate their effective routes
        from fastapi.routing import iter_route_contexts

        items = [(rc.path, rc.methods, rc.original_route) for rc in iter_route_contexts(app.routes)]
    except ImportError:  # pragma: no cover - older FastAPI
        items = [(getattr(r, "path", ""), getattr(r, "methods", None), r) for r in app.routes]
    out: dict[str, Any] = {}
    for path, methods, route in items:
        if not methods:  # a Mount (e.g. /assets static files of the built SPA): public by design
            continue
        for m in sorted(set(methods) - {"HEAD"}):
            out[f"{m} {path}"] = route
    return out


def _guards(route: Any) -> tuple[bool, set[str], set[str]]:
    """(needs login, permissions required, roles allowed) found in a route's dependency tree."""
    perms: set[str] = set()
    allowed_roles: set[str] = set()
    login = False
    stack = [route.dependant] if hasattr(route, "dependant") else []
    while stack:
        dep = stack.pop()
        name = getattr(dep.call, "__qualname__", "")
        if name == "get_current_user":
            login = True
        cells = [c.cell_contents for c in (getattr(dep.call, "__closure__", None) or ())]
        if name.startswith("require_permission."):
            perms.update(v for v in cells if isinstance(v, str))
        if name.startswith("require_roles."):
            for v in cells:
                if isinstance(v, tuple):
                    allowed_roles.update(v)
        stack.extend(dep.dependencies)
    return login, perms, allowed_roles


def test_every_route_has_a_policy() -> None:
    routes = set(app_routes())
    missing = sorted(routes - set(POLICY))
    stale = sorted(set(POLICY) - routes)
    assert not missing, f"Routes without an RBAC policy entry (add them to POLICY in {__name__}): {missing}"
    assert not stale, f"POLICY names routes the app no longer serves: {stale}"
    assert len(routes) >= 70  # sanity: the whole API was discovered, not just the root routes


def test_policy_agrees_with_route_guards() -> None:
    """The declared table must match the guard that actually protects each route."""
    problems: list[str] = []
    for key, route in sorted(app_routes().items()):
        rule = POLICY[key]
        login, perms, allowed_roles = _guards(route)
        if rule.public:
            if login or perms or allowed_roles:
                problems.append(f"{key}: declared public but requires login")
            continue
        if not login:
            problems.append(f"{key}: declared protected but has no get_current_user dependency")
            continue
        expected = set(ALL)
        if perms:
            expected = {p for p in ALL if perms <= PERMISSIONS.get(ROLE_OF[p], set())}
        if allowed_roles:
            expected &= {p for p in ALL if ROLE_OF[p] in allowed_roles}
        if rule.gate == "handler":  # the handler narrows further (facility / requester / either-permission)
            if not set(rule.allow) <= expected:
                problems.append(f"{key}: allows {sorted(set(rule.allow) - expected)} beyond its guard")
        elif set(rule.allow) != expected:
            problems.append(f"{key}: table allows {sorted(rule.allow)}, guard allows {sorted(expected)}")
        if rule.gate == "perm" and not perms:
            problems.append(f"{key}: declared permission-gated but has no require_permission")
        if rule.gate == "roles" and not allowed_roles:
            problems.append(f"{key}: declared role-gated but has no require_roles")
    assert not problems, "\n".join(problems)


# ------------------------------------------------------------------------------------------- the matrix
def expected_outcome(rule: Rule, principal: str) -> str:
    if rule.public:
        return "pass"
    if principal == "anon":
        return "401"
    return "pass" if principal in rule.allow else "403"


CASES = [(route, who) for route in sorted(POLICY) for who in PRINCIPALS]
RESULTS: dict[str, dict[str, int]] = {}


@pytest.fixture(scope="module")
def matrix_db(params_seed: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """One shared copy for read-only requests; writes the observed matrix if MEDRELAY_RBAC_REPORT is set."""
    yield copy_seed(params_seed, tmp_path_factory.mktemp("rbac-matrix"))
    report = os.environ.get("MEDRELAY_RBAC_REPORT")
    if report and RESULTS:
        Path(report).write_text(json.dumps(RESULTS, indent=1, sort_keys=True), encoding="utf-8")


@pytest.mark.parametrize(("route", "principal"), CASES, ids=[f"{r} | {w}" for r, w in CASES])
def test_rbac_matrix(
    route: str,
    principal: str,
    app_client: TestClient,
    tokens: dict[str, str],
    seed_ids: SeedIds,
    params_seed: Path,
    matrix_db: Path,
    tmp_path: Path,
) -> None:
    rule = POLICY[route]
    method = route.split(" ", 1)[0]
    url, kw = rule.req(seed_ids, principal)
    db = matrix_db if method == "GET" else copy_seed(params_seed, tmp_path)
    with use_database(db, params_seed):
        r = app_client.request(method, url, headers=headers(tokens, principal), **kw)
    RESULTS.setdefault(route, {})[principal] = r.status_code
    want = expected_outcome(rule, principal)
    detail = f"{route} as {principal}: HTTP {r.status_code} {r.text[:300]}"
    assert r.status_code < 500, detail
    if want == "pass":
        assert r.status_code not in (401, 403), detail
    else:
        assert r.status_code == int(want), f"expected {want}; {detail}"
