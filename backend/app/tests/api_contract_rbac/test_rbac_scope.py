"""Facility scope for pharmacists (docs/API.md "Scope"): the second half of the RBAC matrix.

A pharmacist sees their OWN facility in full: an explicit other ``facility_id`` -> 403, a resource of another
facility (proposal, transfer, explanation, trace, alert) -> 404 (deliberately hidden, so ids cannot be probed),
and every list is filtered to their facility. Each denial is paired with the same request by a network role,
which must succeed, so a 403/404 here is caused by the scope and not by a missing object.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.tests.api_contract_rbac.conftest import API, SeedIds, copy_seed, headers, use_database

Build = Callable[[SeedIds], tuple[str, str, dict[str, Any]]]


def _get(path: Callable[[SeedIds], str], **kw: Any) -> Build:
    return lambda ids: ("GET", path(ids), kw)


def _post(path: Callable[[SeedIds], str], **kw: Any) -> Build:
    return lambda ids: ("POST", path(ids), kw)


# (case id, request against Facility B / a proposal between two other facilities, status for pharmacist A)
SCOPE_CASES: list[tuple[str, Build, int]] = [
    ("facility-detail", _get(lambda i: f"{API}/facilities/{i.fac['B']}"), 403),
    ("forecast", _get(lambda i: f"{API}/forecasts/{i.fac['B']}/{i.med['X']}"), 403),
    ("backtest", _get(lambda i: f"{API}/models/backtest/{i.fac['B']}/{i.med['X']}"), 403),
    (
        "whatif",
        lambda i: ("GET", f"{API}/whatif/risk", {"params": {"facility_id": i.fac["B"], "medicine_id": i.med["X"]}}),
        403,
    ),
    ("inventory-filter", lambda i: ("GET", f"{API}/inventory", {"params": {"facility_id": i.fac["B"]}}), 403),
    ("risks-filter", lambda i: ("GET", f"{API}/risks", {"params": {"facility_id": i.fac["B"]}}), 403),
    ("expiry-filter", lambda i: ("GET", f"{API}/expiry", {"params": {"facility_id": i.fac["B"]}}), 403),
    ("models-eval-filter", lambda i: ("GET", f"{API}/models/eval", {"params": {"facility_id": i.fac["B"]}}), 403),
    ("quality-filter", lambda i: ("GET", f"{API}/quality/issues", {"params": {"facility_id": i.fac["B"]}}), 403),
    (
        "request-to-other-facility",
        lambda i: (
            "POST",
            f"{API}/proposals",
            {
                "json": {
                    "medicine_id": i.med["X"],
                    "from_facility_id": i.fac["C"],
                    "to_facility_id": i.fac["B"],
                    "qty": 1,
                }
            },
        ),
        403,
    ),
    ("proposal-detail", _get(lambda i: f"{API}/proposals/{i.p_other}"), 404),
    ("proposal-check", _get(lambda i: f"{API}/proposals/{i.p_other}/check"), 404),
    ("proposal-alternatives", _get(lambda i: f"{API}/proposals/{i.p_other}/alternatives"), 404),
    ("transfer-note-pdf", _get(lambda i: f"{API}/transfers/{i.p_other}/note.pdf"), 404),
    ("trace-proposal", _get(lambda i: f"{API}/trace/proposal/{i.p_other}"), 404),
    ("trace-risk", _get(lambda i: f"{API}/trace/risk/{i.risk_x['B']}"), 404),
    ("explanation-risk", _get(lambda i: f"{API}/explanations/risk/{i.risk_x['B']}"), 404),
    ("alert-read", _post(lambda i: f"{API}/alerts/{i.alert_at['B']}/read"), 404),
    ("transfer-cancel", _post(lambda i: f"{API}/transfers/{i.p_other}/cancel", json={"reason": "scope"}), 404),
    ("transfer-dispatch", _post(lambda i: f"{API}/transfers/{i.p_other}/dispatch"), 404),
    ("transfer-receive", _post(lambda i: f"{API}/transfers/{i.p_other}/receive"), 404),
]


@pytest.fixture(scope="module")
def scope_db(params_seed: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_seed(params_seed, tmp_path_factory.mktemp("rbac-scope"))


@pytest.mark.parametrize(("case", "build", "status"), SCOPE_CASES, ids=[c[0] for c in SCOPE_CASES])
def test_pharmacist_cannot_reach_another_facility(
    case: str,
    build: Build,
    status: int,
    app_client: TestClient,
    tokens: dict[str, str],
    seed_ids: SeedIds,
    params_seed: Path,
    scope_db: Path,
    tmp_path: Path,
) -> None:
    method, url, kw = build(seed_ids)
    # read-only requests share one copy; a state-changing control request gets its own copy
    with use_database(scope_db, params_seed):
        denied = app_client.request(method, url, headers=headers(tokens, "pharmacist_a"), **kw)
    db = scope_db if method == "GET" else copy_seed(params_seed, tmp_path)
    with use_database(db, params_seed):
        control = app_client.request(method, url, headers=headers(tokens, "admin"), **kw)
    assert denied.status_code == status, (case, denied.status_code, denied.text[:300])
    # the resource exists and the request is well-formed: a network role gets through
    assert control.status_code not in (401, 403, 404) and control.status_code < 500, (case, control.text[:300])


def _facility_ids(obj: Any, keys: tuple[str, ...] = ("facility",)) -> set[int | None]:
    """All FacilityRef ids found under ``keys`` anywhere in a JSON payload."""
    found: set[int | None] = set()
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if k in keys:
                    found.add(v.get("id") if isinstance(v, dict) else None)
                elif isinstance(v, dict | list):
                    stack.append(v)
        elif isinstance(cur, list):
            stack.extend(cur)
    return found


def test_pharmacist_lists_are_filtered_to_own_facility(
    app_client: TestClient, tokens: dict[str, str], seed_ids: SeedIds, params_seed: Path, tmp_path: Path
) -> None:
    a, b = seed_ids.fac["A"], seed_ids.fac["B"]
    h = headers(tokens, "pharmacist_a")
    with use_database(copy_seed(params_seed, tmp_path), params_seed):

        def get(path: str, **params: Any) -> Any:
            r = app_client.get(f"{API}{path}", headers=h, params=params)
            assert r.status_code == 200, (path, r.text[:300])
            return r.json()

        network = app_client.get(f"{API}/risks", headers=headers(tokens, "officer")).json()
        assert len(_facility_ids(network)) > 1  # the unscoped view really spans several facilities
        for path in ("/risks", "/inventory", "/models/metrics"):
            ids = _facility_ids(get(path))
            assert ids and ids <= {a}, (path, ids)
        for path in ("/expiry", "/quality/issues", "/signals"):
            assert _facility_ids(get(path)) <= {a, None}, path  # may be empty; never another facility
        assert _facility_ids(get("/alerts")) <= {a, None}  # district-wide alerts have no facility
        # procurement: the own list is filtered; an explicit other facility is refused (403)
        ids = _facility_ids(get("/procurement/suggestions"))
        assert ids <= {a}, ids
        other = app_client.get(f"{API}/procurement/suggestions", headers=h, params={"facility_id": b})
        assert other.status_code == 403, other.text[:300]
        # proposals / transfers: only those where Facility A is the donor or the receiver
        lists: tuple[tuple[str, dict[str, Any]], ...] = (
            ("/proposals", {}),
            ("/transfers", {"status": "PROPOSED,APPROVED"}),
        )
        for path, params in lists:
            rows = get(path, **params)
            assert rows, path
            assert all(a in (p["from_facility"]["id"], p["to_facility"]["id"]) for p in rows), path
        rows = get("/proposals", facility_id=b)  # filter by B -> only A<->B proposals remain visible
        assert all({p["from_facility"]["id"], p["to_facility"]["id"]} == {a, b} for p in rows)


def test_requester_can_cancel_own_request_but_not_others(
    app_client: TestClient, tokens: dict[str, str], seed_ids: SeedIds, params_seed: Path, tmp_path: Path
) -> None:
    """Cancel is allowed to approvers OR the user who created the request (transfers service)."""
    with use_database(copy_seed(params_seed, tmp_path), params_seed):
        body = {
            "medicine_id": seed_ids.med["X"],
            "from_facility_id": seed_ids.fac["C"],
            "to_facility_id": seed_ids.fac["A"],
            "qty": 2,
        }
        r = app_client.post(f"{API}/proposals", json=body, headers=headers(tokens, "pharmacist_a"))
        assert r.status_code == 200, r.text
        pid = r.json()["id"]
        assert r.json()["source"] == "USER" and r.json()["status"] == "PROPOSED"
        # pharmacist B (not the requester; also not a party) cannot see it; warehouse sees it but may not cancel
        r = app_client.post(
            f"{API}/transfers/{pid}/cancel", json={"reason": "x"}, headers=headers(tokens, "pharmacist_b")
        )
        assert r.status_code == 404
        r = app_client.post(f"{API}/transfers/{pid}/cancel", json={"reason": "x"}, headers=headers(tokens, "warehouse"))
        assert r.status_code == 403
        r = app_client.post(
            f"{API}/transfers/{pid}/cancel",
            json={"reason": "no longer needed"},
            headers=headers(tokens, "pharmacist_a"),
        )
        assert r.status_code == 200 and r.json()["status"] == "CANCELLED", r.text
        audit = app_client.get(f"{API}/audit", params={"entity_id": pid}, headers=headers(tokens, "auditor")).json()
        assert {"proposal.cancel"} <= {row["action"] for row in audit}
