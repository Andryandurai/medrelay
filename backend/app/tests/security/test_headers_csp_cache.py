"""Security headers on API and SPA responses, the CSP script hash, CORS policy and static cache headers."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import REPO_DIR, Settings
from app.core.middleware import API_CSP, IMMUTABLE, inline_script_hashes, install_http_hardening, spa_csp
from app.tests.security.conftest import INLINE_SCRIPT

COMMON = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "cross-origin-opener-policy": "same-origin",
    "x-frame-options": "DENY",
}


def _directives(csp: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for part in csp.split(";"):
        name, *values = part.split()
        out[name] = values
    return out


def _assert_common(headers: object) -> None:
    for name, value in COMMON.items():
        assert headers[name] == value, name  # type: ignore[index]
    pp = headers["permissions-policy"]  # type: ignore[index]
    for feature in ("camera=()", "microphone=()", "geolocation=()", "payment=()"):
        assert feature in pp


def test_api_responses_carry_the_strict_api_headers(client: TestClient) -> None:
    for r in (client.get("/api/v1/health"), client.get("/api/v1/auth/me"), client.get("/api/v1/nope")):
        _assert_common(r.headers)
        assert r.headers["content-security-policy"] == API_CSP
        assert r.headers["cache-control"] == "no-store"
        assert "strict-transport-security" not in r.headers  # plain HTTP: no HSTS


def test_hsts_only_behind_https(client: TestClient) -> None:
    r = client.get("/api/v1/health", headers={"X-Forwarded-Proto": "https"})
    assert r.headers["strict-transport-security"].startswith("max-age=31536000")
    assert "strict-transport-security" not in client.get("/api/v1/health").headers


def test_spa_csp_contains_the_hash_of_the_inline_script(spa_client: TestClient, fresh_app: FastAPI) -> None:
    # Independent computation: the browser hashes the LF-normalised text between <script> and </script>.
    normalised = INLINE_SCRIPT.replace("\r\n", "\n")
    expected = "'sha256-" + base64.b64encode(hashlib.sha256(normalised.encode()).digest()).decode() + "'"
    r = spa_client.get("/")
    assert r.status_code == 200 and '<div id="root">' in r.text
    _assert_common(r.headers)
    d = _directives(r.headers["content-security-policy"])
    assert d["script-src"] == ["'self'", expected]  # no 'unsafe-inline' / 'unsafe-eval' for scripts
    assert d["default-src"] == ["'self'"] and d["connect-src"] == ["'self'"]
    assert d["frame-ancestors"] == ["'none'"] and d["object-src"] == ["'none'"]
    assert d["base-uri"] == ["'self'"] and d["form-action"] == ["'self'"]
    assert "https://tile.openstreetmap.org" in d["img-src"] and "data:" in d["img-src"]
    assert d["style-src-elem"] == ["'self'"]
    assert fresh_app.state.csp == r.headers["content-security-policy"]


def test_spa_csp_allows_no_inline_code_or_style_attributes() -> None:
    """No 'unsafe-inline' or 'unsafe-eval' in the SPA policy, and no style-src-attr relaxation."""
    csp = spa_csp([])
    assert "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp
    d = _directives(csp)
    assert "style-src-attr" not in d
    assert d["style-src"] == ["'self'"] and d["style-src-elem"] == ["'self'"]


def test_client_routes_get_the_spa_headers_too(spa_client: TestClient) -> None:
    for path in ("/redistribution", "/medicine/1/2", "/login"):
        r = spa_client.get(path)
        assert r.status_code == 200
        assert "sha256-" in r.headers["content-security-policy"]
        assert r.headers["cache-control"] == "no-cache"


def test_inline_script_hashes_skips_external_scripts() -> None:
    html = "<script src='/a.js'></script><SCRIPT>x()</SCRIPT><script type=module src=/b.js></script>"
    assert inline_script_hashes(html) == ["'sha256-" + base64.b64encode(hashlib.sha256(b"x()").digest()).decode() + "'"]
    assert "'unsafe-inline'" not in _directives(spa_csp([]))["script-src"]


def test_real_build_hash_matches_when_the_spa_is_built() -> None:
    index = REPO_DIR / "frontend" / "dist" / "index.html"
    if not index.exists():
        pytest.skip("frontend not built (npm run build); covered by the synthetic build above")
    from app.main import create_app

    app = create_app(static_dir=index.parent)
    hashes = inline_script_hashes(index.read_text(encoding="utf-8"))
    assert hashes, "the built index.html has an inline pre-paint script"
    for h in hashes:
        assert h in app.state.csp


def test_hashed_assets_are_immutable_and_index_is_revalidated(spa_client: TestClient) -> None:
    asset = spa_client.get("/assets/index-AbC123.js")
    assert asset.status_code == 200
    assert asset.headers["cache-control"] == IMMUTABLE == "public, max-age=31536000, immutable"
    _assert_common(asset.headers)
    for path in ("/", "/index.html", "/some/client/route"):
        assert spa_client.get(path).headers["cache-control"] == "no-cache"
    assert spa_client.get("/favicon.svg").headers["cache-control"] == "public, max-age=3600"
    assert spa_client.get("/assets/missing-123.js").status_code == 404


def test_docs_page_gets_its_own_policy(client: TestClient) -> None:
    r = client.get("/api/v1/docs")
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]
    assert "https://cdn.jsdelivr.net" in csp and "frame-ancestors 'none'" in csp


def _cors_app(origins: str) -> TestClient:
    app = FastAPI()
    install_http_hardening(app, Settings(cors_origins=origins, jwt_secret="t" * 40), None)

    @app.get("/api/v1/ping")
    def ping() -> dict:
        return {"ok": True}

    return TestClient(app)


def test_cors_only_for_configured_dev_origins() -> None:
    dev = _cors_app("http://localhost:5173")
    ok = dev.get("/api/v1/ping", headers={"Origin": "http://localhost:5173"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-credentials" not in ok.headers  # bearer tokens, no cookies
    evil = dev.get("/api/v1/ping", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in evil.headers
    prod = _cors_app("")  # production: same origin, no CORS at all
    assert (
        "access-control-allow-origin"
        not in prod.get("/api/v1/ping", headers={"Origin": "http://localhost:5173"}).headers
    )
    star = _cors_app("*")  # a wildcard is ignored, never "allow everyone"
    assert (
        "access-control-allow-origin"
        not in star.get("/api/v1/ping", headers={"Origin": "https://evil.example"}).headers
    )


def test_static_dir_traversal_is_not_served(spa_client: TestClient, spa_dir: Path) -> None:
    (spa_dir.parent / "secret.txt").write_text("top secret", encoding="utf-8")
    r = spa_client.get("/..%2fsecret.txt")
    assert "top secret" not in r.text
