"""Fixtures for the security parameter tests: users in the isolated test DB, a clean login limiter, and a
fresh app built over a temporary SPA build (known index.html with an inline script, one hashed asset)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.core.ratelimit import login_limiter
from app.core.security import hash_password
from app.db.demo_accounts import DEMO_PASSWORD
from app.db.models import User
from app.db.session import get_db

PASSWORD = "Correct-Horse-42"  # test fixture  # nosec B105
# Inline pre-paint script with Windows line endings: the CSP hash must match the browser's LF-normalised text.
INLINE_SCRIPT = "\r\n      try { document.documentElement.classList.add('dark') } catch (e) {}\r\n    "
INDEX_HTML = (
    '<!doctype html>\n<html lang="en">\n  <head>\n    <meta charset="UTF-8" />\n'
    f"    <script>{INLINE_SCRIPT}</script>\n"
    '    <script type="module" crossorigin src="/assets/index-AbC123.js"></script>\n'
    '  </head>\n  <body><div id="root"></div></body>\n</html>\n'
)
ASSET_JS = "console.log('hashed asset');\n" * 200  # > 1 KB, so gzip applies


@pytest.fixture(autouse=True)
def _clean_limiter() -> Iterator[None]:
    login_limiter().clear()
    yield
    login_limiter().clear()


@pytest.fixture
def users(db_session: Session) -> dict[str, User]:
    """One ordinary (non-demo) account and one demo account."""
    real = User(
        email="officer.real@medrelay.test",
        name="Test Officer",
        title="Officer",
        role="OFFICER",
        password_hash=hash_password(PASSWORD),
        is_demo=False,
    )
    demo = User(
        email="admin@medrelay.demo",
        name="Demo Admin",
        title="District Drug Officer",
        role="ADMIN",
        password_hash=hash_password(DEMO_PASSWORD),
        is_demo=True,
    )
    db_session.add_all([real, demo])
    db_session.commit()
    return {"real": real, "demo": demo}


@pytest.fixture
def spa_dir(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_bytes(INDEX_HTML.encode("utf-8"))
    (root / "assets" / "index-AbC123.js").write_text(ASSET_JS, encoding="utf-8")
    (root / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    return root


@pytest.fixture
def fresh_app(spa_dir: Path, session_factory: sessionmaker[Session]) -> FastAPI:
    from app.main import create_app

    application = create_app(static_dir=spa_dir)

    def _get_db() -> Iterator[Session]:
        s = session_factory()
        try:
            yield s
        finally:
            s.close()

    application.dependency_overrides[get_db] = _get_db
    return application


@pytest.fixture
def spa_client(fresh_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(fresh_app, raise_server_exceptions=False) as c:
        yield c
