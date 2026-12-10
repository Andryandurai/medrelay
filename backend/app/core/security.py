"""Password hashing (argon2id) and JWT access tokens.

Tokens: HS256 only (the algorithm is pinned on decode, so `alg: none` and algorithm-confusion tokens are
rejected); `sub`, `iat`, `exp`, `iss` and `aud` are required and verified. The signing key comes from
Settings.jwt_secret, which is replaced by a random per-process secret when unset (app/core/config.py).
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings

_ph = PasswordHasher()  # argon2id with the library's RFC 9106 low-memory defaults
ALGO = "HS256"
REQUIRED_CLAIMS = ("sub", "iat", "exp", "iss", "aud")
_dummy_hash: str | None = None
# Every argon2id hash or verification allocates memory_cost (64 MiB). Measured: 20 parallel verifications raise
# the process peak by ~1.2 GiB, enough to kill a 512 MB container. Beyond this many at once, callers wait.
MAX_PARALLEL_HASHES = 2
_hash_slots = threading.BoundedSemaphore(MAX_PARALLEL_HASHES)


def hash_password(plain: str) -> str:
    with _hash_slots:
        return _ph.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    with _hash_slots:
        try:
            return _ph.verify(hashed, plain)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False


def verify_password_or_dummy(plain: str, hashed: str | None) -> bool:
    """verify_password that costs one argon2 verification even for an unknown user (hashed=None), so the
    response time does not reveal whether an account exists."""
    global _dummy_hash
    if hashed is None:
        if _dummy_hash is None:
            _dummy_hash = hash_password("medrelay-timing-equaliser")
        verify_password(plain, _dummy_hash)
        return False
    return verify_password(plain, hashed)


def create_token(user_id: int, role: str) -> str:
    st = get_settings()
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "iss": st.jwt_issuer,
        "aud": st.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=st.jwt_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, st.jwt_secret, algorithm=ALGO)


def decode_token(token: str) -> dict[str, Any] | None:
    """The verified claims, or None for any invalid token (bad signature, other algorithm, expired, wrong
    issuer/audience, missing claim, malformed)."""
    st = get_settings()
    try:
        return jwt.decode(
            token,
            st.jwt_secret,
            algorithms=[ALGO],
            audience=st.jwt_audience,
            issuer=st.jwt_issuer,
            options={
                "require": list(REQUIRED_CLAIMS),
                "verify_signature": True,
                "verify_exp": True,
                "verify_iat": True,
                "verify_aud": True,
                "verify_iss": True,
            },
        )
    except jwt.PyJWTError:
        return None
