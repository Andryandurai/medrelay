"""Runtime configuration (environment / .env). Engine tunables live in app.engines.params."""

from __future__ import annotations

import logging
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import Field, PrivateAttr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]  # .../backend
REPO_DIR = BACKEND_DIR.parent
DATA_DIR = BACKEND_DIR / "data"

DEV_JWT_SECRET = "dev-only-insecure-secret-change-me"  # public placeholder, never a key  # nosec B105
# Values that are public (committed in this repo): never acceptable as a signing key.
PLACEHOLDER_SECRETS = frozenset({"", DEV_JWT_SECRET, "change-me-to-64-random-characters"})
MIN_SECRET_CHARS = 32

log = logging.getLogger("medrelay.config")
_process_secret: str | None = None
_warned_generated = False


def process_secret() -> str:
    """A strong random secret, generated once per process. Never logged, never written anywhere."""
    global _process_secret
    if _process_secret is None:
        _process_secret = secrets.token_urlsafe(48)  # 384 bits
    return _process_secret


class Settings(BaseSettings):
    """Runtime settings from environment variables and .env files (names are case-insensitive)."""

    model_config = SettingsConfigDict(
        env_file=(str(REPO_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Working database (writable). In the container: sqlite:////tmp/medrelay.db
    database_url: str = f"sqlite:///{(DATA_DIR / 'medrelay.db').as_posix()}"
    # Pre-computed seed database; "Reset demo" copies it over the working DB.
    seed_db_path: str = str(DATA_DIR / "seed.db")

    # Signing key for JWTs (and the audit-checkpoint HMAC). Unset or a public placeholder -> replaced by a
    # process-local random secret at startup (_strong_secret). repr=False keeps it out of logs and tracebacks.
    jwt_secret: str = Field(default=DEV_JWT_SECRET, repr=False)
    jwt_expire_minutes: int = 720
    jwt_issuer: str = "medrelay"
    jwt_audience: str = "medrelay-web"
    demo_mode: bool = True
    sim_seed: int = 42
    sim_start_date: str = "2026-12-09"  # simulated "today" after 365 days of history

    gemini_api_key: str | None = Field(default=None, repr=False)
    gemini_model: str = "gemini-flash-latest"

    static_dir: str | None = None  # built SPA; defaults to backend/app/static then frontend/dist
    # Cross-origin callers allowed by CORS: local dev servers only. Production serves the SPA from the same
    # origin and sets CORS_ORIGINS="" (no CORS middleware at all; see the Dockerfile).
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # HTTP hardening (app/core/middleware.py, app/core/ratelimit.py)
    max_body_bytes: int = 3 * 1024 * 1024  # larger request bodies -> 413
    login_max_failures: int = 10  # failed sign-ins per client IP and per email ...
    login_window_seconds: int = 300  # ... within this sliding window -> 429 + Retry-After
    # Trusted reverse proxies in front of the app that append to X-Forwarded-For (0 = use the socket peer).
    forwarded_for_hops: int = 0

    _jwt_secret_generated: bool = PrivateAttr(default=False)

    @model_validator(mode="after")
    def _strong_secret(self) -> Settings:
        global _warned_generated
        if self.jwt_secret.strip() in PLACEHOLDER_SECRETS:
            self.jwt_secret = process_secret()
            self._jwt_secret_generated = True
            if not _warned_generated:
                _warned_generated = True
                log.warning(
                    "JWT_SECRET is unset or a public placeholder: using a random per-process secret "
                    "(sign-ins and audit receipts do not survive a restart). Set JWT_SECRET in production."
                )
        elif len(self.jwt_secret) < MIN_SECRET_CHARS:
            log.warning("JWT_SECRET is shorter than %d characters; use a longer random value.", MIN_SECRET_CHARS)
        return self

    @property
    def jwt_secret_generated(self) -> bool:
        return self._jwt_secret_generated

    @property
    def llm_enabled(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def cors_origin_list(self) -> list[str]:
        """Explicit origins only: a wildcard is ignored (the API is never open to every origin)."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip() and o.strip() != "*"]

    @property
    def sqlite_path(self) -> Path | None:
        prefix = "sqlite:///"
        if self.database_url.startswith(prefix):
            return Path(self.database_url[len(prefix) :])
        return None


@lru_cache
def get_settings() -> Settings:
    return Settings()
