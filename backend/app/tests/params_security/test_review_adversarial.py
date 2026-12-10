"""Adversarial review of the security package (independent reviewer, 9 Dec 2026).

Attempts to break what the package claims: bypass the login limiter (parallel requests, email variants, spoofed
forwarding headers), lock the one-click demo login out, find responses without the security headers, leak the
signing secret or a bearer token into the server log, and exhaust memory with parallel argon2 work.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import security
from app.core.config import get_settings, process_secret
from app.core.middleware import API_CSP
from app.core.ratelimit import SlidingWindowLimiter
from app.core.security import create_token
from app.db.models import User
from app.tests.params_security.conftest import DEMO_PASSWORD, PASSWORD

LOGIN = "/api/v1/auth/login"


def _post(client: TestClient, email: str, password: str, headers: dict[str, str] | None = None) -> httpx.Response:
    return client.post(LOGIN, json={"email": email, "password": password}, headers=headers or {})


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


# ----------------------------------------------------------------- limiter bypass attempts
def test_parallel_failed_logins_cannot_exceed_the_limit(client: TestClient, users: dict[str, User]) -> None:
    """Check-then-act race: requests sent together all passed the limit check before the first (slow, argon2)
    failure was recorded, so a burst got far more than LOGIN_MAX_FAILURES guesses per window. The attempt must be
    counted atomically with the check."""
    n = get_settings().login_max_failures
    workers = 3 * n
    barrier = threading.Barrier(workers)

    def attempt(_: int) -> int:
        barrier.wait()
        return _post(client, users["real"].email, "wrong-password").status_code

    with ThreadPoolExecutor(max_workers=workers) as pool:
        codes = list(pool.map(attempt, range(workers)))
    assert codes.count(401) <= n, codes  # at most n passwords were actually checked
    assert codes.count(401) + codes.count(429) == workers, codes


def test_limiter_acquire_is_an_atomic_check_and_count() -> None:
    lim = SlidingWindowLimiter(max_events=3, window_s=60, clock=FakeClock())
    barrier = threading.Barrier(40)

    def grab(_: int) -> int:
        barrier.wait()
        return lim.acquire("ip:x", "email:y")[0]

    with ThreadPoolExecutor(max_workers=40) as pool:
        waits = list(pool.map(grab, range(40)))
    assert waits.count(0) == 3  # exactly max_events attempts admitted, however the threads interleave
    assert all(w > 0 for w in waits if w)


def test_limiter_undo_gives_back_an_attempt_that_was_not_a_failure() -> None:
    clock = FakeClock()
    lim = SlidingWindowLimiter(max_events=2, window_s=60, clock=clock)
    retry, stamp = lim.acquire("ip:x")
    assert retry == 0 and stamp is not None
    clock.t += 1
    assert lim.acquire("ip:x")[0] == 0
    assert lim.acquire("ip:x")[0] > 0  # limit reached
    lim.undo(stamp, "ip:x")  # e.g. the first attempt was a correct password
    assert lim.acquire("ip:x")[0] == 0
    lim.undo(12345.0, "ip:x", "never-seen")  # unknown stamp or key: no error


def test_email_case_and_whitespace_variants_share_one_counter(client: TestClient, users: dict[str, User],
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "forwarded_for_hops", 1)  # a new client IP per request: only the email key
    n = get_settings().login_max_failures
    base = users["real"].email
    variants = [base.upper(), f"  {base}  ", base.title(), base.swapcase(), f"\t{base.upper()}\n"]
    for i in range(n):
        r = _post(client, variants[i % len(variants)], "guess", {"X-Forwarded-For": f"203.0.113.{i}"})
        assert r.status_code == 401
    assert _post(client, base, PASSWORD, {"X-Forwarded-For": "198.51.100.1"}).status_code == 429


def test_spoofed_forwarding_headers_cannot_reset_the_ip_budget(client: TestClient, users: dict[str, User]) -> None:
    """Default deployment knowledge = none (FORWARDED_FOR_HOPS=0): a client inventing X-Forwarded-For / X-Real-IP /
    Forwarded values for each request still shares one per-IP budget (password spraying across emails)."""
    assert get_settings().forwarded_for_hops == 0
    n = get_settings().login_max_failures
    for i in range(n):
        spoof = {"X-Forwarded-For": f"10.9.{i}.1", "X-Real-IP": f"10.8.{i}.1", "Forwarded": f"for=10.7.{i}.1"}
        assert _post(client, f"spray{i}@medrelay.test", "Summer2026!", spoof).status_code == 401
    assert _post(client, users["real"].email, "Summer2026!", {"X-Forwarded-For": "10.99.99.1"}).status_code == 429


# ----------------------------------------------------------------- demo login lockout attempts
def test_demo_login_works_while_a_shared_ip_is_blocked(client: TestClient, users: dict[str, User]) -> None:
    """Someone else behind the same address (a venue NAT) used up the IP budget on other emails."""
    n = get_settings().login_max_failures
    for i in range(n):
        assert _post(client, f"stranger{i}@medrelay.test", "bad").status_code == 401
    assert _post(client, users["real"].email, PASSWORD).status_code == 429  # ordinary accounts wait
    demo = users["demo"].email
    ok = _post(client, f" {demo.upper()} ", DEMO_PASSWORD)  # one-click card (any case) still signs in
    assert ok.status_code == 200 and ok.json()["user"]["email"] == demo
    assert _post(client, demo, "bad").status_code == 429  # but guessing stays blocked


def test_no_demo_exemption_when_demo_mode_is_off(client: TestClient, users: dict[str, User],
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    demo = users["demo"].email
    assert _post(client, demo, DEMO_PASSWORD).status_code == 403  # demo accounts disabled
    for _ in range(get_settings().login_max_failures):
        assert _post(client, demo, "bad").status_code == 401
    assert _post(client, demo, DEMO_PASSWORD).status_code == 429  # no exemption outside DEMO_MODE


# ----------------------------------------------------------------- headers on every error response
def _over_limit_body() -> bytes:
    return b'{"email": "' + b"a" * (get_settings().max_body_bytes + 10) + b'"}'


@pytest.mark.parametrize(("method", "path", "kwargs", "status"), [
    ("GET", "/api/v1/auth/me", {}, 401),
    ("GET", "/api/v1/auth/me", {"headers": {"Authorization": "Bearer forged.token.value"}}, 401),
    ("GET", "/api/v1/no-such-endpoint", {}, 404),
    ("DELETE", LOGIN, {}, 405),
    ("POST", LOGIN, {"json": {}}, 422),
    ("POST", LOGIN, {"content": b"{not json", "headers": {"Content-Type": "application/json"}}, 422),
    ("POST", LOGIN, {"content": _over_limit_body(), "headers": {"Content-Type": "application/json"}}, 413),
])
def test_error_responses_carry_the_security_headers(client: TestClient, method: str, path: str, kwargs: dict,
                                                     status: int) -> None:
    r = client.request(method, path, **kwargs)
    assert r.status_code == status
    assert r.headers["content-security-policy"] == API_CSP
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"


def test_429_carries_the_security_headers(client: TestClient, users: dict[str, User]) -> None:
    for _ in range(get_settings().login_max_failures):
        _post(client, users["real"].email, "bad")
    r = _post(client, users["real"].email, "bad")
    assert r.status_code == 429 and r.headers["content-security-policy"] == API_CSP
    assert r.headers["cache-control"] == "no-store" and "retry-after" in r.headers


@pytest.fixture
def page_boom_client(fresh_app: FastAPI) -> Iterator[TestClient]:
    @fresh_app.get("/__boom-page")
    def boom() -> dict:
        raise ValueError("token=eyJhbGciOiJIUzI1NiJ9.secret")

    fresh_app.router.routes.insert(0, fresh_app.router.routes.pop())  # ahead of the SPA catch-all
    with TestClient(fresh_app, raise_server_exceptions=False) as c:
        yield c


def test_500_outside_the_api_is_generic_and_carries_headers(page_boom_client: TestClient) -> None:
    r = page_boom_client.get("/__boom-page")
    assert r.status_code == 500 and r.json() == {"detail": "Internal error"}
    assert "eyJ" not in r.text
    assert r.headers["content-security-policy"] == API_CSP  # strictest policy for the error body
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"


# ----------------------------------------------------------------- caching and conditional requests
def test_index_revalidation_keeps_no_cache_and_csp(spa_client: TestClient) -> None:
    first = spa_client.get("/index.html")
    assert first.status_code == 200 and first.headers["cache-control"] == "no-cache"
    etag = first.headers["etag"]
    again = spa_client.get("/redistribution", headers={"If-None-Match": etag})
    assert again.status_code in (200, 304)
    assert again.headers["cache-control"] == "no-cache"  # never the immutable asset policy
    assert "script-src 'self' 'sha256-" in again.headers["content-security-policy"]
    missing = spa_client.get("/assets/index-OldHash.js")  # an asset from a previous deploy
    assert missing.status_code == 404
    assert "immutable" not in missing.headers.get("cache-control", "")  # a 404 must not be cached for a year


# ----------------------------------------------------------------- secrets and tokens never reach the log
def test_bearer_token_and_signing_secret_never_reach_the_log(page_boom_client: TestClient, users: dict[str, User],
                                                             caplog: pytest.LogCaptureFixture) -> None:
    token = create_token(users["demo"].id, "ADMIN")
    with caplog.at_level(logging.DEBUG):
        page_boom_client.get("/__boom-page", headers={"Authorization": f"Bearer {token}"})
        page_boom_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}x"})
    text = caplog.text + "".join(str(r.exc_info[1]) for r in caplog.records if r.exc_info)
    assert token not in text
    assert get_settings().jwt_secret not in text and process_secret() not in text
    assert get_settings().jwt_secret not in repr(get_settings())


# ----------------------------------------------------------------- memory: parallel argon2 work is capped
def test_parallel_password_checks_are_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    """argon2id (m = 64 MiB) allocates 64 MiB per verification; 40 parallel logins (the threadpool size) would need
    ~2.5 GiB, which kills a 512 MB container. Verifications beyond the cap wait for a slot instead."""
    active = 0
    peak = 0
    lock = threading.Lock()

    class SlowHasher:  # stands in for argon2's PasswordHasher (its attributes are read-only)
        def verify(self, hashed: str, plain: str) -> bool:
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.05)
            with lock:
                active -= 1
            return False

    monkeypatch.setattr(security, "_ph", SlowHasher())
    barrier = threading.Barrier(16)

    def check(_: int) -> bool:
        barrier.wait()
        return security.verify_password("guess", "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA")

    with ThreadPoolExecutor(max_workers=16) as pool:
        assert not any(pool.map(check, range(16)))
    assert 1 <= peak <= security.MAX_PARALLEL_HASHES


def test_blocked_guesses_at_a_demo_account_cost_no_argon2_work(client: TestClient, users: dict[str, User],
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """The demo exemption checked the password with argon2 (64 MiB, ~0.5 s) on EVERY blocked request for a demo
    email, so the limiter did not bound the hashing work of a flood aimed at a demo account. The published password
    is compared first (constant time); argon2 runs only for that password."""
    import app.api.v1.auth as auth_api

    calls: list[str] = []
    real_verify = auth_api.verify_password

    def counting_verify(plain: str, hashed: str) -> bool:
        calls.append(plain)
        return real_verify(plain, hashed)

    monkeypatch.setattr(auth_api, "verify_password", counting_verify)
    demo = users["demo"].email
    for _ in range(get_settings().login_max_failures):
        assert _post(client, demo, "bad").status_code == 401
    for guess in ("bad-1", "bad-2", "Demo@12346", "பாஸ்வேர்ட்", ""):  # incl. non-ASCII and empty: no 500
        assert _post(client, demo, guess).status_code == 429
    assert calls == []  # no argon2 verification while blocked
    assert _post(client, demo, DEMO_PASSWORD).status_code == 200
    assert calls == [DEMO_PASSWORD]  # only the published password reaches argon2


# ----------------------------------------------------------------- second review pass (10 Dec)
def test_docs_policy_only_on_the_docs_pages(fresh_app: FastAPI, spa_client: TestClient) -> None:
    """The relaxed docs CSP ('unsafe-inline' scripts, jsDelivr) was chosen by a bare prefix match, so any SPA URL
    starting with /redoc (e.g. /redoc-x, served index.html) ran under it. Only the docs pages may get it."""
    from app.core.middleware import DOCS_CSP

    for page in ("/redoc-x", "/redocument", "/redoc.evil", "/redoc/x"):
        r = spa_client.get(page)
        assert r.status_code == 200 and "<div id=\"root\">" in r.text  # the SPA ...
        assert r.headers["content-security-policy"] == fresh_app.state.csp  # ... under the SPA policy
        assert "'unsafe-inline'" not in r.headers["content-security-policy"].split("script-src")[1].split(";")[0]
    near_miss = spa_client.get("/api/v1/docsx")
    assert near_miss.status_code == 404
    assert near_miss.headers["content-security-policy"] == API_CSP and near_miss.headers["cache-control"] == "no-store"
    for page in ("/api/v1/docs", "/redoc"):
        r = spa_client.get(page)
        assert r.status_code == 200 and r.headers["content-security-policy"] == DOCS_CSP, page


def test_client_ip_reads_every_forwarded_for_line(client: TestClient, users: dict[str, User],
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """Behind one proxy (FORWARDED_FOR_HOPS=1) the client's own X-Forwarded-For line came first and was the only
    one read, so a proxy that appends its own line let the client pick a new per-IP key on every request."""
    monkeypatch.setattr(get_settings(), "forwarded_for_hops", 1)
    n = get_settings().login_max_failures
    for i in range(n):
        forged_then_proxy = [("X-Forwarded-For", f"10.1.{i}.1"), ("X-Forwarded-For", "198.51.100.9")]
        r = client.post(LOGIN, json={"email": f"spray{i}@medrelay.test", "password": "x"}, headers=forged_then_proxy)
        assert r.status_code == 401
    last = [("X-Forwarded-For", "10.1.99.1"), ("X-Forwarded-For", "198.51.100.9")]
    r = client.post(LOGIN, json={"email": users["real"].email, "password": PASSWORD}, headers=last)
    assert r.status_code == 429  # one per-IP budget: the address the proxy appended
    one_line = client.post(LOGIN, json={"email": users["real"].email, "password": PASSWORD},
                           headers={"X-Forwarded-For": "10.1.99.1, 198.51.100.9"})
    assert one_line.status_code == 429  # same chain written as one line: same key
