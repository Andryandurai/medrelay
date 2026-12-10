"""API hardening of the routers and services: demo tokens and DEMO_MODE, facility scope, simulation guards."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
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
