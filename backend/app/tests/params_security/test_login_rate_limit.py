"""Brute-force protection on POST /auth/login: sliding window per client IP and per email, 429 + Retry-After,
no account enumeration, and the one-click demo login keeps working."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.core.config import get_settings
from app.core.ratelimit import SlidingWindowLimiter, client_ip, login_limiter
from app.db.models import User
from app.tests.params_security.conftest import DEMO_PASSWORD, PASSWORD

LOGIN = "/api/v1/auth/login"


def _post(client: TestClient, email: str, password: str, ip: str | None = None):  # type: ignore[no-untyped-def]
    headers = {"X-Forwarded-For": ip} if ip else {}
    return client.post(LOGIN, json={"email": email, "password": password}, headers=headers)


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


# ----------------------------------------------------------------- limiter unit
def test_sliding_window_blocks_after_max_events_and_reports_retry_after() -> None:
    clock = FakeClock()
    lim = SlidingWindowLimiter(max_events=3, window_s=60, clock=clock)
    for _ in range(2):
        lim.hit("k")
        clock.t += 10
    assert lim.retry_after("k") == 0
    lim.hit("k")  # failures at t = 1000, 1010, 1020
    assert lim.retry_after("k") == 40  # the first failure leaves the window at 1060; now 1020
    clock.t = 1059.5
    assert lim.retry_after("k") == 1  # rounded up, never 0 while blocked
    clock.t = 1060.0
    assert lim.retry_after("k") == 0  # sliding: one slot free again
    lim.hit("k")
    assert lim.retry_after("k") == 10  # next to expire: the failure at 1010


def test_limiter_keys_are_independent_reset_and_bounded() -> None:
    lim = SlidingWindowLimiter(max_events=2, window_s=60, max_keys=5, clock=FakeClock())
    lim.hit("a", "b")
    lim.hit("a")
    assert lim.retry_after("a") > 0 and lim.retry_after("b") == 0
    assert lim.retry_after("b", "a") > 0  # any blocked key blocks the attempt
    lim.reset("a")
    assert lim.retry_after("a") == 0
    for i in range(50):
        lim.hit(f"spray-{i}")
    assert len(lim) <= 5  # random-email sprays cannot grow memory without bound
    with pytest.raises(ValueError):
        SlidingWindowLimiter(0, 60)


# ----------------------------------------------------------------- client IP
def _request(peer: str, xff: str | None) -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return Request({"type": "http", "method": "POST", "path": "/", "headers": headers, "client": (peer, 1234)})


def test_client_ip_ignores_forwarded_for_unless_proxies_are_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    st = get_settings()
    monkeypatch.setattr(st, "forwarded_for_hops", 0)
    assert client_ip(_request("10.0.0.9", "1.2.3.4")) == "10.0.0.9"  # header not trusted by default
    monkeypatch.setattr(st, "forwarded_for_hops", 1)
    assert client_ip(_request("10.0.0.9", "6.6.6.6, 1.2.3.4")) == "1.2.3.4"  # spoofed left entry ignored
    assert client_ip(_request("10.0.0.9", None)) == "10.0.0.9"
    monkeypatch.setattr(st, "forwarded_for_hops", 2)
    assert client_ip(_request("10.0.0.9", "6.6.6.6, 1.2.3.4, 10.0.0.1")) == "1.2.3.4"


# ----------------------------------------------------------------- API
def test_eleventh_failed_attempt_gets_429_with_retry_after(client: TestClient, users: dict[str, User]) -> None:
    st = get_settings()
    email = users["real"].email
    for _ in range(st.login_max_failures):
        assert _post(client, email, "wrong-password").status_code == 401
    r = _post(client, email, "wrong-password")
    assert r.status_code == 429
    retry = int(r.headers["Retry-After"])
    assert 1 <= retry <= st.login_window_seconds
    assert r.json() == {"detail": "Too many failed sign-in attempts. Try again later."}
    # While blocked, even the right password is refused for an ordinary account (no oracle for guessing).
    blocked = _post(client, email, PASSWORD)
    assert blocked.status_code == 429 and "Retry-After" in blocked.headers


def test_per_email_limit_holds_across_client_ips(client: TestClient, users: dict[str, User],
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "forwarded_for_hops", 1)  # each request "from" a different IP
    email = users["real"].email
    for i in range(get_settings().login_max_failures):
        assert _post(client, email, "guess", ip=f"203.0.113.{i}").status_code == 401
    assert _post(client, email, "guess", ip="198.51.100.7").status_code == 429


def test_per_ip_limit_holds_across_emails(client: TestClient, users: dict[str, User],
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "forwarded_for_hops", 1)
    for i in range(get_settings().login_max_failures):
        assert _post(client, f"nobody{i}@medrelay.test", "guess", ip="192.0.2.50").status_code == 401
    assert _post(client, "someone.else@medrelay.test", "guess", ip="192.0.2.50").status_code == 429
    # another client is not affected, and can still sign in
    assert _post(client, users["real"].email, PASSWORD, ip="192.0.2.51").status_code == 200


def test_demo_one_click_login_survives_a_lockout(client: TestClient, users: dict[str, User]) -> None:
    demo = users["demo"].email
    for _ in range(get_settings().login_max_failures):
        assert _post(client, demo, "not-the-password").status_code == 401
    assert _post(client, demo, "not-the-password").status_code == 429  # guessing stays blocked
    ok = _post(client, demo, DEMO_PASSWORD)  # the published demo password still signs in (DEMO_MODE)
    assert ok.status_code == 200 and ok.json()["user"]["email"] == demo


def test_unknown_email_and_wrong_password_look_identical(client: TestClient, users: dict[str, User]) -> None:
    unknown = _post(client, "no.such.user@medrelay.test", "whatever")
    wrong = _post(client, users["real"].email, "whatever")
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json() == {"detail": "Incorrect email or password"}


def test_successful_login_clears_the_account_failures_only(client: TestClient, users: dict[str, User]) -> None:
    email = users["real"].email
    n = get_settings().login_max_failures
    for _ in range(n - 1):
        assert _post(client, email, "typo").status_code == 401
    assert _post(client, email, PASSWORD).status_code == 200
    # the account starts afresh, but the client IP keeps its n-1 failures: one more failure reaches the limit
    assert _post(client, email, "typo").status_code == 401
    assert _post(client, "other@medrelay.test", "typo").status_code == 429


def test_oversized_credentials_are_rejected_before_hashing(client: TestClient) -> None:
    assert client.post(LOGIN, json={"email": "a" * 300 + "@x.test", "password": "p"}).status_code == 422  # nosec B105
    assert client.post(LOGIN, json={"email": "a@x.test", "password": "p" * 5000}).status_code == 422


def test_limiter_state_starts_empty_with_every_server_start(fresh_app: FastAPI) -> None:
    login_limiter().hit("ip:192.0.2.99")
    assert len(login_limiter()) == 1
    with TestClient(fresh_app):  # lifespan startup = a (re)started server
        assert len(login_limiter()) == 0
