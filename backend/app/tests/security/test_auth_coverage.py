"""Every /api/v1 endpoint requires a valid token, except an explicit public allow-list (project rule:
"RBAC on every endpoint (tested)"). Walks the real route table, so a new router cannot forget auth silently."""

from __future__ import annotations

import importlib
import re

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core.security import create_token

# (method, path) pairs that are public on purpose.
PUBLIC = {
    ("GET", "/api/v1/health"),  # liveness probe (container HEALTHCHECK)
    ("POST", "/api/v1/auth/login"),  # sign-in
    ("GET", "/api/v1/auth/demo-accounts"),  # demo cards; 404 unless DEMO_MODE=true
}


def _api_routes() -> list[tuple[str, str]]:
    """Every (method, path) the app serves under /api/v1, from the OpenAPI document (FastAPI >= 0.16x keeps
    included routers as lazy wrappers in app.routes, so the schema is the reliable full list)."""
    from app.main import app

    paths = app.openapi()["paths"]
    out = [
        (method.upper(), path)
        for path, ops in paths.items()
        if path.startswith("/api/v1")
        for method in ops
        if method in {"get", "post", "put", "patch", "delete"}
    ]
    # a route hidden from the schema would be missed above: there must be none in the API routers
    from app import main

    hidden = [
        f"{name}:{r.path}"
        for name in main.LOADED
        for r in importlib.import_module(f"app.api.v1.{name}").router.routes
        if isinstance(r, APIRoute) and not r.include_in_schema
    ]
    assert hidden == []
    return sorted(out)


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


def test_route_table_is_not_empty() -> None:
    routes = _api_routes()
    assert len(routes) > 60, len(routes)
    assert PUBLIC <= set(routes)


def test_every_non_public_endpoint_rejects_anonymous_and_forged_callers(client: TestClient) -> None:
    forged = create_token(1, "ADMIN")[:-4] + "AAAA"  # signature tampered
    leaks: list[str] = []
    for method, path in _api_routes():
        if (method, path) in PUBLIC:
            continue
        url = _concrete(path)
        anonymous = client.request(method, url)
        tampered = client.request(method, url, headers={"Authorization": f"Bearer {forged}"})
        if anonymous.status_code != 401 or tampered.status_code != 401:
            leaks.append(f"{method} {path}: anonymous={anonymous.status_code} forged={tampered.status_code}")
    assert leaks == [], "\n".join(leaks)
