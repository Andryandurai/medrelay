"""FastAPI application: /api/v1/* plus the built React SPA (client-route fallback to index.html).

HTTP hardening lives in app/core/middleware.py (security headers + CSP with the hash of the SPA's inline
script, 3 MB body limit, gzip, generic 500 handler, CORS for dev origins only). Static caching: hashed
/assets/* are immutable for a year; index.html is always revalidated (no-cache).
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.core.config import BACKEND_DIR, REPO_DIR, get_settings
from app.core.middleware import IMMUTABLE, NO_CACHE, install_http_hardening
from app.core.ratelimit import copilot_limiter, login_limiter
from app.db.session import ensure_database

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("medrelay")

API_PREFIX = "/api/v1"
VERSION = "1.0.0"
SHORT_CACHE = "public, max-age=3600"  # un-hashed files next to index.html (favicon.svg)

# Router modules under app.api.v1; each defines `router = APIRouter(prefix="/<name>", ...)`.
ROUTER_MODULES = [
    # auth, engine runs and settings
    "auth",
    "engine",
    "settings",
    # network, stock and simulation clock
    "facilities",
    "medicines",
    "inventory",
    "availability",
    "sim",
    # forecasting and risk
    "forecasts",
    "risks",
    "expiry",
    "models",
    # transfers and procurement
    "proposals",
    "transfers",
    "procurement",
    # insights and audit
    "explanations",
    "briefing",
    "alerts",
    "dashboard",
    "audit",
    # impact, uploads and copilot
    "impact",
    "uploads",
    "copilot",
    # analysis and trust
    "routing",
    "whatif",
    "trace",
    "methodology",
    "signals",
    "quality",
]

LOADED: list[str] = []
FAILED: dict[str, str] = {}  # router -> exception type (details are in the server log only)
_ROUTERS: list[APIRouter] | None = None


def _load_routers() -> list[APIRouter]:
    global _ROUTERS
    if _ROUTERS is not None:
        return _ROUTERS
    routers: list[APIRouter] = []
    for name in ROUTER_MODULES:
        mod_path = f"app.api.v1.{name}"
        try:
            mod = importlib.import_module(mod_path)
        except ModuleNotFoundError as exc:
            if exc.name == mod_path:
                continue  # optional router module absent: skip
            FAILED[name] = type(exc).__name__
            log.exception("router %s failed to import", name)
            continue
        except Exception as exc:
            FAILED[name] = type(exc).__name__
            log.exception("router %s failed to import", name)
            continue
        routers.append(mod.router)
        LOADED.append(name)
    _ROUTERS = routers
    return routers


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    ensure_database()
    login_limiter().clear()  # in-memory state starts empty with every server start (also per TestClient)
    copilot_limiter().clear()
    yield


def health() -> dict[str, Any]:
    st = get_settings()
    sim_date = None
    try:
        from app.db.session import session_scope
        from app.engines.common import get_sim_date

        with session_scope() as s:
            sim_date = get_sim_date(s).isoformat()
    except Exception as exc:  # noqa: BLE001
        log.warning("health: no sim date (%s)", exc)
    return {
        "status": "ok",
        "version": VERSION,
        "sim_date": sim_date,
        "demo_mode": st.demo_mode,
        "llm_enabled": st.llm_enabled,
        "routers": LOADED,
        "routers_failed": FAILED,
    }


# ------------------------------------------------------------------ SPA
def find_static_dir() -> Path | None:
    st = get_settings()
    for cand in (st.static_dir, BACKEND_DIR / "app" / "static", REPO_DIR / "frontend" / "dist"):
        if cand and (Path(cand) / "index.html").exists():
            return Path(cand)
    return None


class ImmutableStaticFiles(StaticFiles):
    """Vite puts a content hash in every /assets/* file name, so a year-long immutable cache is safe."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = IMMUTABLE
        return response


def _mount_spa(app: FastAPI, static: Path | None) -> None:
    if static is not None and (static / "assets").is_dir():
        app.mount("/assets", ImmutableStaticFiles(directory=static / "assets"), name="assets")
    root = static.resolve() if static is not None else None

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False, response_model=None)
    def spa(full_path: str) -> FileResponse | JSONResponse:
        if full_path.startswith("api/"):
            raise HTTPException(404, "Not found")
        if root is None:
            return JSONResponse({"detail": "Frontend not built. Run the Vite dev server on :5173."}, status_code=404)
        candidate = (root / full_path).resolve()
        if full_path and candidate.is_file() and root in candidate.parents and candidate.name != "index.html":
            return FileResponse(candidate, headers={"Cache-Control": SHORT_CACHE})
        return FileResponse(root / "index.html", headers={"Cache-Control": NO_CACHE})


def create_app(static_dir: Path | None = None) -> FastAPI:
    """Build the application. static_dir: the built SPA (default: find_static_dir())."""
    static = static_dir if static_dir is not None else find_static_dir()
    application = FastAPI(
        title="MedRelay API",
        version=VERSION,
        lifespan=lifespan,
        docs_url=f"{API_PREFIX}/docs",
        openapi_url=f"{API_PREFIX}/openapi.json",
    )
    index_html = (static / "index.html").read_text(encoding="utf-8") if static is not None else None
    application.state.csp = install_http_hardening(application, get_settings(), index_html)
    application.add_api_route(f"{API_PREFIX}/health", health, methods=["GET"], tags=["meta"])
    # HEAD (uptime probes) is a separate, unlisted route: one route with both methods gives the two operations
    # the same OpenAPI operationId.
    application.add_api_route(f"{API_PREFIX}/health", health, methods=["HEAD"], include_in_schema=False)
    for router in _load_routers():
        application.include_router(router, prefix=API_PREFIX)
    _mount_spa(application, static)
    return application


app = create_app()
