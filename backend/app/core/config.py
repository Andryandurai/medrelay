"""Runtime configuration (environment / .env). Engine tunables live in app.engines.params."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]  # .../backend
REPO_DIR = BACKEND_DIR.parent
DATA_DIR = BACKEND_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Working database (writable). Cloud Run: sqlite:////tmp/medrelay.db
    database_url: str = f"sqlite:///{(DATA_DIR / 'medrelay.db').as_posix()}"
    # Pre-computed seed database; "Reset demo" copies it over the working DB.
    seed_db_path: str = str(DATA_DIR / "seed.db")

    jwt_secret: str = "dev-only-insecure-secret-change-me"
    jwt_expire_minutes: int = 720
    demo_mode: bool = True
    sim_seed: int = 42
    sim_start_date: str = "2026-12-09"  # simulated "today" after 365 days of history

    gemini_api_key: str | None = None
    gemini_model: str = "gemini-flash-latest"

    static_dir: str | None = None  # built SPA; defaults to backend/app/static then frontend/dist
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def llm_enabled(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def sqlite_path(self) -> Path | None:
        prefix = "sqlite:///"
        if self.database_url.startswith(prefix):
            return Path(self.database_url[len(prefix):])
        return None


@lru_cache
def get_settings() -> Settings:
    return Settings()
