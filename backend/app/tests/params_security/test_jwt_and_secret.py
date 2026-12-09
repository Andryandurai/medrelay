"""JWT hardening (pinned HS256, exp/iat/sub/iss/aud required) and the auto-generated secret."""

from __future__ import annotations

import base64
import json
import logging
import time

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core import config
from app.core.config import DEV_JWT_SECRET, MIN_SECRET_CHARS, Settings, get_settings
from app.core.security import ALGO, create_token, decode_token
from app.db.models import User


def _b64(obj: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()


def _claims(**over: object) -> dict:
    st = get_settings()
    now = int(time.time())
    base: dict = {"sub": "1", "role": "ADMIN", "iss": st.jwt_issuer, "aud": st.jwt_audience,
                  "iat": now, "exp": now + 600}
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


def _signed(claims: dict, key: str | None = None, alg: str = ALGO) -> str:
    return jwt.encode(claims, key or get_settings().jwt_secret, algorithm=alg)


# ----------------------------------------------------------------- tokens
def test_valid_token_round_trip_carries_issuer_and_audience() -> None:
    claims = decode_token(create_token(7, "OFFICER"))
    st = get_settings()
    assert claims is not None
    assert claims["sub"] == "7" and claims["role"] == "OFFICER"
    assert claims["iss"] == st.jwt_issuer and claims["aud"] == st.jwt_audience
    assert claims["exp"] - claims["iat"] == st.jwt_expire_minutes * 60
    assert jwt.get_unverified_header(create_token(7, "OFFICER"))["alg"] == "HS256"


def test_alg_none_token_is_rejected() -> None:
    token = _b64({"alg": "none", "typ": "JWT"}) + "." + _b64(_claims()) + "."
    assert decode_token(token) is None


def test_other_algorithm_with_the_right_key_is_rejected() -> None:
    assert decode_token(_signed(_claims(), alg="HS512")) is None  # algorithm pinned to HS256


def test_tampered_payload_is_rejected() -> None:
    header, _payload, sig = create_token(5, "AUDITOR").split(".")
    forged = header + "." + _b64(_claims(sub="5", role="ADMIN")) + "." + sig
    assert decode_token(forged) is None


def test_token_signed_with_another_key_is_rejected() -> None:
    assert decode_token(_signed(_claims(), key="x" * 64)) is None
    assert decode_token(_signed(_claims(), key=DEV_JWT_SECRET)) is None  # the public dev default


@pytest.mark.parametrize("claims", [
    {"exp": int(time.time()) - 5},       # expired
    {"exp": None},                        # no expiry at all
    {"iat": None},                        # no issued-at
    {"iss": "someone-else"},              # wrong issuer
    {"iss": None},                        # no issuer
    {"aud": "another-app"},               # wrong audience
    {"aud": None},                        # no audience
    {"sub": None},                        # no subject
])
def test_bad_claims_are_rejected(claims: dict) -> None:
    assert decode_token(_signed(_claims(**claims))) is None


@pytest.mark.parametrize("token", ["", "abc", "a.b.c", "Bearer x.y.z"])
def test_malformed_tokens_are_rejected(token: str) -> None:
    assert decode_token(token) is None


def test_api_rejects_forged_tokens_with_401(client: TestClient, users: dict[str, User]) -> None:
    uid = str(users["real"].id)
    good = create_token(users["real"].id, "OFFICER")
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {good}"}).status_code == 200
    forged = [
        _b64({"alg": "none", "typ": "JWT"}) + "." + _b64(_claims(sub=uid)) + ".",
        _signed(_claims(sub=uid, exp=int(time.time()) - 1)),
        _signed(_claims(sub=uid), key=DEV_JWT_SECRET),
        _signed(_claims(sub=uid, aud="another-app")),
    ]
    for token in forged:
        r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401, token


# ----------------------------------------------------------------- secret
@pytest.mark.parametrize("value", ["", DEV_JWT_SECRET, "change-me-to-64-random-characters", "  "])
def test_placeholder_secret_is_replaced_by_a_strong_process_secret(value: str) -> None:
    st = Settings(jwt_secret=value)
    assert st.jwt_secret_generated
    assert st.jwt_secret not in config.PLACEHOLDER_SECRETS
    assert len(st.jwt_secret) >= 64  # 48 random bytes, base64url
    assert Settings(jwt_secret=value).jwt_secret == st.jwt_secret  # stable within the process


def test_explicit_strong_secret_is_kept() -> None:
    strong = "k" * 40
    st = Settings(jwt_secret=strong)
    assert st.jwt_secret == strong and not st.jwt_secret_generated


def test_generated_secret_is_warned_about_but_never_logged(caplog: pytest.LogCaptureFixture,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "_warned_generated", False)
    with caplog.at_level(logging.WARNING, logger="medrelay.config"):
        st = Settings(jwt_secret=DEV_JWT_SECRET)
    assert any("JWT_SECRET is unset" in r.getMessage() for r in caplog.records)
    assert st.jwt_secret not in caplog.text
    assert st.jwt_secret not in repr(st)  # repr=False: not in reprs, logs or tracebacks
    assert "gemini_api_key" not in repr(Settings(jwt_secret=DEV_JWT_SECRET, gemini_api_key="AIza-test-only"))


def test_short_secret_is_kept_with_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="medrelay.config"):
        st = Settings(jwt_secret="short-but-set")  # nosec B106
    assert st.jwt_secret == "short-but-set"  # nosec B105
    assert f"shorter than {MIN_SECRET_CHARS}" in caplog.text
    assert "short-but-set" not in caplog.text
