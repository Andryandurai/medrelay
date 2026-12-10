"""The error half of the API contract (docs/API.md "Errors"): unknown ids -> 404, invalid input -> 422, invalid
state transitions / failed constraints -> 409, always as JSON ``{"detail": ...}`` and never a 5xx.

Exercises the error branches of the routers (and the services behind them) on the Scenario-0 seed.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.tests.api_contract_rbac.conftest import API, SeedIds, copy_seed, headers, use_database

Case = tuple[str, str, str, Callable[[SeedIds], dict[str, Any]], int]  # who, method, path, kwargs(ids), status
NONE: Callable[[SeedIds], dict[str, Any]] = lambda ids: {}  # noqa: E731

CASES: list[tuple[str, Case]] = [
    # 404: unknown objects
    ("facility-404", ("admin", "GET", "/facilities/999999", NONE, 404)),
    ("medicine-patch-404", ("admin", "PATCH", "/medicines/999999", lambda i: {"json": {"ved_class": "V"}}, 404)),
    ("forecast-404", ("admin", "GET", "/forecasts/999999/1", NONE, 404)),
    ("backtest-404", ("admin", "GET", "/models/backtest/999999/1", NONE, 404)),
    ("availability-404", ("admin", "GET", "/availability", lambda i: {"params": {"medicine_id": 999999}}, 404)),
    (
        "availability-near-404",
        (
            "admin",
            "GET",
            "/availability",
            lambda i: {"params": {"medicine_id": i.med["X"], "near_facility_id": 999999}},
            404,
        ),
    ),
    (
        "whatif-404",
        ("admin", "GET", "/whatif/risk", lambda i: {"params": {"facility_id": 999999, "medicine_id": 1}}, 404),
    ),
    ("proposal-404", ("admin", "GET", "/proposals/999999", NONE, 404)),
    ("proposal-approve-404", ("admin", "POST", "/proposals/999999/approve", NONE, 404)),
    ("transfer-dispatch-404", ("admin", "POST", "/transfers/999999/dispatch", NONE, 404)),
    ("transfer-note-404", ("admin", "GET", "/transfers/999999/note.pdf", NONE, 404)),
    ("alert-read-404", ("admin", "POST", "/alerts/999999/read", NONE, 404)),
    ("explanation-type-404", ("admin", "GET", "/explanations/bogus/1", NONE, 404)),
    ("explanation-id-404", ("admin", "GET", "/explanations/risk/999999", NONE, 404)),
    ("trace-type-404", ("admin", "GET", "/trace/bogus/1", NONE, 404)),
    ("trace-id-404", ("admin", "GET", "/trace/proposal/999999", NONE, 404)),
    ("trace-forecast-bad-id", ("admin", "GET", "/trace/forecast/not-an-id", NONE, 404)),
    ("trace-forecast-404", ("admin", "GET", "/trace/forecast/999999:999999", NONE, 404)),
    ("audit-chain-404", ("auditor", "GET", "/audit/chain/999999", NONE, 404)),
    ("scenario-404", ("admin", "POST", "/sim/scenarios/bogus", NONE, 404)),
    (
        "upload-kind-404",
        ("admin", "POST", "/uploads/bogus", lambda i: {"files": {"file": ("x.csv", b"a\n", "text/csv")}}, 404),
    ),
    ("upload-template-404", ("admin", "GET", "/uploads/templates/bogus", NONE, 404)),
    ("upload-detail-404", ("auditor", "GET", "/uploads/999999", NONE, 404)),
    ("upload-apply-404", ("admin", "POST", "/uploads/999999/apply", NONE, 404)),
    ("po-pdf-404", ("officer", "GET", "/procurement/po/999999.pdf", NONE, 404)),
    # 422: invalid input
    ("risks-bad-level", ("admin", "GET", "/risks", lambda i: {"params": {"level": "BOGUS"}}, 422)),
    ("quality-bad-severity", ("admin", "GET", "/quality/issues", lambda i: {"params": {"severity": "BOGUS"}}, 422)),
    ("advance-too-far", ("admin", "POST", "/sim/advance", lambda i: {"params": {"days": 31}}, 422)),
    ("impact-days-range", ("admin", "POST", "/sim/impact", lambda i: {"params": {"days": 181}}, 422)),
    ("settings-unknown-key", ("admin", "PUT", "/settings", lambda i: {"json": {"no_such_setting": 1}}, 422)),
    ("settings-out-of-range", ("admin", "PUT", "/settings", lambda i: {"json": {"z": 99}}, 422)),
    ("reject-needs-reason", ("officer", "POST", "/proposals/{p}/reject", lambda i: {"json": {"reason": ""}}, 422)),
    ("cancel-needs-reason", ("officer", "POST", "/transfers/{p}/cancel", lambda i: {"json": {"reason": ""}}, 422)),
    ("edit-qty-zero", ("officer", "PATCH", "/proposals/{p}", lambda i: {"json": {"qty": 0}}, 422)),
    (
        "request-same-facility",
        (
            "officer",
            "POST",
            "/proposals",
            lambda i: {
                "json": {
                    "medicine_id": i.med["X"],
                    "from_facility_id": i.fac["A"],
                    "to_facility_id": i.fac["A"],
                    "qty": 1,
                }
            },
            422,
        ),
    ),
    (
        "request-warehouse",
        (
            "officer",
            "POST",
            "/proposals",
            lambda i: {
                "json": {
                    "medicine_id": i.med["X"],
                    "from_facility_id": i.fac["WH"],
                    "to_facility_id": i.fac["A"],
                    "qty": 1,
                }
            },
            422,
        ),
    ),
    (
        "request-unknown-medicine",
        (
            "officer",
            "POST",
            "/proposals",
            lambda i: {
                "json": {"medicine_id": 999999, "from_facility_id": i.fac["B"], "to_facility_id": i.fac["A"], "qty": 1}
            },
            404,
        ),
    ),
    ("audit-partial-receipt", ("auditor", "GET", "/audit/verify", lambda i: {"params": {"head_id": 1}}, 422)),
    ("copilot-empty-question", ("officer", "POST", "/copilot/ask", lambda i: {"json": {"question": ""}}, 422)),
    ("login-malformed", ("anon", "POST", "/auth/login", lambda i: {"json": {"email": "x"}}, 422)),
    # 409: invalid state transitions
    ("dispatch-before-approval", ("admin", "POST", "/transfers/{p}/dispatch", NONE, 409)),
    ("receive-before-dispatch", ("admin", "POST", "/transfers/{p}/receive", NONE, 409)),
    ("edit-flood-receiver", ("officer", "PATCH", "/proposals/{p}", lambda i: {"json": {"qty": 5000}}, 409)),
]


@pytest.fixture(scope="module")
def contract_db(params_seed: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Shared copy for read-only requests; state-changing ones get a private copy."""
    return copy_seed(params_seed, tmp_path_factory.mktemp("error-contract"))


@pytest.mark.parametrize("case", [c for _, c in CASES], ids=[n for n, _ in CASES])
def test_error_contract(
    case: Case,
    app_client: TestClient,
    tokens: dict[str, str],
    seed_ids: SeedIds,
    params_seed: Path,
    contract_db: Path,
    tmp_path: Path,
) -> None:
    who, method, path, kwargs, status = case
    url = API + path.replace("{p}", str(seed_ids.p_x_ba))
    db = contract_db if method == "GET" else copy_seed(params_seed, tmp_path)
    with use_database(db, params_seed):
        r = app_client.request(method, url, headers=headers(tokens, who), **kwargs(seed_ids))
    assert r.status_code == status, (method, url, r.status_code, r.text[:300])
    assert r.headers["content-type"].startswith("application/json")
    assert "detail" in r.json()


def test_state_errors_leave_the_proposal_untouched(
    app_client: TestClient, tokens: dict[str, str], seed_ids: SeedIds, fresh_db: Path
) -> None:
    pid, h = seed_ids.p_x_ba, headers(tokens, "admin")
    before = app_client.get(f"{API}/proposals/{pid}", headers=h).json()
    assert app_client.post(f"{API}/transfers/{pid}/dispatch", headers=h).status_code == 409
    assert app_client.patch(f"{API}/proposals/{pid}", json={"qty": 5000}, headers=h).status_code == 409
    after = app_client.get(f"{API}/proposals/{pid}", headers=h).json()
    assert (after["status"], after["qty"]) == (before["status"], before["qty"]) == ("PROPOSED", before["qty"])
    assert app_client.get(f"{API}/audit", params={"entity_id": str(pid)}, headers=h).json() == []
