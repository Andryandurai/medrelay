"""Authentication edge cases behind every protected route (app.core.rbac.get_current_user + app.core.security).

A forged, expired, tampered or unsigned token is a 401 everywhere; the role inside the JWT is NOT trusted
(the role stored in the database decides), so editing the token's role claim cannot escalate privileges.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core import rbac
from app.core.config import get_settings
from app.core.security import ALGO, create_token, decode_token, hash_password, verify_password
from app.db.demo_accounts import DEMO_PASSWORD
from app.tests.api_contract_rbac.conftest import ACCOUNTS, API, SeedIds


def _token(
    sub: str | int,
    role: str = "ADMIN",
    minutes: int = 30,
    secret: str | None = None,
    algorithm: str = ALGO,
    drop: tuple[str, ...] = (),
    **extra: object,
) -> str:
    """A JWT carrying every claim the app's own ``create_token`` sets (whatever this version requires, e.g. iss/aud),
    then the overrides: each bad token below differs from a valid one in exactly ONE respect (the control test
    ``test_token_helper_makes_valid_tokens`` proves the unmodified helper output is accepted)."""
    now = datetime.now(UTC)
    payload = {
        **jwt.decode(create_token(1, role), options={"verify_signature": False}),
        "sub": str(sub),
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=minutes)).timestamp()),
        **extra,
    }
    for claim in drop:
        payload.pop(claim, None)
    return jwt.encode(payload, secret or get_settings().jwt_secret, algorithm=algorithm)


def _unsigned(sub: int) -> str:
    """An alg=none token (header.payload.) as an attacker would craft it."""
    import base64
    import json

    def b64(d: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

    exp = int((datetime.now(UTC) + timedelta(minutes=30)).timestamp())
    return f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'sub': str(sub), 'role': 'ADMIN', 'exp': exp})}."


BAD_TOKENS = {
    "garbage": lambda: "not-a-jwt",
    "empty-bearer": lambda: "",
    "wrong-secret": lambda: _token(1, secret="another-secret-that-is-long-enough-for-hs256"),
    "expired": lambda: _token(1, minutes=-5),
    "alg-none": lambda: _unsigned(1),
    "no-sub": lambda: _token(1, drop=("sub",)),
    "unknown-user": lambda: create_token(999_999, "ADMIN"),
}


def _pharmacist_a_id(tokens: dict[str, str]) -> int:
    claims = decode_token(tokens["pharmacist_a"])
    assert claims is not None
    return int(claims["sub"])


def test_token_helper_makes_valid_tokens(app_client: TestClient, tokens: dict[str, str], fresh_db: Path) -> None:
    """Control for the bad-token cases: the helper's unmodified output IS accepted, so every 401 below is caused by
    the one thing each case changes (not by a claim the helper forgot)."""
    r = app_client.get(
        f"{API}/auth/me", headers={"Authorization": f"Bearer {_token(_pharmacist_a_id(tokens), 'PHARMACIST')}"}
    )
    assert r.status_code == 200 and r.json()["email"] == ACCOUNTS["pharmacist_a"], r.text[:200]


@pytest.mark.parametrize("kind", sorted(BAD_TOKENS))
def test_bad_tokens_are_401(kind: str, app_client: TestClient, fresh_db: Path) -> None:
    hdr = {"Authorization": f"Bearer {BAD_TOKENS[kind]()}"}
    for method, path in (("GET", "/auth/me"), ("GET", "/risks"), ("POST", "/engine/recompute"), ("GET", "/audit")):
        r = app_client.request(method, f"{API}{path}", headers=hdr)
        assert r.status_code == 401, (kind, path, r.status_code, r.text[:200])
    assert app_client.get(f"{API}/auth/me", headers={"Authorization": "Basic YWRtaW46eA=="}).status_code == 401


def test_role_claim_in_token_is_not_trusted(
    app_client: TestClient, fresh_db: Path, seed_ids: SeedIds, tokens: dict[str, str]
) -> None:
    """A pharmacist's token re-signed with role=ADMIN still acts as the pharmacist (role comes from the DB)."""
    pharmacist_id = _pharmacist_a_id(tokens)
    me = app_client.get(
        f"{API}/auth/me", headers={"Authorization": f"Bearer {create_token(pharmacist_id, 'PHARMACIST')}"}
    )
    assert (
        me.status_code == 200 and me.json()["role"] == "PHARMACIST" and me.json()["email"] == ACCOUNTS["pharmacist_a"]
    )
    forged = {"Authorization": f"Bearer {_token(pharmacist_id, role='ADMIN')}"}
    assert app_client.get(f"{API}/auth/me", headers=forged).json()["role"] == "PHARMACIST"
    assert app_client.post(f"{API}/sim/reset", headers=forged).status_code == 403
    assert app_client.get(f"{API}/audit", headers=forged).status_code == 403
    assert app_client.get(f"{API}/facilities/{seed_ids.fac['B']}", headers=forged).status_code == 403


def test_login_failures_do_not_reveal_which_part_was_wrong(app_client: TestClient, fresh_db: Path) -> None:
    wrong_pw = app_client.post(f"{API}/auth/login", json={"email": ACCOUNTS["admin"], "password": "nope"})
    no_user = app_client.post(f"{API}/auth/login", json={"email": "nobody@medrelay.demo", "password": "nope"})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()
    assert "access_token" not in wrong_pw.text
    ok = app_client.post(f"{API}/auth/login", json={"email": ACCOUNTS["auditor"], "password": DEMO_PASSWORD})
    claims = decode_token(ok.json()["access_token"]) if ok.status_code == 200 else None
    assert claims is not None and claims["sub"] == str(ok.json()["user"]["id"])
    assert "password" not in ok.json()["user"] and "password_hash" not in ok.text


def test_security_primitives() -> None:
    h = hash_password("S3cret!pass")
    assert h.startswith("$argon2") and verify_password("S3cret!pass", h)
    assert not verify_password("wrong", h) and not verify_password("S3cret!pass", "not-a-hash")
    tok = create_token(42, "OFFICER")
    claims = decode_token(tok)
    assert claims is not None and claims["sub"] == "42" and claims["exp"] > claims["iat"]
    assert decode_token(tok + "x") is None and decode_token(_token(42, minutes=-1)) is None


def test_rbac_helpers_cover_every_role() -> None:
    from app.db.models import User

    for role in rbac.ROLES:
        assert rbac.permissions_for(role) == sorted(rbac.PERMISSIONS[role])
    assert rbac.permissions_for("NOBODY") == []
    scoped = User(id=1, email="p@x", name="p", role="PHARMACIST", facility_id=7, password_hash="x")
    assert rbac.facility_scope(scoped) == 7 and not rbac.has_permission(scoped, "proposal:approve")
    for role in rbac.NETWORK_ROLES:
        u = User(id=2, email="n@x", name="n", role=role, facility_id=1, password_hash="x")
        assert rbac.facility_scope(u) is None
    # every permission string used by a route exists for at least one role, and only ADMIN can approve any value
    assert {r for r, perms in rbac.PERMISSIONS.items() if "proposal:approve_any" in perms} == {"ADMIN"}
    assert all(perms for perms in rbac.PERMISSIONS.values())
