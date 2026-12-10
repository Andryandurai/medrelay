"""HTTP hardening for the one-container app (plain ASGI middleware; installed by app/main.py).

* Security headers on every response: Content-Security-Policy (strict per area: SPA, API, API docs),
  X-Content-Type-Options, Referrer-Policy, Permissions-Policy, Cross-Origin-Opener/Resource-Policy,
  X-Frame-Options; Strict-Transport-Security only on HTTPS (direct or X-Forwarded-Proto: https).
* The SPA's inline pre-paint script (frontend/index.html) is allowed by its SHA-256 hash, computed at
  startup from the built index.html - no 'unsafe-inline' for scripts.
* Request bodies above Settings.max_body_bytes -> 413 (declared Content-Length, or counted while streaming).
* gzip for responses of at least 1 KB (already-compressed types such as fonts, images and PDFs are skipped).
* A generic 500 handler: logs the error server-side and returns {"detail": "Internal error"} only.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import re

from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings

log = logging.getLogger("medrelay.http")

TILE_HOSTS = ("https://tile.openstreetmap.org",)  # Leaflet base map (frontend/src/components/NetworkMap.tsx)
DOCS_PATHS = ("/api/v1/docs", "/redoc")  # Swagger UI and ReDoc (FastAPI's default ReDoc path)
GZIP_MIN_BYTES = 1024
IMMUTABLE = "public, max-age=31536000, immutable"  # content-hashed /assets/*
NO_CACHE = "no-cache"  # index.html: always revalidate, so a redeploy is picked up at once

COMMON_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
    ("X-Frame-Options", "DENY"),
)
HSTS = ("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

# JSON API: nothing may load or frame it.
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
# FastAPI's Swagger UI / ReDoc pages load their bundles from jsDelivr and start with an inline script.
DOCS_CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
    "img-src 'self' data: https://fastapi.tiangolo.com https://cdn.jsdelivr.net https://cdn.redoc.ly; "
    "font-src 'self' data: https://fonts.gstatic.com; connect-src 'self'; worker-src 'self' blob:; "
    "object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)

_SCRIPT_RE = re.compile(r"<script\b(?P<attrs>[^>]*)>(?P<body>.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
_SRC_RE = re.compile(r"\bsrc\s*=", re.IGNORECASE)


def inline_script_hashes(html: str) -> list[str]:
    """CSP source expressions ('sha256-<base64>') for every inline <script> in an HTML document.

    The browser hashes the script text after HTML input preprocessing, which turns CRLF / CR into LF; the
    same normalisation is applied here so a file with Windows line endings still matches."""
    out: list[str] = []
    for m in _SCRIPT_RE.finditer(html):
        if _SRC_RE.search(m.group("attrs")):
            continue
        body = m.group("body").replace("\r\n", "\n").replace("\r", "\n")
        digest = base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode("ascii")
        source = f"'sha256-{digest}'"
        if source not in out:
            out.append(source)
    return out


def spa_csp(script_hashes: list[str] | tuple[str, ...] = ()) -> str:
    """CSP for the React SPA. Inline style ATTRIBUTES are allowed (style-src-attr): Leaflet divIcon markup
    in NetworkMap.tsx sets style="transform: rotate(..)" through innerHTML. <style> elements and style
    sheets stay 'self' only, and scripts need 'self' or the hash of the known inline script."""
    directives = [
        ("default-src", "'self'"),
        ("script-src", " ".join(["'self'", *script_hashes])),
        ("style-src", "'self'"),
        ("style-src-elem", "'self'"),
        ("style-src-attr", "'unsafe-inline'"),
        ("img-src", " ".join(["'self'", "data:", *TILE_HOSTS])),
        ("font-src", "'self' data:"),
        ("connect-src", "'self'"),
        ("manifest-src", "'self'"),
        ("worker-src", "'self'"),
        ("object-src", "'none'"),
        ("frame-ancestors", "'none'"),
        ("base-uri", "'self'"),
        ("form-action", "'self'"),
    ]
    return "; ".join(f"{name} {value}" for name, value in directives)


def is_https(scope: Scope) -> bool:
    """HTTPS directly, or behind a TLS-terminating proxy (X-Forwarded-Proto). Trusting the header is safe
    here: it only decides whether to send HSTS, which browsers ignore on plain-HTTP responses anyway."""
    if scope.get("scheme") == "https":
        return True
    proto = Headers(scope=scope).get("x-forwarded-proto", "")
    return proto.split(",")[0].strip().lower() == "https"


def is_docs_path(path: str) -> bool:
    """Exactly the two docs pages. Not a prefix match: that gave the relaxed docs policy ('unsafe-inline' scripts)
    to any SPA URL such as /redoc-x."""
    return path in DOCS_PATHS


def security_headers(path: str, https: bool, spa_policy: str) -> list[tuple[str, str]]:
    docs = is_docs_path(path)
    if docs:
        csp = DOCS_CSP
    elif path.startswith("/api/"):
        csp = API_CSP
    else:
        csp = spa_policy
    out = [*COMMON_HEADERS, ("Content-Security-Policy", csp)]
    if path.startswith("/api/") and not docs:
        out.append(("Cache-Control", "no-store"))  # API data is per-user; no shared or browser caching
    if https:
        out.append(HSTS)
    return out


class SecurityHeadersMiddleware:
    """Adds security_headers() to every HTTP response; values a route already set are kept."""

    def __init__(self, app: ASGIApp, spa_policy: str) -> None:
        self.app = app
        self.spa_policy = spa_policy

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        extra = security_headers(scope["path"], is_https(scope), self.spa_policy)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in extra:
                    if name not in headers:
                        headers[name] = value
            await send(message)

        await self.app(scope, receive, send_with_headers)


class BodySizeLimitMiddleware:
    """413 for request bodies above max_bytes: a declared Content-Length is checked before the app runs;
    chunked bodies are counted while the app reads them (HTTPException(413) out of receive(), which the
    routing layer turns into a normal 413 response)."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    def _detail(self) -> str:
        return f"Request body too large (limit {self.max_bytes // (1024 * 1024)} MB)"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length")
        if declared is not None and declared.strip().isdigit() and int(declared) > self.max_bytes:
            await JSONResponse({"detail": self._detail()}, status_code=413)(scope, receive, send)
            return
        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise HTTPException(413, self._detail())
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except HTTPException as exc:  # raised outside the routing layer (no handler caught it)
            if exc.status_code != 413 or started:
                raise
            await JSONResponse({"detail": exc.detail}, status_code=413)(scope, receive, send)


async def internal_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Last-resort handler for unhandled exceptions: full details go to the server log only."""
    log.error("Unhandled %s on %s %s", type(exc).__name__, request.method, request.url.path, exc_info=exc)
    # This response is produced outside the middleware stack, so it carries its own (strictest) headers.
    headers = dict(security_headers("/api/", is_https(request.scope), API_CSP))
    return JSONResponse({"detail": "Internal error"}, status_code=500, headers=headers)


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """FastAPI's 422 response; an input that strict JSON cannot carry (NaN, infinity) is echoed as text."""
    if not isinstance(exc, RequestValidationError):  # registered for RequestValidationError only
        raise exc
    try:
        return await request_validation_exception_handler(request, exc)
    except ValueError:  # "Out of range float values are not JSON compliant"
        errors = [{**e, "input": str(e.get("input"))} for e in exc.errors()]
        return JSONResponse({"detail": jsonable_encoder(errors)}, status_code=422)


def install_http_hardening(app: FastAPI, settings: Settings, index_html: str | None) -> str:
    """Install the middleware stack (outermost first: security headers -> gzip -> CORS -> body limit) and
    the 500 handler. Returns the SPA Content-Security-Policy in force."""
    policy = spa_csp(inline_script_hashes(index_html) if index_html else [])
    app.add_exception_handler(Exception, internal_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
    origins = settings.cors_origin_list
    if origins:  # dev servers only; production is same-origin (CORS_ORIGINS="")
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "Accept-Language"],
            max_age=600,
        )
    app.add_middleware(
        GZipMiddleware,
        minimum_size=GZIP_MIN_BYTES,
        compresslevel=6,
        exclude_content_types=(*DEFAULT_EXCLUDED_CONTENT_TYPES, "application/pdf"),
    )
    app.add_middleware(SecurityHeadersMiddleware, spa_policy=policy)
    return policy
