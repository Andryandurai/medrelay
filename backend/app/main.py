"""FastAPI application: /api/v1/* plus the built React SPA (client-route fallback to index.html)."""

from __future__ import annotations

import importlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import BACKEND_DIR, REPO_DIR, get_settings
from app.db.session import ensure_database

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("medrelay")

API_PREFIX = "/api/v1"
VERSION = "1.0.0"

# Router modules under app.api.v1; each defines `router = APIRouter(prefix="/<name>", ...)`.
ROUTER_MODULES = [
    "auth", "engine", "settings",  # foundation
    "facilities", "medicines", "inventory", "availability", "sim",  # simulation slice
    "forecasts", "risks", "expiry", "models",  # engines I slice
    "proposals", "transfers", "procurement",  # engines II slice
    "explanations", "briefing", "alerts", "dashboard", "audit",  # insights slice
    "impact", "uploads", "copilot",  # later / optional
    "routing", "whatif", "trace", "methodology", "signals", "quality",  # depth wave
]

LOADED: list[str] = []
FAILED: dict[str, str] = {}


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    ensure_database()
    yield


app = FastAPI(title="MedRelay API", version=VERSION, lifespan=lifespan,
              docs_url=f"{API_PREFIX}/docs", openapi_url=f"{API_PREFIX}/openapi.json")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.api_route(f"{API_PREFIX}/health", methods=["GET", "HEAD"], tags=["meta"])
def health() -> dict:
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
        "status": "ok", "version": VERSION, "sim_date": sim_date, "demo_mode": st.demo_mode,
        "llm_enabled": st.llm_enabled, "routers": LOADED, "routers_failed": FAILED,
    }


for _name in ROUTER_MODULES:
    _mod_path = f"app.api.v1.{_name}"
    try:
        _mod = importlib.import_module(_mod_path)
    except ModuleNotFoundError as _exc:
        if _exc.name == _mod_path:
            continue  # slice not built yet
        FAILED[_name] = f"{type(_exc).__name__}: {_exc}"
        log.exception("router %s failed to import", _name)
        continue
    except Exception as _exc:  # noqa: BLE001
        FAILED[_name] = f"{type(_exc).__name__}: {_exc}"
        log.exception("router %s failed to import", _name)
        continue
    app.include_router(_mod.router, prefix=API_PREFIX)
    LOADED.append(_name)


# ------------------------------------------------------------------ SPA
def _static_dir() -> Path | None:
    st = get_settings()
    for cand in (st.static_dir, BACKEND_DIR / "app" / "static", REPO_DIR / "frontend" / "dist"):
        if cand and (Path(cand) / "index.html").exists():
            return Path(cand)
    return None


_STATIC = _static_dir()
if _STATIC is not None and (_STATIC / "assets").exists():
    app.mount("/assets", StaticFiles(directory=_STATIC / "assets"), name="assets")


@app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False, response_model=None)
def spa(full_path: str) -> FileResponse | JSONResponse:
    if full_path.startswith("api/"):
        raise HTTPException(404, "Not found")
    if _STATIC is None:
        return JSONResponse({"detail": "Frontend not built. Run the Vite dev server on :5173."}, status_code=404)
    candidate = (_STATIC / full_path).resolve()
    if full_path and candidate.is_file() and _STATIC.resolve() in candidate.parents:
        return FileResponse(candidate)
    return FileResponse(_STATIC / "index.html")
