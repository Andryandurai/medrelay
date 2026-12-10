"""API hardening: demo tokens after DEMO_MODE is off, unique OpenAPI ids, the reset gate, one simulation write
at a time, bounded ids and request bodies, and the copilot throttle."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exclusive import BUSY, exclusive_sim_write
from app.core.security import hash_password
from app.db.models import User
from app.tests.conftest import login
from app.tests.security.conftest import DEMO_PASSWORD, PASSWORD

API = "/api/v1"


def test_demo_token_is_refused_once_demo_mode_is_off(client: TestClient, users: dict[str, User],
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    demo = login(client, users["demo"].email, DEMO_PASSWORD)
    real = login(client, users["real"].email, PASSWORD)
    assert client.get(f"{API}/auth/me", headers=demo).status_code == 200  # control: demo mode is on
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    r = client.get(f"{API}/auth/me", headers=demo)
    assert r.status_code == 401
    assert r.json()["detail"] == "Demo accounts are disabled"
    assert client.get(f"{API}/auth/me", headers=real).status_code == 200  # ordinary accounts keep working


def test_openapi_operation_ids_are_unique_and_health_answers_head(client: TestClient) -> None:
    spec = client.get(f"{API}/openapi.json").json()
    ids = [op["operationId"] for ops in spec["paths"].values() for op in ops.values()]
    assert len(ids) == len(set(ids)), sorted(i for i in ids if ids.count(i) > 1)
    assert "head" not in spec["paths"][f"{API}/health"]
    assert client.head(f"{API}/health").status_code == 200  # uptime probes keep working


def _real_admin(db_session: Session) -> User:
    """An ordinary (non-demo) admin: demo tokens stop working once demo mode is off."""
    admin = User(email="admin.real@medrelay.test", name="Test Admin", title="Admin", role="ADMIN",
                 password_hash=hash_password(PASSWORD), is_demo=False)
    db_session.add(admin)
    db_session.commit()
    return admin


def test_reset_is_refused_outside_demo_mode(client: TestClient, db_session: Session,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    h = login(client, _real_admin(db_session).email, PASSWORD)
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    r = client.post(f"{API}/sim/reset", headers=h)
    assert r.status_code == 404  # the seed is never copied over a production database
    assert r.json()["detail"] == "Not found"


def test_simulation_writes_run_one_at_a_time(client: TestClient, db_session: Session) -> None:
    h = login(client, _real_admin(db_session).email, PASSWORD)
    with exclusive_sim_write():  # another simulation step is running
        for path in ("/sim/advance", "/sim/scenarios/flood", "/sim/reset", "/engine/recompute"):
            r = client.post(f"{API}{path}", headers=h)
            assert r.status_code == 409, (path, r.status_code)
            assert r.json()["detail"] == BUSY
    with exclusive_sim_write():  # the refusals did not keep the lock
        pass


def _int_id_params(spec: dict) -> list[tuple[str, dict]]:
    out = []
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            for prm in op.get("parameters", []):
                schemas = [prm.get("schema", {}), *prm.get("schema", {}).get("anyOf", [])]
                if prm["name"].endswith("_id") and any(x.get("type") == "integer" for x in schemas):
                    out.append((f"{method.upper()} {path} {prm['name']}", next(x for x in schemas if "type" in x
                                                                              and x["type"] == "integer")))
    return out


def test_every_integer_id_parameter_is_bounded(client: TestClient, db_session: Session) -> None:
    params = _int_id_params(client.get(f"{API}/openapi.json").json())
    assert len(params) > 30
    assert [name for name, sch in params if sch.get("maximum") != 2**63 - 1] == []
    h = login(client, _real_admin(db_session).email, PASSWORD)
    for url in (f"/facilities/{2**70}", f"/proposals/{2**70}", f"/availability?medicine_id={2**70}",
                f"/transfers/{2**70}/note.pdf", "/facilities/0"):
        assert client.get(f"{API}{url}", headers=h).status_code == 422, url  # was 500 (SQLite overflow) / 404

def test_copilot_questions_are_throttled_per_user(client: TestClient, db_session: Session,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.v1 import copilot as copilot_router
    from app.core import ratelimit

    monkeypatch.setattr(ratelimit, "_copilot_limiter", ratelimit.SlidingWindowLimiter(2, 60))
    monkeypatch.setattr(copilot_router, "ask", lambda db, user, question, lang="en": {"answer": question})
    h = login(client, _real_admin(db_session).email, PASSWORD)
    codes = [client.post(f"{API}/copilot/ask", headers=h, json={"question": "Where is X?"}).status_code
             for _ in range(3)]
    assert codes == [200, 200, 429]
    r = client.post(f"{API}/copilot/ask", headers=h, json={"question": "Where is X?"})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    assert ratelimit.COPILOT_MAX_QUESTIONS == 30  # the production limit: 30 questions per user and minute


def test_request_bodies_and_limits_are_bounded(client: TestClient, db_session: Session) -> None:
    h = {**login(client, _real_admin(db_session).email, PASSWORD), "Content-Type": "application/json"}
    nan_budget = client.post(f"{API}/procurement/po", headers=h, content=b'{"suggestion_ids": [1], "budget_inr": NaN}')
    assert nan_budget.status_code == 422  # NaN used to switch the budget cap off (total > NaN is always False)
    assert client.get(f"{API}/procurement/suggestions?budget_inr=nan", headers=h).status_code == 422
    too_many = {"suggestion_ids": list(range(1, 1002))}
    assert client.post(f"{API}/procurement/po", headers=h, json=too_many).status_code == 422
    assert client.post(f"{API}/proposals/1/reject", headers=h, json={"reason": "x" * 501}).status_code == 422
    assert client.post(f"{API}/transfers/1/cancel", headers=h, json={"reason": "x" * 501}).status_code == 422
    assert client.patch(f"{API}/proposals/1", headers=h, json={"qty": 1_000_001}).status_code == 422
    big = {"medicine_id": 1, "from_facility_id": 1, "to_facility_id": 2, "qty": 1_000_001}
    assert client.post(f"{API}/proposals", headers=h, json=big).status_code == 422
    assert client.get(f"{API}/engine/runs?limit=-1", headers=h).status_code == 422  # was SQLite LIMIT -1 (no limit)
    assert client.get(f"{API}/engine/runs?limit=1000", headers=h).status_code == 200  # still capped at 100
