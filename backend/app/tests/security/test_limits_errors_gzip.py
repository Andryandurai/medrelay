"""Request body limit (413), the generic 500 handler, and gzip for large responses."""

from __future__ import annotations

import gzip
import logging
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.responses import Response
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.middleware import API_CSP, GZIP_MIN_BYTES
from app.core.security import create_token
from app.db.models import User

LIMIT = get_settings().max_body_bytes


def test_body_over_the_limit_is_rejected_with_413(client: TestClient) -> None:
    assert LIMIT == 3 * 1024 * 1024
    big = b'{"email": "' + b"a" * LIMIT + b'", "password": "x"}'
    r = client.post("/api/v1/auth/login", content=big, headers={"Content-Type": "application/json"})
    assert r.status_code == 413
    assert r.json() == {"detail": "Request body too large (limit 3 MB)"}
    assert r.headers["x-content-type-options"] == "nosniff"  # headers on error responses too


def test_chunked_body_over_the_limit_is_rejected_while_streaming(client: TestClient) -> None:
    def chunks() -> Iterator[bytes]:
        yield b'{"email": "'
        for _ in range(4):
            yield b"a" * (1024 * 1024)
        yield b'", "password": "x"}'

    r = client.post("/api/v1/auth/login", content=chunks(), headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_body_under_the_limit_is_processed_normally(client: TestClient) -> None:
    r = client.post("/api/v1/auth/login", json={"email": "nobody@medrelay.test", "password": "x" * 1000})
    assert r.status_code == 401


def test_upload_over_the_limit_is_rejected_with_413(client: TestClient, users: dict[str, User]) -> None:
    token = create_token(users["demo"].id, "ADMIN")
    payload = b"date,facility_code,medicine_code,qty_issued\n" + b"2026-12-01,DH-01,MED-01,5\n" * 140_000
    assert len(payload) > LIMIT
    r = client.post(
        "/api/v1/uploads/consumption",
        files={"file": ("big.csv", payload, "text/csv")},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 413


@pytest.fixture
def boom_client(fresh_app: FastAPI) -> Iterator[TestClient]:
    @fresh_app.post("/api/v1/__boom")
    def boom() -> dict:
        raise RuntimeError("db password=hunter2 at C:/secret/path.py line 42")

    with TestClient(fresh_app, raise_server_exceptions=False) as c:
        yield c


def test_unhandled_error_returns_a_generic_500(boom_client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR, logger="medrelay.http"):
        r = boom_client.post("/api/v1/__boom")
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal error"}
    for leak in ("hunter2", "Traceback", "RuntimeError", "secret/path"):
        assert leak not in r.text
    assert r.headers["content-security-policy"] == API_CSP
    assert r.headers["x-content-type-options"] == "nosniff"
    # ... while the server log keeps the full detail for the operator
    assert any(rec.exc_info and "hunter2" in str(rec.exc_info[1]) for rec in caplog.records)


def test_large_json_is_gzipped(client: TestClient) -> None:
    plain = client.get("/api/v1/openapi.json", headers={"Accept-Encoding": "identity"})
    zipped = client.get("/api/v1/openapi.json", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in plain.headers
    assert zipped.headers["content-encoding"] == "gzip"
    assert "accept-encoding" in zipped.headers["vary"].lower()
    assert zipped.json() == plain.json()  # httpx decodes transparently
    raw = len(plain.content)
    on_wire = zipped.num_bytes_downloaded  # compressed bytes actually received
    assert raw > 50_000
    assert on_wire < raw * 0.25
    assert gzip.decompress(gzip.compress(plain.content)) == plain.content  # sanity: lossless


def test_small_responses_and_pdfs_are_not_gzipped(fresh_app: FastAPI) -> None:
    @fresh_app.get("/api/v1/__pdf")
    def pdf() -> Response:
        return Response(b"%PDF-1.4 " + b"0" * 5000, media_type="application/pdf")

    fresh_app.router.routes.insert(0, fresh_app.router.routes.pop())  # ahead of the SPA catch-all
    with TestClient(fresh_app) as c:
        small = c.get("/api/v1/health", headers={"Accept-Encoding": "gzip"})
        assert len(small.content) < GZIP_MIN_BYTES and "content-encoding" not in small.headers
        assert "content-encoding" not in c.get("/api/v1/__pdf", headers={"Accept-Encoding": "gzip"}).headers
        js = c.get("/assets/index-AbC123.js", headers={"Accept-Encoding": "gzip"})
        assert js.headers["content-encoding"] == "gzip"
